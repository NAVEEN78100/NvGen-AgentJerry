"""Encryption for secrets stored in the database (SMTP password today, OAuth
tokens later). Values are stored as `enc:v1:<fernet token>`; anything without
the prefix is a legacy plaintext value and is encrypted on the next start."""
from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from . import config

PREFIX = "enc:v1:"


def _fernet() -> Fernet:
    material = config.SECRET_KEY or config.JWT_SECRET
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(material.encode()).digest()))


def encrypt(value: str | None) -> str | None:
    if not value or value.startswith(PREFIX):
        return value
    return PREFIX + _fernet().encrypt(value.encode()).decode()


def decrypt(value: str | None) -> str | None:
    if not value or not value.startswith(PREFIX):
        return value
    try:
        return _fernet().decrypt(value[len(PREFIX):].encode()).decode()
    except InvalidToken as exc:
        raise ValueError("A stored secret can't be decrypted. Was AGENTJERRY_SECRET_KEY changed? "
                         "Enter the password again in Settings.") from exc


def encrypt_stored_secrets() -> int:
    """Encrypt any plaintext secrets left by an earlier build. Returns how many changed."""
    from .db import SessionLocal
    from .models import Organization
    changed = 0
    with SessionLocal() as db:
        for org in db.query(Organization).all():
            st = dict(org.settings or {})
            smtp = dict(st.get("smtp") or {})
            if smtp.get("password") and not smtp["password"].startswith(PREFIX):
                smtp["password"] = encrypt(smtp["password"])
                st["smtp"] = smtp
                org.settings = st
                changed += 1
        db.commit()
    return changed
