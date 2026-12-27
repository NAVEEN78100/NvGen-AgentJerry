"""Reads replies from the workspace's connected mailbox over IMAP.

Uses the same account as SMTP delivery (for Gmail: the address plus an app
password). Each check fetches only messages newer than the last one seen, then:

* matches a reply to the email it answers — by In-Reply-To / References
  first, by sender address second — and hands it to replies.record_reply()
* skips mailing lists, newsletters and our own sent copies
* turns delivery failures (bounces) into a failed outbox row plus a
  do-not-contact entry, so the address is never emailed again
* never records the same message twice (Reply.provider_message_id)

The mailbox is opened read-only, so nothing in it is changed or marked read."""
from __future__ import annotations

import email
import imaplib
import logging
import re
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.policy import default as default_policy
from email.utils import getaddresses, parseaddr
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Organization, OutboxMessage, Reply, User
from ..secret_box import decrypt
from ..security import audit, notify
from . import replies as R

log = logging.getLogger("agentjerry.inbox")

# Swapped for a fake in tests; never called in test mode runs.
IMAP_FACTORY: Callable[[str, int], Any] = lambda host, port: imaplib.IMAP4_SSL(host, port, timeout=30)

FIRST_SYNC_DAYS = 14
MAX_PER_SYNC = 200
_BOUNCE_SENDERS = re.compile(r"^(mailer-daemon|postmaster|mail-daemon|bounce[s]?)@", re.I)


class InboxError(RuntimeError):
    pass


def inbox_config(settings: dict[str, Any]) -> dict[str, Any] | None:
    """IMAP settings derived from the saved SMTP account, or None when reading is off."""
    cfg = (settings or {}).get("smtp") or {}
    # only while real email is on: sandbox emails never reach anyone, so there is nothing to read
    if not cfg.get("enabled") or not cfg.get("read_replies") or not cfg.get("username") or not cfg.get("password"):
        return None
    host = cfg.get("imap_host") or re.sub(r"^smtp\.", "imap.", cfg.get("host") or "")
    if not host:
        return None
    return {"host": host, "port": int(cfg.get("imap_port") or 993), "username": cfg["username"],
            "password": cfg["password"], "own": {cfg["username"].lower(), (cfg.get("from_email") or "").lower()}}


def _ids(value: str | None) -> list[str]:
    return re.findall(r"<[^<>\s]+>", value or "")


def _text(msg: EmailMessage) -> str:
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    body = part.get_content()
    if part.get_content_type() == "text/html":
        body = re.sub(r"(?is)<(script|style).*?</\1>", " ", body)
        body = re.sub(r"(?i)<br\s*/?>|</p>", "\n", body)
        body = re.sub(r"<[^>]+>", " ", body)
    return body


def strip_quoted(body: str) -> str:
    """Keep only what the person wrote: drop the quoted original below it."""
    out = []
    for line in body.replace("\r\n", "\n").split("\n"):
        s = line.strip()
        if s.startswith(">") or re.match(r"^On .{4,120} wrote:\s*$", s) or s.startswith("-----Original Message-----") \
                or re.match(r"^From:\s.+", s) and out:
            break
        out.append(line)
    return "\n".join(out).strip()


def _is_bulk(msg: EmailMessage) -> bool:
    prec = (msg.get("Precedence") or "").lower()
    return bool(msg.get("List-Id") or msg.get("List-Unsubscribe")) or prec in ("bulk", "list", "junk")


def _bounce_recipients(msg: EmailMessage) -> list[str]:
    found = [a for _, a in getaddresses(msg.get_all("X-Failed-Recipients", []))]
    for part in msg.walk():
        if part.get_content_type() in ("message/delivery-status", "text/plain"):
            payload = part.get_payload(decode=True) or b""
            if not payload and part.is_multipart():
                payload = "".join(str(p) for p in part.get_payload()).encode()
            found += re.findall(r"(?im)^(?:Final|Original)-Recipient:\s*rfc822;\s*<?([^\s>]+@[^\s>]+)>?",
                                payload.decode("utf-8", "replace"))
    return sorted({a.strip().lower() for a in found if "@" in a})


def _is_bounce(msg: EmailMessage, sender: str) -> bool:
    return bool(_BOUNCE_SENDERS.match(sender)) or msg.get_content_type() == "multipart/report" \
        or bool(msg.get("X-Failed-Recipients"))


def _match_outbox(db: Session, org_id: str, msg: EmailMessage, sender: str) -> tuple[OutboxMessage | None, str]:
    refs = _ids(msg.get("In-Reply-To")) + list(reversed(_ids(msg.get("References"))))
    for mid in refs:
        m = db.scalars(select(OutboxMessage).where(OutboxMessage.org_id == org_id, OutboxMessage.message_id == mid)).first()
        if m:
            return m, "thread"
    m = db.scalars(select(OutboxMessage).where(OutboxMessage.org_id == org_id, OutboxMessage.to.ilike(sender))
                   .order_by(OutboxMessage.sent_at.desc())).first()
    return (m, "address") if m else (None, "")


