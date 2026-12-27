"""Self-service accounts: email invites, forgot password, deactivating members.

Links are single-use and short-lived; only a hash of each token is stored.
Emails go through the workspace's delivery (SMTP when on). In sandbox mode an
invite link is shown to the admin who sent it so they can pass it on; a reset
link is written to the server log on a non-production server, since no email
leaves the machine."""
from __future__ import annotations

import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import config
from ..db import get_db
from ..models import AccountToken, Agent, Approval, Organization, User
from ..security import allow, audit, hash_password, notify, password_problem, require_admin, start_session
from ..tools.email_transport import DeliveryError, deliver, smtp_config
from ..tools.spreadsheet import EMAIL_RE
from . import serialize as S

router = APIRouter(prefix="/api")
log = logging.getLogger("agentjerry.accounts")

INVITE_TTL = timedelta(days=7)
RESET_TTL = timedelta(minutes=30)
FORGOT_REPLY = "If that email has an account, a reset link is on its way. It works once, for 30 minutes."


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _issue(db: Session, user: User, kind: str, ttl: timedelta) -> str:
    """New single-use token; any earlier unused token of the same kind stops working."""
    for old in db.scalars(select(AccountToken).where(AccountToken.user_id == user.id, AccountToken.kind == kind,
                                                     AccountToken.used_at.is_(None))):
        old.used_at = _now()
    token = secrets.token_urlsafe(32)
    db.add(AccountToken(org_id=user.org_id, user_id=user.id, kind=kind, token_hash=_hash(token), expires_at=_now() + ttl))
    return token


def _redeem(db: Session, token: str, kind: str, consume: bool) -> tuple[AccountToken, User]:
    t = db.scalars(select(AccountToken).where(AccountToken.token_hash == _hash(token), AccountToken.kind == kind)).first()
    what = "invite" if kind == "invite" else "reset link"
    if t is None:
        raise HTTPException(404, f"This {what} isn’t valid. Ask for a new one.")
    if t.used_at is not None:
        raise HTTPException(410, f"This {what} was already used. Ask for a new one.")
    if _aware(t.expires_at) < _now():
        raise HTTPException(410, f"This {what} has expired. Ask for a new one.")
    user = db.get(User, t.user_id)
    if user is None or user.active is False:
        raise HTTPException(410, f"This {what} no longer works. Ask a workspace admin.")
    if consume:
        t.used_at = _now()
    return t, user


def _send(db: Session, org: Organization, to: User, subject: str, body: str) -> bool:
    """True when the email really left (SMTP); False in sandbox mode."""
    if not smtp_config(org.settings or {}):
        return False
    try:
        deliver(org.settings or {}, to.email, to.name, subject, body)
    except DeliveryError as exc:
        raise HTTPException(502, f"The mail server refused the email: {exc}")
    return True


