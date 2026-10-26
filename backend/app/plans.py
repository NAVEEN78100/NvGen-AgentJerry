"""Plans and their limits, enforced on the server (never only in the UI).

Prices are placeholders until billing keys (Razorpay / Stripe) are added; in the
meantime an admin can switch plans in Settings, clearly labelled as test mode."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import Agent, Organization, OutboxMessage, User

# None = no limit
PLANS: dict[str, dict[str, Any]] = {
    "free": {"label": "Free", "agents": 1, "emails_per_month": 100, "seats": 2, "real_email": False,
             "price_inr": 0, "price_usd": 0},
    "team": {"label": "Team", "agents": 20, "emails_per_month": 5000, "seats": 20, "real_email": True,
             "price_inr": 2499, "price_usd": 29},
    "business": {"label": "Business", "agents": None, "emails_per_month": None, "seats": None, "real_email": True,
                 "price_inr": 9999, "price_usd": 119},
}


class LimitReached(Exception):
    """A plan limit; the message says what happened and how to get more."""


def plan_of(org: Organization) -> dict[str, Any]:
    return {"id": org.plan if org.plan in PLANS else "team", **PLANS.get(org.plan, PLANS["team"])}


def _month_start() -> datetime:
    now = datetime.now(timezone.utc)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def usage(db: Session, org: Organization) -> dict[str, int]:
    return {
        "agents": db.scalar(select(func.count()).select_from(Agent).where(Agent.org_id == org.id)) or 0,
        "emails_this_month": db.scalar(select(func.count()).select_from(OutboxMessage).where(
            OutboxMessage.org_id == org.id, OutboxMessage.status == "sent", OutboxMessage.transport != "test",
            OutboxMessage.sent_at >= _month_start())) or 0,
        "seats": db.scalar(select(func.count()).select_from(User).where(
            User.org_id == org.id, User.active.is_not(False))) or 0,
    }


def _upgrade(plan: dict) -> str:
    return " An admin can upgrade the plan in Settings." if plan["id"] != "business" else ""


def check_new_agent(db: Session, org: Organization) -> None:
    p, u = plan_of(org), usage(db, org)
    if p["agents"] is not None and u["agents"] >= p["agents"]:
        raise LimitReached(f"The {p['label']} plan includes {p['agents']} agent{'s' if p['agents'] != 1 else ''}, "
                           f"and this workspace has {u['agents']}.{_upgrade(p)}")


def check_new_seat(db: Session, org: Organization) -> None:
    p, u = plan_of(org), usage(db, org)
    if p["seats"] is not None and u["seats"] >= p["seats"]:
        raise LimitReached(f"The {p['label']} plan includes {p['seats']} people, and all seats are taken.{_upgrade(p)}")


def check_real_email(org: Organization) -> None:
    p = plan_of(org)
    if not p["real_email"]:
        raise LimitReached(f"The {p['label']} plan sends to the sandbox outbox only.{_upgrade(p)}")


def emails_left(db: Session, org: Organization) -> int | None:
    p = plan_of(org)
    if p["emails_per_month"] is None:
        return None
    return max(0, p["emails_per_month"] - usage(db, org)["emails_this_month"])
