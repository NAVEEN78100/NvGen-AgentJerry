"""Daily tidy-up: drop activity-log entries older than each workspace's
retention setting, and expired or ended sign-in sessions and email links."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, or_, select

from ..db import session_scope
from ..models import AccountToken, AuditEvent, AuthSession, Organization

log = logging.getLogger("agentjerry.housekeeping")


def run() -> dict[str, int]:
    from ..engine.service import workspace_prefs
    now = datetime.now(timezone.utc)
    out = {"audit": 0, "sessions": 0, "links": 0}
    with session_scope() as db:
        for org in db.scalars(select(Organization)).all():
            days = int(workspace_prefs(org)["audit_retention_days"])
            res = db.execute(delete(AuditEvent).where(AuditEvent.org_id == org.id,
                                                      AuditEvent.created_at < now - timedelta(days=days)))
            out["audit"] += res.rowcount or 0
        # keep ended sessions a week for the record, then drop them
        res = db.execute(delete(AuthSession).where(or_(AuthSession.expires_at < now,
                                                       AuthSession.revoked_at < now - timedelta(days=7))))
        out["sessions"] = res.rowcount or 0
        res = db.execute(delete(AccountToken).where(AccountToken.expires_at < now - timedelta(days=7)))
        out["links"] = res.rowcount or 0
    if any(out.values()):
        log.info("housekeeping removed %s", out)
    return out
