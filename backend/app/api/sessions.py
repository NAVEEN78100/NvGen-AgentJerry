"""Signed-in devices: renew an expired access token from the refresh cookie,
sign out (this device), list devices, and sign out everywhere else."""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import config
from ..db import get_db
from ..models import AuthSession, Organization, User
from ..security import (audit, clear_refresh_cookie, create_token, current_session_id, current_user,
                        set_refresh_cookie, token_hash)
from . import serialize as S

router = APIRouter(prefix="/api")


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _device(ua: str) -> str:
    ua = ua or ""
    browser = next((b for b in ("Edg", "Chrome", "Firefox", "Safari") if b in ua), "Browser")
    browser = {"Edg": "Edge"}.get(browser, browser)
    system = next((n for k, n in (("Android", "Android"), ("iPhone", "iPhone"), ("iPad", "iPad"), ("Windows", "Windows"),
                                  ("Mac OS", "Mac"), ("Linux", "Linux")) if k in ua), "")
    return f"{browser} on {system}" if system else browser


def revoke_all(db: Session, user_id: str, keep: str | None = None) -> int:
    n = 0
    for s in db.scalars(select(AuthSession).where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))):
        if s.id != keep:
            s.revoked_at, n = datetime.now(timezone.utc), n + 1
    return n


class PrefsIn(BaseModel):
    email_digest: bool | None = None
    theme: str | None = Field(default=None, pattern="^(system|light|dark)$")


@router.get("/me/prefs")
def prefs_get(user: User = Depends(current_user), db: Session = Depends(get_db)):
    from ..runtime import digest
    from ..tools.email_transport import smtp_config
    org = db.get(Organization, user.org_id)
    d = digest.build(db, user)
    return {"email_digest": bool((user.prefs or {}).get("email_digest")), "theme": (user.prefs or {}).get("theme"),
            "email_on": smtp_config(org.settings or {}) is not None,
            "preview": {k: d[k] for k in ("pending", "interested", "failed", "text")}}


@router.patch("/me/prefs")
def prefs_patch(body: PrefsIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = dict(user.prefs or {})
    p.update(body.model_dump(exclude_none=True))
    user.prefs = p
    db.commit()
    return prefs_get(user, db)


@router.post("/me/digest/send")
def digest_send_now(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Send today's summary to me now, so people can see what it looks like."""
    from ..runtime import digest
    from ..tools.email_transport import DeliveryError
    try:
        r = digest.send_for(db, user, force=True)
    except DeliveryError as exc:
        raise HTTPException(502, f"The mail server refused the email: {exc}")
    if r == "sandbox":
        raise HTTPException(409, "Email delivery is in sandbox mode. An admin can turn on SMTP in Settings.")
    return {"ok": True, "to": user.email}


@router.post("/auth/refresh")
def refresh(request: Request, response: Response, db: Session = Depends(get_db)):
    """Swap the refresh cookie for a new access token. The cookie is replaced each time.
    No valid cookie is a normal answer ("not signed in"), not an error: {"token": null}."""
    raw = request.cookies.get(config.REFRESH_COOKIE)
    s = db.scalars(select(AuthSession).where(AuthSession.token_hash == token_hash(raw))).first() if raw else None
    now = datetime.now(timezone.utc)
    if s is None or s.revoked_at is not None or _aware(s.expires_at) < now:
        if raw:
            clear_refresh_cookie(response)
        return {"token": None}
    user = db.get(User, s.user_id)
    if user is None or user.active is False:
        s.revoked_at = now
        db.commit()
        clear_refresh_cookie(response)
        return {"token": None}
    new = secrets.token_urlsafe(32)
    s.token_hash, s.last_used_at = token_hash(new), now
    s.expires_at = now + timedelta(days=config.REFRESH_TTL_DAYS)
    db.commit()
    set_refresh_cookie(response, new)
    org = db.get(Organization, user.org_id)
    return {"token": create_token(user, s.id), "user": S.user_out(user), "org": {"id": org.id, "name": org.name}}


@router.post("/auth/logout")
def logout(request: Request, response: Response, sid: str | None = Depends(current_session_id),
           db: Session = Depends(get_db)):
    """Sign out on this device. Works even with an expired access token."""
    raw = request.cookies.get(config.REFRESH_COOKIE)
    found = db.get(AuthSession, sid) if sid else None
    if found is None and raw:
        found = db.scalars(select(AuthSession).where(AuthSession.token_hash == token_hash(raw))).first()
    if found and found.revoked_at is None:
        found.revoked_at = datetime.now(timezone.utc)
        db.commit()
    clear_refresh_cookie(response)
    return {"ok": True}


@router.get("/auth/sessions")
def sessions(user: User = Depends(current_user), sid: str | None = Depends(current_session_id),
             db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    rows = db.scalars(select(AuthSession).where(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None))
                      .order_by(AuthSession.last_used_at.desc())).all()
    return [{"id": s.id, "device": _device(s.user_agent), "ip": s.ip, "signed_in_at": S.iso(s.created_at),
             "last_used_at": S.iso(s.last_used_at), "current": s.id == sid}
            for s in rows if _aware(s.expires_at) > now]


@router.delete("/auth/sessions/{session_id}")
def end_session(session_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    s = db.get(AuthSession, session_id)
    if s is None or s.user_id != user.id:
        raise HTTPException(404, "Session not found.")
    s.revoked_at = s.revoked_at or datetime.now(timezone.utc)
    audit(db, user.org_id, user.name, "auth.session_ended", "user", user.id, f"Signed out {_device(s.user_agent)}")
    db.commit()
    return {"ok": True}


@router.post("/auth/sessions/sign-out-others")
def sign_out_others(user: User = Depends(current_user), sid: str | None = Depends(current_session_id),
                    db: Session = Depends(get_db)):
    n = revoke_all(db, user.id, keep=sid)
    audit(db, user.org_id, user.name, "auth.signed_out_everywhere", "user", user.id,
          f"Signed out {n} other device{'s' if n != 1 else ''}")
    db.commit()
    return {"ended": n}
