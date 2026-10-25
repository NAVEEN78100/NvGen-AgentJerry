"""Email delivery. Default transport is the sandbox outbox (messages are stored
and visible in the Outbox screen, nothing leaves the machine). When an admin
configures SMTP in Settings, real email is sent."""
from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from typing import Any

from ..secret_box import decrypt


class DeliveryError(RuntimeError):
    pass


def smtp_config(org_settings: dict[str, Any]) -> dict[str, Any] | None:
    cfg = (org_settings or {}).get("smtp") or {}
    if cfg.get("enabled") and cfg.get("host") and cfg.get("from_email"):
        return cfg
    return None


def new_message_id(org_settings: dict[str, Any]) -> str:
    """A unique Message-ID on the sender's domain, set on every email we send."""
    sender = ((org_settings or {}).get("smtp") or {}).get("from_email") or ""
    return make_msgid(domain=sender.rsplit("@", 1)[-1] if "@" in sender else "agentjerry.local")


def deliver(org_settings: dict[str, Any], to: str, to_name: str, subject: str, body: str,
            message_id: str | None = None, references: list[str] | None = None) -> str:
    """Send one email. `references` lists earlier Message-IDs in the same thread
    (oldest first) so a follow-up lands in the recipient's existing conversation."""
    cfg = smtp_config(org_settings)
    if not cfg:
        return "sandbox"
    msg = EmailMessage()
    msg["From"] = formataddr((cfg.get("from_name") or "", cfg["from_email"]))
    msg["To"] = formataddr((to_name, to)) if to_name else to
    msg["Subject"] = subject
    msg["Message-ID"] = message_id or new_message_id(org_settings)
    if references:
        msg["In-Reply-To"] = references[-1]
        msg["References"] = " ".join(references[-10:])
    msg.set_content(body)
    try:
        cfg = {**cfg, "password": decrypt(cfg.get("password")) or ""}
        port = int(cfg.get("port") or 587)
        if port == 465:
            with smtplib.SMTP_SSL(cfg["host"], port, context=ssl.create_default_context(), timeout=20) as s:
                if cfg.get("username"):
                    s.login(cfg["username"], cfg.get("password", ""))
                s.send_message(msg)
        else:
            with smtplib.SMTP(cfg["host"], port, timeout=20) as s:
                s.starttls(context=ssl.create_default_context())
                if cfg.get("username"):
                    s.login(cfg["username"], cfg.get("password", ""))
                s.send_message(msg)
    except Exception as exc:
        raise DeliveryError(str(exc)) from exc
    return "smtp"
