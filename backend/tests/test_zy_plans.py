"""Plan limits are enforced by the server. Runs late (the workspace reset in the last test
file cleans up the padded outbox rows)."""
from datetime import datetime, timezone

from sqlalchemy import func, select

PROMPT = ("Every Monday, check plan_leads.csv, identify new leads, generate personalized "
          "follow-up emails, and show them to me before sending.")
LEADS = "Name,Email,Company,Status\n" + "".join(f"Lead {i},lead{i}@plantest.example,Co {i},New\n" for i in range(6))


def test_free_plan_limits(client, auth):
    from app.db import SessionLocal
    from app.models import Agent, OutboxMessage
    org_id = client.get("/api/auth/me", headers=auth).json()["org"]["id"]

    # its own lead list, so earlier tests can't change what this one sees
    import io
    r = client.post("/api/files", headers=auth, files={"file": ("plan_leads.csv", io.BytesIO(LEADS.encode()), "text/csv")})
    assert r.status_code == 200, r.text
    # an agent waiting for approval, built while on Business
    a = client.post("/api/studio", headers=auth, json={"prompt": PROMPT}).json()
    assert a["questions"] == [], a["questions"]
    client.post(f"/api/agents/{a['id']}/runs", headers=auth, json={"mode": "test"})
    client.post(f"/api/agents/{a['id']}/deploy", headers=auth)
    run = client.post(f"/api/agents/{a["id"]}/runs", headers=auth, json={"mode": "live"}).json()
    assert "id" in run, run
    run = client.get(f"/api/runs/{run['id']}", headers=auth).json()
    ap = client.get(f"/api/approvals/{run['approval_id']}", headers=auth).json()
    assert len(ap["items"]) >= 2

    # real email on, then move to Free: Free doesn't include real email, so it's switched off
    client.patch("/api/settings", headers=auth, json={"smtp": {"enabled": True, "host": "smtp.example.com", "port": 587,
                                                               "username": "u", "password": "p", "from_email": "x@brightpath.example"}})
    u = client.patch("/api/plan", headers=auth, json={"plan": "free"}).json()
    assert u["plan"]["id"] == "free" and u["billing"] == "test"
    assert client.get("/api/settings", headers=auth).json()["smtp"]["enabled"] is False
    r = client.patch("/api/settings", headers=auth, json={"smtp": {"enabled": True, "host": "smtp.example.com",
                                                                   "port": 587, "from_email": "x@brightpath.example"}})
    assert r.status_code == 402 and "sandbox outbox only" in r.json()["detail"]

    # agents: Free includes 1 and this workspace has more, so a new one is refused (and so is a copy)
    r = client.post("/api/studio", headers=auth, json={"prompt": PROMPT})
    assert r.status_code == 402 and "includes 1 agent" in r.json()["detail"] and r.json()["plan_limit"] is True
    assert client.post(f"/api/agents/{a['id']}/duplicate", headers=auth).status_code == 402
    with SessionLocal() as db:
        agents_before = db.scalar(select(func.count()).select_from(Agent).where(Agent.org_id == org_id))

    # seats: Free includes 2
    r = client.post("/api/team/invite", headers=auth, json={"email": "extra.person@brightpath.example"})
    assert r.status_code == 402 and "seats are taken" in r.json()["detail"]

    # emails: pad this month's count to 99, then approve every draft — exactly one goes out
    with SessionLocal() as db:
        used = db.scalar(select(func.count()).select_from(OutboxMessage).where(
            OutboxMessage.org_id == org_id, OutboxMessage.status == "sent",
            OutboxMessage.sent_at >= datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)))
        for i in range(max(0, 99 - used)):
            db.add(OutboxMessage(org_id=org_id, agent_id=a["id"], execution_id="pad", idempotency_key=f"pad:{i}",
                                 to=f"pad{i}@acme.example", subject="x", body="x"))
        db.commit()
    assert client.get("/api/usage", headers=auth).json()["usage"]["emails_this_month"] == max(99, used)
    client.post(f"/api/approvals/{ap['id']}/decide", headers=auth,
                json={"decisions": [{"id": it["id"], "status": "approved"} for it in ap["items"]]})
    done = client.get(f"/api/runs/{run['id']}", headers=auth).json()
    send = next(l for l in done["logs"] if l["tool"] == "email.send")
    expected_sent = 1 if used <= 99 else 0
    assert send["output"]["sent"] == expected_sent
    assert all("Monthly email limit" in f["error"] for f in send["output"]["failed"])
    assert len(send["output"]["failed"]) == len(ap["items"]) - expected_sent
    assert client.get("/api/usage", headers=auth).json()["usage"]["emails_this_month"] == max(100, used)

    # back to Business: everything is allowed again
    client.patch("/api/plan", headers=auth, json={"plan": "business"})
    assert client.post("/api/studio", headers=auth, json={"prompt": PROMPT}).status_code == 200
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Agent).where(Agent.org_id == org_id)) == agents_before + 1


def test_only_admins_change_the_plan(client):
    arun = client.post("/api/auth/login", json={"email": "arun@brightpath.example", "password": "demo1234"}).json()["token"]
    h = {"Authorization": f"Bearer {arun}"}
    assert client.patch("/api/plan", headers=h, json={"plan": "free"}).status_code == 403
    assert client.get("/api/usage", headers=h).json()["plan"]["id"] == "business"
