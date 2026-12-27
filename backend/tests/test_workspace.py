"""Workspace preferences replace fixed values: name, minutes saved per email,
the call times suggested replies offer, and what the sign-in page shows."""
import re

from sqlalchemy import func, select


def _single_org() -> bool:
    from app.db import SessionLocal
    from app.models import Organization
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(Organization)) == 1


def test_public_config_lists_demo_accounts_only_in_demo_mode(client, monkeypatch):
    from app import config
    c = client.get("/api/public/config").json()
    # one company: its name; several companies: none, since the page can't know which is yours
    assert c["workspace"] == ("Brightpath Software" if _single_org() else None)
    emails = [a["email"] for a in c["demo_accounts"]]
    assert "naveen@brightpath.example" in emails and c["demo_password"] == "demo1234"
    assert all("@brightpath.example" in e for e in emails)
    monkeypatch.setattr(config, "IS_PRODUCTION", True)
    assert client.get("/api/public/config").json()["demo_accounts"] == []
    monkeypatch.setattr(config, "IS_PRODUCTION", False)
    monkeypatch.setattr(config, "SEED_DEMO", False)
    assert client.get("/api/public/config").json()["demo_accounts"] == []


def test_workspace_preferences_drive_name_hours_and_call_times(client, auth):
    before = client.get("/api/settings", headers=auth).json()["workspace"]
    try:
        bad = client.patch("/api/settings", headers=auth, json={"workspace": {"meeting_times": ["25:00"]}})
        assert bad.status_code == 422
        r = client.patch("/api/settings", headers=auth, json={"workspace": {
            "name": "NvGen Labs", "minutes_per_email": 10, "meeting_times": ["9:30", "16:00"], "meeting_minutes": 30}})
        assert r.status_code == 200, r.text
        w = r.json()["workspace"]
        assert w == {"name": "NvGen Labs", "minutes_per_email": 10, "meeting_times": ["09:30", "16:00"], "meeting_minutes": 30,
                     "audit_retention_days": 365}
        assert client.get("/api/auth/me", headers=auth).json()["org"]["name"] == "NvGen Labs"
        assert client.get("/api/public/config").json()["workspace"] == ("NvGen Labs" if _single_org() else None)
        assert client.get("/api/dashboard", headers=auth).json()["kpis"]["minutes_per_item"] == 10

        from app.db import SessionLocal
        from app.models import Agent, OutboxMessage
        org_id = client.get("/api/auth/me", headers=auth).json()["org"]["id"]
        with SessionLocal() as db:  # one sent email of our own, so this test doesn't depend on others
            agent = db.scalars(select(Agent).where(Agent.org_id == org_id).order_by(Agent.created_at)).first()
            m = OutboxMessage(org_id=org_id, agent_id=agent.id, execution_id="run_ws_test", idempotency_key="ws-test:1",
                              to="kiran@acme.example", to_name="Kiran", subject="Hello", body="Hi Kiran")
            db.add(m)
            db.commit()
            msg = {"id": m.id}
        rep = client.post(f"/api/outbox/{msg['id']}/reply", headers=auth,
                          json={"body": "Sounds great, I'm interested. Let's set up a call."}).json()
        from app.db import SessionLocal
        from app.models import Reply
        with SessionLocal() as db:
            suggested = db.get(Reply, rep["id"]).suggested_reply
        assert "30-minute call" in suggested and "NvGen Labs" in suggested  # signature uses the workspace name
        assert re.search(r"(Monday|Tuesday|Wednesday|Thursday|Friday) \d{1,2} \w{3} at 9:30 AM", suggested), suggested
        assert "Tuesday at 11:00 AM or Thursday at 3:00 PM" not in suggested
    finally:
        client.patch("/api/settings", headers=auth, json={"workspace": {
            "name": before["name"], "minutes_per_email": before["minutes_per_email"],
            "meeting_times": before["meeting_times"], "meeting_minutes": before["meeting_minutes"]}})


def test_simulated_replies_only_for_sandbox_emails(client, auth):
    from app.db import SessionLocal
    from app.models import Agent, OutboxMessage
    org_id = client.get("/api/auth/me", headers=auth).json()["org"]["id"]
    with SessionLocal() as db:
        agent = db.scalars(select(Agent).where(Agent.org_id == org_id).order_by(Agent.created_at)).first()
        m = OutboxMessage(org_id=org_id, agent_id=agent.id, execution_id="run_real", idempotency_key="ws-test:real",
                          to="real@acme.example", to_name="Real", subject="Hi", body="x", transport="smtp")
        db.add(m)
        db.commit()
        mid = m.id
    r = client.post(f"/api/outbox/{mid}/reply", headers=auth, json={"body": "I'm interested"})
    assert r.status_code == 409 and "real inbox" in r.json()["detail"]


def test_meeting_slots_skip_weekends():
    from datetime import datetime
    from app.runtime.replies import meeting_slots
    assert meeting_slots(["11:00", "15:00"], datetime(2026, 10, 30, 18, 0)) == \
        ["Monday 2 Nov at 11:00 AM", "Tuesday 3 Nov at 3:00 PM"]
    assert meeting_slots([], datetime(2026, 10, 30)) == []
