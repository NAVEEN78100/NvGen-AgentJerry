"""Daily email digest (9 AM, workspace time zone) for people who turn it on:
approvals waiting for them, interested replies and failed runs from the last
day. Nothing is sent when there is nothing to report, or while the workspace
delivers in sandbox mode."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import config
from ..models import Agent, Approval, Execution, Organization, Reply, User

log = logging.getLogger("agentjerry.digest")


def build(db: Session, user: User, since: datetime | None = None) -> dict[str, Any]:
    """What a person's digest says. Admins see approvals nobody is assigned to as well."""
    since = since or datetime.now(timezone.utc) - timedelta(days=1)
    names = {a.id: a.name for a in db.scalars(select(Agent).where(Agent.org_id == user.org_id))}
    q = select(Approval).where(Approval.org_id == user.org_id, Approval.status == "pending")
    pending = [a for a in db.scalars(q.order_by(Approval.created_at))
               if a.assigned_to == user.id or (user.role == "admin" and not a.assigned_to)]
    interested = db.scalars(select(Reply).where(Reply.org_id == user.org_id, Reply.category == "interested",
                                                Reply.status == "open", Reply.received_at >= since)
                            .order_by(Reply.received_at)).all()
    failed = db.scalars(select(Execution).where(Execution.org_id == user.org_id, Execution.status == "failed",
                                                Execution.mode == "live", Execution.finished_at >= since)).all()
    lines: list[str] = []
    base = config.PUBLIC_URL
    if pending:
        lines.append(f"Waiting for your approval ({len(pending)}):")
        lines += [f"  • {a.title}  {base}/approvals/{a.id}" for a in pending[:10]]
    if interested:
        lines.append(f"\nInterested replies ({len(interested)}):")
        lines += [f"  • {r.from_name or r.from_email}: {r.summary}" for r in interested[:10]]
        lines.append(f"  Open Replies: {base}/replies")
    if failed:
        lines.append(f"\nRuns that failed ({len(failed)}):")
        lines += [f"  • {names.get(e.agent_id, 'An agent')}: {e.error or 'failed'}  {base}/agents/{e.agent_id}/runs/{e.id}"
                  for e in failed[:10]]
    return {"pending": len(pending), "interested": len(interested), "failed": len(failed),
            "empty": not (pending or interested or failed), "text": "\n".join(lines)}


def send_for(db: Session, user: User, force: bool = False) -> str:
    """Send one person's digest. Returns sent | empty | sandbox."""
    from ..tools.email_transport import deliver, smtp_config
    org = db.get(Organization, user.org_id)
    if not smtp_config(org.settings or {}):
        return "sandbox"
    d = build(db, user)
    if d["empty"] and not force:
        return "empty"
    first = user.name.split()[0] if user.name else "there"
    body = (f"Hi {first},\n\nHere’s your NvGen-AgentJerry summary for {org.name}.\n\n"
            + (d["text"] or "Nothing needs you today.")
            + "\n\nYou get this because the daily summary is on. Turn it off in Team > You.")
    deliver(org.settings or {}, user.email, user.name, f"Your daily summary: {d['pending']} waiting, "
            f"{d['interested']} interested, {d['failed']} failed", body)
    return "sent"


def send_all() -> dict[str, int]:
    """Scheduler job (daily, 9 AM)."""
    from ..db import SessionLocal
    out: dict[str, int] = {}
    with SessionLocal() as db:
        for user in db.scalars(select(User).where(User.active.is_not(False))).all():
            if not (user.prefs or {}).get("email_digest"):
                continue
            try:
                r = send_for(db, user)
            except Exception as exc:  # one bad mailbox must not stop the rest
                log.warning("digest for %s failed: %s", user.id, exc)
                r = "failed"
            out[r] = out.get(r, 0) + 1
    return out
