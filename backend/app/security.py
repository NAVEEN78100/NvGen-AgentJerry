from __future__ import annotations

import base64
import hashlib
import hmac
import os
import threading
import time
from datetime import datetime, timedelta, timezone

import secrets

import jwt
from fastapi import Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from . import config
from .config import JWT_SECRET
from .db import get_db
from .models import AuditEvent, AuthSession, Notification, User  # noqa: F401

_ITER = 240_000
_bearer = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _ITER)
    return f"pbkdf2${_ITER}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, iters, salt_b64, dk_b64 = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(salt_b64), int(iters))
        return hmac.compare_digest(dk, base64.b64decode(dk_b64))
    except Exception:
        return False


_COMMON_PASSWORDS = {
    "password", "password1", "password12", "password123", "password1234", "passw0rd", "123456", "1234567",
    "12345678", "123456789", "1234567890", "0123456789", "qwerty", "qwerty123", "qwertyuiop", "abc123",
    "abcdefghij", "iloveyou", "letmein", "welcome", "welcome1", "welcome123", "admin", "admin123",
    "administrator", "changeme", "monkey", "dragon", "football", "baseball", "sunshine", "princess",
    "trustno1", "superman", "1q2w3e4r5t", "1qaz2wsx3edc", "zaq12wsx", "11111111", "1111111111",
    "00000000", "0000000000", "88888888", "asdfghjkl", "asdf1234", "india123", "india@123", "demo1234",
    "agentjerry", "brightpath",
}


def password_problem(password: str, email: str = "") -> str | None:
    """Plain-language reason a new password isn't acceptable, or None."""
    if len(password) < 10:
        return "Use at least 10 characters."
    low = password.lower()
    if low in _COMMON_PASSWORDS or len(set(low)) <= 2:
        return "That password is too common. Choose something harder to guess."
    if email and low == email.lower().split("@")[0]:
        return "Don't use your email name as your password."
    return None


# ---- sign-in lockout and write rate limits (in memory, per process) ----
_LOGIN_WINDOW_S = 15 * 60
_MAX_FAILS_PER_EMAIL = 5
_MAX_FAILS_PER_IP = 20
_hits: dict[str, list[float]] = {}
_hits_lock = threading.Lock()


def _recent(key: str, window: float) -> list[float]:
    now = time.monotonic()
    hits = [t for t in _hits.get(key, []) if now - t < window]
    _hits[key] = hits
    return hits


def rate_limited(key: str, per_minute: int) -> bool:
    """Count one request against `key`; True when it is over the limit."""
    if per_minute <= 0:
        return False
    with _hits_lock:
        hits = _recent(key, 60)
        if len(hits) >= per_minute:
            return True
        hits.append(time.monotonic())
        return False


def login_lockout_minutes(email: str, ip: str) -> int:
    """Minutes until sign-in is allowed again, or 0 when it isn't locked."""
    with _hits_lock:
        for key, limit in ((f"login:{email}", _MAX_FAILS_PER_EMAIL), (f"login-ip:{ip}", _MAX_FAILS_PER_IP)):
            hits = _recent(key, _LOGIN_WINDOW_S)
            if len(hits) >= limit:
                return max(1, int((_LOGIN_WINDOW_S - (time.monotonic() - hits[0])) // 60) + 1)
    return 0


def record_login_failure(email: str, ip: str) -> None:
    with _hits_lock:
        for key in (f"login:{email}", f"login-ip:{ip}"):
            _recent(key, _LOGIN_WINDOW_S).append(time.monotonic())


def clear_login_failures(email: str) -> None:
    with _hits_lock:
        _hits.pop(f"login:{email}", None)


def create_token(user: User, session_id: str | None = None) -> str:
    """Short-lived access token. It names its session, so ending the session ends access."""
    payload = {
        "sub": user.id,
        "org": user.org_id,
        "role": user.role,
        "exp": datetime.now(timezone.utc) + timedelta(minutes=config.ACCESS_TTL_MINUTES),
    }
    if session_id:
        payload["sid"] = session_id
    return jwt.encode(payload, JWT_SECRET, algorithm="HS256")


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def set_refresh_cookie(response: Response, value: str) -> None:
    response.set_cookie(config.REFRESH_COOKIE, value, max_age=config.REFRESH_TTL_DAYS * 86400, httponly=True,
                        secure=config.IS_PRODUCTION, samesite="strict", path="/api/auth")


def clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(config.REFRESH_COOKIE, path="/api/auth")


def start_session(db: Session, user: User, request: Request, response: Response) -> str:
    """Sign a person in on this device: a new session, its refresh cookie, and an access token."""
    refresh = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    s = AuthSession(org_id=user.org_id, user_id=user.id, token_hash=token_hash(refresh),
                    user_agent=(request.headers.get("user-agent") or "")[:300],
                    ip=(request.client.host if request.client else "")[:64],
                    created_at=now, last_used_at=now, expires_at=now + timedelta(days=config.REFRESH_TTL_DAYS))
    db.add(s)
    db.flush()
    set_refresh_cookie(response, refresh)
    return create_token(user, s.id)


def current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    if creds is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in to continue.")
    try:
        payload = jwt.decode(creds.credentials, JWT_SECRET, algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Your session expired. Sign in again.")
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid session token.")
    user = db.get(User, payload.get("sub"))
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Account not found.")
    if user.active is False:  # takes effect on the next request, not when the token expires
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "This account was deactivated. Ask a workspace admin.")
    sid = payload.get("sid")
    if sid:
        s = db.get(AuthSession, sid)
        if s is None or s.revoked_at is not None or s.user_id != user.id:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "You were signed out. Sign in again.")
    return user


def current_session_id(creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> str | None:
    if creds is None:
        return None
    try:
        return jwt.decode(creds.credentials, JWT_SECRET, algorithms=["HS256"], options={"verify_exp": False}).get("sid")
    except jwt.PyJWTError:
        return None


def allow(key: str, limit: int, window_s: float) -> bool:
    """Count one attempt against `key`; False once `limit` is reached in the window."""
    with _hits_lock:
        hits = _recent(key, window_s)
        if len(hits) >= limit:
            return False
        hits.append(time.monotonic())
        return True


def require_admin(user: User = Depends(current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only workspace admins can change this.")
    return user


def audit(db: Session, org_id: str, actor: str, action: str, entity_type: str, entity_id: str,
          detail: str = "", **meta) -> None:
    db.add(AuditEvent(org_id=org_id, actor=actor, action=action, entity_type=entity_type,
                      entity_id=entity_id, detail=detail, meta=meta))


def notify(db: Session, org_id: str, kind: str, title: str, body: str = "", link: str = "",
           user_id: str | None = None) -> None:
    db.add(Notification(org_id=org_id, user_id=user_id, kind=kind, title=title, body=body, link=link))
