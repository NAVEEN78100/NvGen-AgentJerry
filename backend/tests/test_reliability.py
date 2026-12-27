"""Reliability: runs resume after a restart without sending twice, the daily
digest, and live run progress over server-sent events."""
import json
from datetime import timedelta

import pytest
from sqlalchemy import func, select

PROMPT = ("Every Monday, check my sales spreadsheet, identify new leads, generate personalized "
          "follow-up emails, and show them to me before sending.")


def _sent_live_run(client, auth):
    """A live run that sent its approved emails: (agent id, run id)."""
    a = client.post("/api/studio", headers=auth, json={"prompt": PROMPT}).json()
    assert client.post(f"/api/agents/{a['id']}/runs", headers=auth, json={"mode": "test"}).status_code == 200
    client.post(f"/api/agents/{a['id']}/deploy", headers=auth)
    run = client.post(f"/api/agents/{a['id']}/runs", headers=auth, json={"mode": "live"}).json()
    run = client.get(f"/api/runs/{run['id']}", headers=auth).json()
    assert run["status"] == "awaiting_approval"
    ap = client.get(f"/api/approvals/{run['approval_id']}", headers=auth).json()
    client.post(f"/api/approvals/{ap['id']}/decide", headers=auth,
                json={"decisions": [{"id": it["id"], "status": "approved"} for it in ap["items"]]})
    assert client.get(f"/api/runs/{run['id']}", headers=auth).json()["status"] == "completed"
    return a["id"], run["id"]


def test_interrupted_run_resumes_without_sending_twice(client, auth):
    from app.db import SessionLocal
    from app.models import Execution, ExecutionLog, Notification, OutboxMessage
    from app.runtime.executor import recover_interrupted
    agent_id, run_id = _sent_live_run(client, auth)
    with SessionLocal() as db:
        sent_before = db.scalar(select(func.count()).select_from(OutboxMessage).where(OutboxMessage.execution_id == run_id))
        assert sent_before > 0
        # simulate a crash in the middle of the send step
        send = db.scalars(select(ExecutionLog).where(ExecutionLog.execution_id == run_id,
                                                     ExecutionLog.tool == "email.send")).one()
        ex = db.get(Execution, run_id)
        ex.status, ex.finished_at = "running", None
        ex.context = {**ex.context, "step_index": send.step_index}
        for lg in db.scalars(select(ExecutionLog).where(ExecutionLog.execution_id == run_id,
                                                        ExecutionLog.step_index >= send.step_index)):
            lg.status = "pending"
        send.status = "running"
        db.commit()
    assert recover_interrupted(older_than=timedelta(minutes=10)) == []  # still fresh: another worker may own it
    assert run_id in recover_interrupted()
    run = client.get(f"/api/runs/{run_id}", headers=auth).json()
    assert run["status"] == "completed"
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(OutboxMessage)
                         .where(OutboxMessage.execution_id == run_id)) == sent_before  # nobody emailed twice
        assert db.scalars(select(Notification).where(Notification.title == "A run picked up where it left off")).first()


def test_run_events_stream_ends_when_the_run_is_done(client, auth):
    _, run_id = _sent_live_run(client, auth)
    with client.stream("GET", f"/api/runs/{run_id}/events", headers=auth) as r:
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
        events = [json.loads(line[len("data: "):]) for line in r.iter_lines() if line.startswith("data: ")]
    assert len(events) == 1 and events[0]["status"] == "completed" and events[0]["id"] == run_id


@pytest.fixture()
def smtp_on(client, auth, monkeypatch):
    from app.tools import email_transport as T
    sent = []

    class FakeSMTP:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def starttls(self, **k): pass
        def login(self, *a): pass
        def send_message(self, msg): sent.append(msg)

    monkeypatch.setattr(T.smtplib, "SMTP", FakeSMTP)
    client.patch("/api/settings", headers=auth, json={"smtp": {
        "enabled": True, "host": "smtp.example.com", "port": 587, "username": "u", "password": "p",
        "from_email": "team@brightpath.example", "from_name": "NvGen-AgentJerry"}})
    yield sent
    client.patch("/api/settings", headers=auth, json={"smtp": {"enabled": False}})


def test_daily_digest_goes_only_to_people_who_turned_it_on(client, auth, smtp_on):
    from app.runtime import digest
    prefs = client.get("/api/me/prefs", headers=auth).json()
    assert prefs["email_digest"] is False and prefs["email_on"] is True
    assert prefs["preview"]["pending"] >= 1  # the seeded finance batch waits for Naveen
    assert digest.send_all().get("sent", 0) == 0  # nobody opted in yet
    assert client.patch("/api/me/prefs", headers=auth, json={"email_digest": True}).json()["email_digest"] is True
    try:
        out = digest.send_all()
        assert out.get("sent") == 1
        msg = smtp_on[-1]
        assert msg["To"].addresses[0].addr_spec == "naveen@brightpath.example"
        body = msg.get_content()
        assert "Waiting for your approval" in body and "/approvals/" in body and "Turn it off" in body
        # send-now works for anyone, even with nothing to report
        r = client.post("/api/me/digest/send", headers=auth)
        assert r.status_code == 200 and len(smtp_on) == 2
    finally:
        client.patch("/api/me/prefs", headers=auth, json={"email_digest": False})


def test_digest_send_now_needs_real_email(client, auth):
    client.patch("/api/settings", headers=auth, json={"smtp": {"enabled": False}})
    r = client.post("/api/me/digest/send", headers=auth)
    assert r.status_code == 409 and "sandbox" in r.json()["detail"]


def test_run_events_stream_ends_quietly_when_the_run_disappears(client, auth):
    import threading

    from app.db import SessionLocal
    from app.models import Execution, ExecutionLog
    _, run_id = _sent_live_run(client, auth)
    with SessionLocal() as db:
        db.get(Execution, run_id).status = "running"  # still going when the viewer opens it
        db.commit()

    def remove_run():  # removed mid-stream. TestClient only returns once the stream has ended,
        with SessionLocal() as db:  # so this has to happen from another thread, not inside the `with`
            db.query(ExecutionLog).filter(ExecutionLog.execution_id == run_id).delete()
            db.query(Execution).filter(Execution.id == run_id).delete()
            db.commit()

    timer = threading.Timer(1.0, remove_run)
    timer.start()
    try:
        with client.stream("GET", f"/api/runs/{run_id}/events", headers=auth) as r:
            assert r.status_code == 200
            events = [json.loads(line[6:]) for line in r.iter_lines() if line.startswith("data: ")]
    finally:
        timer.join()
    # the viewer saw the run while it existed, then the stream finished instead of erroring
    assert len(events) == 1 and events[0]["status"] == "running"




def test_theme_choice_is_saved_to_the_account(client, auth):
    assert client.patch("/api/me/prefs", headers=auth, json={"theme": "dark"}).json()["theme"] == "dark"
    assert client.get("/api/me/prefs", headers=auth).json()["theme"] == "dark"
    assert client.patch("/api/me/prefs", headers=auth, json={"theme": "purple"}).status_code == 422
    client.patch("/api/me/prefs", headers=auth, json={"theme": "system"})