def handle_message(db: Session, org: Organization, raw: bytes, own: set[str]) -> str:
    """Process one fetched email. Returns what happened: reply, bounce, duplicate,
    own, bulk or unmatched."""
    msg = email.message_from_bytes(raw, policy=default_policy)
    name, sender = parseaddr(str(msg.get("From") or ""))
    sender = sender.strip().lower()
    provider_id = (_ids(msg.get("Message-ID")) or [None])[0]
    if provider_id and db.scalars(select(Reply).where(Reply.org_id == org.id, Reply.provider_message_id == provider_id)).first():
        return "duplicate"
    if sender in own:
        return "own"
    if _is_bounce(msg, sender):
        hit = 0
        for addr in _bounce_recipients(msg):
            m = db.scalars(select(OutboxMessage).where(OutboxMessage.org_id == org.id, OutboxMessage.to.ilike(addr))
                           .order_by(OutboxMessage.sent_at.desc())).first()
            if m is None:
                continue
            m.status, m.error = "failed", "Bounced: the address doesn't accept email."
            R.add_suppression(db, org.id, addr, "Email bounced: the address doesn't accept email.", "bounce", "AgentJerry")
            audit(db, org.id, "AgentJerry", "email.bounced", "outbox", m.id, f"Email to {addr} bounced")
            hit += 1
        return "bounce" if hit else "unmatched"
    if _is_bulk(msg):
        return "bulk"
    out, how = _match_outbox(db, org.id, msg, sender)
    if out is None:
        return "unmatched"
    body = strip_quoted(_text(msg)) or "(empty reply)"
    rep = R.record_reply(db, org, sender, body[:10000], str(msg.get("Subject") or "")[:300], name or "",
                         outbox_id=out.id, actor="Mailbox")
    rep.provider_message_id = provider_id
    log.info("reply from %s matched by %s", sender, how)
    return "reply"


def sync_org(db: Session, org: Organization) -> dict[str, Any]:
    """Check the org's mailbox once. Raises InboxError with a plain message on failure."""
    cfg = inbox_config(org.settings or {})
    if cfg is None:
        raise InboxError("Turn on reading replies and save a mailbox username and app password first.")
    state = dict((org.settings or {}).get("inbox_sync") or {})
    last_uid = int(state.get("last_uid") or 0)
    counts: dict[str, int] = {}
    try:
        conn = IMAP_FACTORY(cfg["host"], cfg["port"])
    except Exception as exc:
        log.warning("imap connect to %s failed: %s", cfg["host"], exc)
        raise _fail(db, org, state, f"Couldn't reach the mail server {cfg['host']}. Check the SMTP host "
                                    "(replies are read from the matching imap. address) and the internet connection.")
    try:
        try:
            conn.login(cfg["username"], decrypt(cfg["password"]) or "")
        except imaplib.IMAP4.error:
            raise _fail(db, org, state, "The mailbox refused the sign-in. Check the username and app password, "
                                        "and that IMAP is allowed for this account.")
        conn.select("INBOX", readonly=True)
        if last_uid:
            typ, data = conn.uid("search", None, f"UID {last_uid + 1}:*")
        else:
            since = (datetime.now(timezone.utc) - timedelta(days=FIRST_SYNC_DAYS)).strftime("%d-%b-%Y")
            typ, data = conn.uid("search", None, f"SINCE {since}")
        uids = sorted(int(u) for u in (data[0] or b"").split() if int(u) > last_uid)[:MAX_PER_SYNC]
        for uid in uids:
            typ, parts = conn.uid("fetch", str(uid), "(BODY.PEEK[])")
            raw = next((p[1] for p in parts or [] if isinstance(p, tuple)), None)
            if raw:
                with db.begin_nested():
                    outcome = handle_message(db, org, raw, cfg["own"])
                counts[outcome] = counts.get(outcome, 0) + 1
            last_uid = max(last_uid, uid)
    finally:
        try:
            conn.logout()
        except Exception:
            pass
    state.update(last_uid=last_uid, last_synced_at=datetime.now(timezone.utc).isoformat(), last_error=None,
                 last_counts=counts)
    org.settings = {**(org.settings or {}), "inbox_sync": state}
    db.commit()
    return {"checked": sum(counts.values()), "replies": counts.get("reply", 0), "bounces": counts.get("bounce", 0),
            "skipped": sum(v for k, v in counts.items() if k not in ("reply", "bounce")), "last_synced_at": state["last_synced_at"]}


def _fail(db: Session, org: Organization, state: dict, message: str) -> InboxError:
    first_time = state.get("last_error") != message
    state.update(last_error=message, last_failed_at=datetime.now(timezone.utc).isoformat())
    org.settings = {**(org.settings or {}), "inbox_sync": state}
    if first_time:  # tell the admins once, not every five minutes
        for admin in db.scalars(select(User).where(User.org_id == org.id, User.role == "admin")):
            notify(db, org.id, "info", "Couldn't read replies from your mailbox", message, "/settings", user_id=admin.id)
    db.commit()
    return InboxError(message)


def sync_all() -> None:
    """Scheduler job: check every workspace that has reading replies turned on."""
    from ..db import SessionLocal
    with SessionLocal() as db:
        for org in db.scalars(select(Organization)).all():
            if inbox_config(org.settings or {}) is None:
                continue
            try:
                sync_org(db, org)
            except InboxError as exc:
                log.warning("inbox sync failed for %s: %s", org.id, exc)
            except Exception:  # pragma: no cover - keep the scheduler alive
                db.rollback()
                log.exception("inbox sync crashed for %s", org.id)
