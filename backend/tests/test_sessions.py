"""Sign-in sessions, activity-log export and retention, and first-run setup."""
import csv
import io
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select

EMAIL, PW = "naveen@brightpath.example", "demo1234"


def _device(ua="Mozilla/5.0 (Windows NT 10.0) Chrome/130", email="arun@brightpath.example"):
    """A separate browser: its own cookie jar, same running app. Uses Arun so ending
    sessions here never touches the shared signed-in admin other tests rely on."""
    from app.main import app
    c = TestClient(app, headers={"user-agent": ua})
    r = c.post("/api/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200, r.text
    return c, {"Authorization": f"Bearer {r.json()['token']}"}


def test_refresh_rotates_the_cookie_and_logout_ends_access():
    from app import config
    c, auth = _device()
    first = c.cookies.get(config.REFRESH_COOKIE)
    assert first
    r = c.post("/api/auth/refresh")
    assert r.status_code == 200 and r.json()["user"]["email"] == "arun@brightpath.example"
    second = c.cookies.get(config.REFRESH_COOKIE)
    assert second and second != first
    stale = TestClient(c.app)  # the old cookie no longer works once replaced
    stale.cookies.set(config.REFRESH_COOKIE, first, path="/api/auth")
    assert stale.post("/api/auth/refresh").json()["token"] is None
    new_auth = {"Authorization": f"Bearer {r.json()['token']}"}
    assert c.get("/api/auth/me", headers=new_auth).status_code == 200
    assert c.post("/api/auth/logout", headers=new_auth).status_code == 200
    assert c.get("/api/auth/me", headers=new_auth).status_code == 401  # ended at once, not at expiry
    assert c.post("/api/auth/refresh").json()["token"] is None


def test_expired_access_token_renews_from_the_cookie(monkeypatch):
    from app import config
    monkeypatch.setattr(config, "ACCESS_TTL_MINUTES", -1)  # every new access token is already expired
    c, auth = _device()
    r = c.get("/api/auth/me", headers=auth)
    assert r.status_code == 401 and "expired" in r.json()["detail"]
    monkeypatch.setattr(config, "ACCESS_TTL_MINUTES", 15)
    token = c.post("/api/auth/refresh").json()["token"]
    assert c.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 200


def test_device_list_and_sign_out_everywhere_else():
    phone, phone_auth = _device("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0) Safari/605")
    laptop, laptop_auth = _device("Mozilla/5.0 (Windows NT 10.0) Chrome/130")
    devices = laptop.get("/api/auth/sessions", headers=laptop_auth).json()
    names = {d["device"] for d in devices}
    assert "Safari on iPhone" in names and "Chrome on Windows" in names
    assert sum(d["current"] for d in devices) == 1
    ended = laptop.post("/api/auth/sessions/sign-out-others", headers=laptop_auth).json()["ended"]
    assert ended >= 1
    assert phone.get("/api/auth/me", headers=phone_auth).status_code == 401
    assert laptop.get("/api/auth/me", headers=laptop_auth).status_code == 200
    assert [d["current"] for d in laptop.get("/api/auth/sessions", headers=laptop_auth).json()] == [True]


def test_activity_export_is_admin_only_csv(client, auth):
    from app.db import SessionLocal
    from app.models import AuditEvent
    org_id = client.get("/api/auth/me", headers=auth).json()["org"]["id"]
    with SessionLocal() as db:
        db.add(AuditEvent(org_id=org_id, actor="Naveen", action="test.note", entity_type="note", entity_id="1",
                          detail="=HYPERLINK(\"http://evil\")", meta={}))
        db.commit()
    r = client.get("/api/activity/export", headers=auth)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert rows[0] == ["When (UTC)", "Who", "Action", "Item", "Item id", "Detail"]
    assert ["'=HYPERLINK(\"http://evil\")"] == [row[5] for row in rows if row[2] == "test.note"]
    arun = client.post("/api/auth/login", json={"email": "arun@brightpath.example", "password": PW}).json()["token"]
    assert client.get("/api/activity/export", headers={"Authorization": f"Bearer {arun}"}).status_code == 403


def test_retention_removes_old_activity_only(client, auth):
    from app.db import SessionLocal
    from app.models import AuditEvent
    from app.runtime import housekeeping
    org_id = client.get("/api/auth/me", headers=auth).json()["org"]["id"]
    assert client.patch("/api/settings", headers=auth, json={"workspace": {"audit_retention_days": 10}}).status_code == 422
    assert client.patch("/api/settings", headers=auth, json={"workspace": {"audit_retention_days": 30}}).status_code == 200
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        for days, tag in ((40, "old"), (20, "recent")):
            db.add(AuditEvent(org_id=org_id, actor="Naveen", action=f"retention.{tag}", entity_type="note",
                              entity_id=tag, detail="", meta={}, created_at=now - timedelta(days=days)))
        db.commit()
    try:
        housekeeping.run()
        with SessionLocal() as db:
            kept = {e.action for e in db.scalars(select(AuditEvent).where(AuditEvent.action.like("retention.%")))}
        assert kept == {"retention.recent"}
    finally:
        client.patch("/api/settings", headers=auth, json={"workspace": {"audit_retention_days": 365}})


def test_setup_is_refused_once_a_workspace_exists(client):
    r = client.post("/api/setup", json={"company": "Another Co", "name": "Someone", "email": "x@another.example",
                                        "password": "lantern-river-77"})
    assert r.status_code == 409


SETUP_SCRIPT = r"""
import json, sys
from fastapi.testclient import TestClient
from app.main import app
out = {}
with TestClient(app) as c:
    out["before"] = c.get("/api/public/config").json()
    bad = c.post("/api/setup", json={"company": "NvGen Labs", "name": "Naveen", "email": "naveen@nvgen.example", "password": "password123"})
    out["weak"] = bad.status_code
    r = c.post("/api/setup", json={"company": "NvGen Labs", "name": "Naveen", "email": "naveen@nvgen.example", "password": "lantern-river-77"})
    out["setup"] = r.status_code
    tok = r.json()["token"]
    out["me"] = c.get("/api/auth/me", headers={"Authorization": "Bearer " + tok}).json()
    out["files"] = c.get("/api/files", headers={"Authorization": "Bearer " + tok}).json()
    out["again"] = c.post("/api/setup", json={"company": "Second Co", "name": "Xavier", "email": "x@x.example", "password": "lantern-river-77"}).status_code
    out["after"] = c.get("/api/public/config").json()
print("RESULT" + json.dumps(out))
"""


def test_first_run_setup_on_an_empty_server(tmp_path):
    """A fresh server with no demo data: the sign-in page asks to set up, and setup creates
    a clean workspace with its admin signed in."""
    env = {**os.environ, "AGENTJERRY_DATA_DIR": str(tmp_path), "AGENTJERRY_SEED": "0", "AGENTJERRY_SCHEDULER": "0",
           "AGENTJERRY_DATABASE_URL": f"sqlite:///{tmp_path / 'setup.db'}",  # always a brand-new, empty server
           "AGENTJERRY_SYNC_EXECUTION": "1"}
    backend = Path(__file__).resolve().parent.parent
    p = subprocess.run([sys.executable, "-c", SETUP_SCRIPT], cwd=backend, env=env, capture_output=True, text=True, timeout=120)
    line = next((ln for ln in p.stdout.splitlines() if ln.startswith("RESULT")), None)
    assert line, p.stderr[-2000:]
    out = json.loads(line[len("RESULT"):])
    assert out["before"]["needs_setup"] is True and out["before"]["demo_accounts"] == []
    assert out["weak"] == 422 and out["setup"] == 200 and out["again"] == 409
    assert out["me"]["user"]["role"] == "admin" and out["me"]["org"]["name"] == "NvGen Labs"
    assert out["files"] == []  # no demo spreadsheets
    assert out["after"]["needs_setup"] is False and out["after"]["workspace"] == "NvGen Labs"