# ------------------------------------------------------------------ invites
class InviteIn(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    name: str = Field(default="", max_length=120)
    title: str = Field(default="", max_length=120)
    role: str = Field(default="member", pattern="^(admin|member)$")


@router.post("/team/invite")
def invite(body: InviteIn, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(422, "Enter a valid email address.")
    existing = db.scalars(select(User).where(func.lower(User.email) == email)).first()
    if existing and (existing.org_id != user.org_id or existing.password_hash):
        raise HTTPException(409, "Someone with that email already has an account.")
    if not existing:
        from ..plans import check_new_seat
        check_new_seat(db, db.get(Organization, user.org_id))
    m = existing or User(org_id=user.org_id, email=email, password_hash="")
    m.name = body.name.strip() or m.name or email.split("@")[0]
    m.title, m.role, m.active = body.title.strip(), body.role, True
    db.add(m)
    db.flush()
    token = _issue(db, m, "invite", INVITE_TTL)
    link = f"{config.PUBLIC_URL}/invite/{token}"
    org = db.get(Organization, user.org_id)
    emailed = _send(db, org, m, f"{user.name} invited you to {org.name} on NvGen-AgentJerry",
                    f"Hi {m.name.split()[0]},\n\n{user.name} invited you to join {org.name} on NvGen-AgentJerry.\n\n"
                    f"Set your password and sign in here (the link works once, for 7 days):\n{link}\n\n"
                    "If you weren't expecting this, you can ignore this email.")
    audit(db, org.id, user.name, "team.invited", "user", m.id, f"Invited {email} as {m.role}")
    db.commit()
    out = S.user_out(m) | {"emailed": emailed}
    if not emailed:  # sandbox: nothing left the machine, so the admin passes the link on
        out["invite_link"] = link
    return out


@router.get("/auth/invite/{token}")
def invite_info(token: str, db: Session = Depends(get_db)):
    _, user = _redeem(db, token, "invite", consume=False)
    org = db.get(Organization, user.org_id)
    return {"email": user.email, "name": user.name, "org": org.name}


class AcceptIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    password: str = Field(max_length=200)


@router.post("/auth/invite/{token}")
def invite_accept(token: str, body: AcceptIn, request: Request, response: Response, db: Session = Depends(get_db)):
    _, user = _redeem(db, token, "invite", consume=False)
    problem = password_problem(body.password, user.email)
    if problem:
        raise HTTPException(422, problem)
    _redeem(db, token, "invite", consume=True)
    user.name, user.password_hash = body.name.strip(), hash_password(body.password)
    org = db.get(Organization, user.org_id)
    audit(db, org.id, user.name, "team.joined", "user", user.id, f"{user.name} accepted the invite")
    notify(db, org.id, "info", f"{user.name} joined the workspace", "", "/team")
    access = start_session(db, user, request, response)
    db.commit()
    return {"token": access, "user": S.user_out(user), "org": {"id": org.id, "name": org.name}}


# ------------------------------------------------------------------ forgot password
class ForgotIn(BaseModel):
    email: str = Field(max_length=254)


@router.post("/auth/forgot")
def forgot(body: ForgotIn, request: Request, db: Session = Depends(get_db)):
    """Same answer whether or not the email has an account (no account enumeration)."""
    email = body.email.strip().lower()
    ip = request.client.host if request.client else "unknown"
    if not allow(f"forgot:{email}", 3, 3600) or not allow(f"forgot-ip:{ip}", 20, 3600):
        return {"ok": True, "message": FORGOT_REPLY}  # quietly capped, still no hint
    user = db.scalars(select(User).where(func.lower(User.email) == email)).first()
    if user and user.active is not False and user.password_hash:
        token = _issue(db, user, "reset", RESET_TTL)
        link = f"{config.PUBLIC_URL}/reset/{token}"
        org = db.get(Organization, user.org_id)
        try:
            emailed = _send(db, org, user, "Reset your NvGen-AgentJerry password",
                            f"Hi {user.name.split()[0]},\n\nSomeone asked to reset your password. If it was you, "
                            f"choose a new one here (the link works once, for 30 minutes):\n{link}\n\n"
                            "If it wasn't you, ignore this email; your password stays the same.")
        except HTTPException:
            emailed = False
            log.warning("reset email for %s could not be sent", user.id)
        if not emailed and not config.IS_PRODUCTION:
            log.info("Sandbox mode, password reset link for %s: %s", user.email, link)
        audit(db, org.id, "AgentJerry", "auth.reset_requested", "user", user.id, "Password reset requested")
        db.commit()
    return {"ok": True, "message": FORGOT_REPLY}


@router.get("/auth/reset/{token}")
def reset_info(token: str, db: Session = Depends(get_db)):
    _, user = _redeem(db, token, "reset", consume=False)
    return {"email": user.email}


class ResetIn(BaseModel):
    password: str = Field(max_length=200)


@router.post("/auth/reset/{token}")
def reset(token: str, body: ResetIn, db: Session = Depends(get_db)):
    _, user = _redeem(db, token, "reset", consume=False)
    problem = password_problem(body.password, user.email)
    if problem:
        raise HTTPException(422, problem)
    _redeem(db, token, "reset", consume=True)
    user.password_hash = hash_password(body.password)
    from .sessions import revoke_all
    revoke_all(db, user.id)  # a reset signs out every device, in case the old password leaked
    audit(db, user.org_id, user.name, "auth.password_reset", "user", user.id, "Reset password by email link")
    db.commit()
    return {"ok": True}


# ------------------------------------------------------------------ first-run setup
class SetupIn(BaseModel):
    company: str = Field(min_length=2, max_length=120)
    name: str = Field(min_length=2, max_length=120)
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(max_length=200)


@router.post("/setup")
def setup(body: SetupIn, request: Request, response: Response, db: Session = Depends(get_db)):
    """Create the first workspace and its admin. Only works while no workspace exists,
    so a real company can start without the demo data."""
    if db.scalars(select(Organization)).first():
        raise HTTPException(409, "This server already has a workspace. Sign in, or ask its admin for an invite.")
    email = body.email.strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(422, "Enter a valid email address.")
    problem = password_problem(body.password, email)
    if problem:
        raise HTTPException(422, problem)
    org = Organization(name=body.company.strip(), plan="team",
                       settings={"policy": {"require_approval_external": True, "require_approval_internal": False,
                                            "max_emails_per_run": 50}})
    db.add(org)
    db.flush()
    user = User(org_id=org.id, name=body.name.strip(), email=email, title="", role="admin",
                password_hash=hash_password(body.password))
    db.add(user)
    db.flush()
    access = start_session(db, user, request, response)
    audit(db, org.id, user.name, "workspace.created", "organization", org.id, f"Created the {org.name} workspace")
    db.commit()
    return {"token": access, "user": S.user_out(user), "org": {"id": org.id, "name": org.name}}


# ------------------------------------------------------------------ deactivate / reactivate
@router.post("/team/{member_id}/deactivate")
def deactivate(member_id: str, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    m = db.get(User, member_id)
    if not m or m.org_id != user.org_id:
        raise HTTPException(404, "Not found.")
    if m.id == user.id:
        raise HTTPException(409, "You can’t deactivate yourself. Ask another admin.")
    if m.role == "admin":
        others = db.scalar(select(func.count()).select_from(User).where(
            User.org_id == user.org_id, User.role == "admin", User.id != m.id, User.active.is_not(False))) or 0
        if not others:
            raise HTTPException(409, "This is the only active admin. Make someone else an admin first.")
    m.active = False
    moved = 0
    for ap in db.scalars(select(Approval).where(Approval.org_id == user.org_id, Approval.assigned_to == m.id,
                                                Approval.status == "pending")):
        ap.assigned_to, moved = user.id, moved + 1
    for a in db.scalars(select(Agent).where(Agent.org_id == user.org_id, Agent.approver_id == m.id)):
        a.approver_id = user.id
    for t in db.scalars(select(AccountToken).where(AccountToken.user_id == m.id, AccountToken.used_at.is_(None))):
        t.used_at = _now()  # outstanding invite or reset links stop working
    from .sessions import revoke_all
    revoke_all(db, m.id)
    audit(db, user.org_id, user.name, "team.deactivated", "user", m.id,
          f"Deactivated {m.name}" + (f"; {moved} pending approval{'s' if moved != 1 else ''} moved to {user.name}" if moved else ""))
    if moved:
        notify(db, user.org_id, "approval", f"{moved} approval{'s' if moved != 1 else ''} moved to you",
               f"{m.name} was deactivated.", "/approvals", user_id=user.id)
    db.commit()
    return S.user_out(m) | {"approvals_moved": moved}


@router.post("/team/{member_id}/activate")
def activate(member_id: str, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    m = db.get(User, member_id)
    if not m or m.org_id != user.org_id:
        raise HTTPException(404, "Not found.")
    if m.active is False:
        from ..plans import check_new_seat
        check_new_seat(db, db.get(Organization, user.org_id))
    m.active = True
    audit(db, user.org_id, user.name, "team.activated", "user", m.id, f"Turned {m.name} back on")
    db.commit()
    return S.user_out(m)
