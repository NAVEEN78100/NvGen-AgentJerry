"""Self-service accounts: invites, forgot password, deactivation."""
import re
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

GOOD_PW = "lantern-river-77"


@pytest.fixture()
def outbox_smtp(client, auth, monkeypatch):
    """Turn real delivery on with a fake SMTP server that records every email."""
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


def _link(msg, kind):
    return re.search(rf"/{kind}/([A-Za-z0-9_-]+)", msg.get_content()).group(1)


def test_invite_in_sandbox_shows_link_and_accept_signs_in(client, auth):
    r = client.post("/api/team/invite", headers=auth, json={"email": "kavya@brightpath.example", "name": "Kavya", "role": "member"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["emailed"] is False and body["invited"] is True
    token = body["invite_link"].rsplit("/", 1)[1]
    assert client.post("/api/auth/login", json={"email": "kavya@brightpath.example", "password": ""}).status_code == 401
    info = client.get(f"/api/auth/invite/{token}").json()
    assert info["email"] == "kavya@brightpath.example" and info["org"] == "Brightpath Software"
    weak = client.post(f"/api/auth/invite/{token}", json={"name": "Kavya Rao", "password": "password123"})
    assert weak.status_code == 422  # rules apply, and the link still works after a refusal
    ok = client.post(f"/api/auth/invite/{token}", json={"name": "Kavya Rao", "password": GOOD_PW})
    assert ok.status_code == 200 and ok.json()["user"]["name"] == "Kavya Rao"
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {ok.json()['token']}"})
    assert me.status_code == 200
    assert client.post(f"/api/auth/invite/{token}", json={"name": "Xavier", "password": GOOD_PW}).status_code == 410
    assert client.post("/api/auth/login", json={"email": "kavya@brightpath.example", "password": GOOD_PW}).status_code == 200
    # an existing account can't be invited again; members can't invite
    assert client.post("/api/team/invite", headers=auth, json={"email": "kavya@brightpath.example"}).status_code == 409
    kavya = {"Authorization": f"Bearer {ok.json()['token']}"}
    assert client.post("/api/team/invite", headers=kavya, json={"email": "x@brightpath.example"}).status_code == 403


def test_invite_by_real_email_hides_link_and_expires(client, auth, outbox_smtp):
    r = client.post("/api/team/invite", headers=auth, json={"email": "rohit@brightpath.example", "name": "Rohit"}).json()
    assert r["emailed"] is True and "invite_link" not in r
    msg = outbox_smtp[-1]
    assert msg["To"].addresses[0].addr_spec == "rohit@brightpath.example" and "invited you" in msg["Subject"]
    token = _link(msg, "invite")
    from app.db import SessionLocal
    from app.models import AccountToken
    from app.api.accounts import _hash
    with SessionLocal() as db:
        t = db.scalars(select(AccountToken).where(AccountToken.token_hash == _hash(token))).one()
        t.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
    r = client.post(f"/api/auth/invite/{token}", json={"name": "Rohit", "password": GOOD_PW})
    assert r.status_code == 410 and "expired" in r.json()["detail"]
    # re-inviting issues a fresh link that works
    client.post("/api/team/invite", headers=auth, json={"email": "rohit@brightpath.example", "name": "Rohit"})
    fresh = _link(outbox_smtp[-1], "invite")
    assert client.post(f"/api/auth/invite/{fresh}", json={"name": "Rohit", "password": GOOD_PW}).status_code == 200


def test_forgot_password_is_enumeration_safe_and_single_use(client, auth, outbox_smtp):
    from app import security
    security._hits.clear()
    known = client.post("/api/auth/forgot", json={"email": "arun@brightpath.example"})
    unknown = client.post("/api/auth/forgot", json={"email": "nobody@brightpath.example"})
    assert known.status_code == unknown.status_code == 200
    assert known.json() == unknown.json()
    assert len(outbox_smtp) == 1  # only the real account got an email
    token = _link(outbox_smtp[-1], "reset")
    assert client.get(f"/api/auth/reset/{token}").json()["email"] == "arun@brightpath.example"
    assert client.post(f"/api/auth/reset/{token}", json={"password": "short"}).status_code == 422
    assert client.post(f"/api/auth/reset/{token}", json={"password": GOOD_PW}).status_code == 200
    assert client.post(f"/api/auth/reset/{token}", json={"password": GOOD_PW}).status_code == 410  # used
    assert client.post("/api/auth/login", json={"email": "arun@brightpath.example", "password": "demo1234"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": "arun@brightpath.example", "password": GOOD_PW}).status_code == 200
    # a second request replaces the first link; requests are capped quietly with the same answer
    client.post("/api/auth/forgot", json={"email": "arun@brightpath.example"})
    first = _link(outbox_smtp[-1], "reset")
    client.post("/api/auth/forgot", json={"email": "arun@brightpath.example"})
    second = _link(outbox_smtp[-1], "reset")
    assert client.get(f"/api/auth/reset/{first}").status_code == 410
    capped = client.post("/api/auth/forgot", json={"email": "arun@brightpath.example"})
    assert capped.json() == unknown.json() and len(outbox_smtp) == 3
    # put the demo password back for the tests that follow
    assert client.post(f"/api/auth/reset/{second}", json={"password": GOOD_PW}).status_code == 200
    from app.db import SessionLocal
    from app.models import User
    from app.security import hash_password
    with SessionLocal() as db:
        db.scalars(select(User).where(User.email == "arun@brightpath.example")).one().password_hash = hash_password("demo1234")
        db.commit()
    security._hits.clear()


def test_deactivate_moves_approvals_and_blocks_sign_in(client, auth):
    from app.db import SessionLocal
    from app.models import Approval
    r = client.post("/api/team/invite", headers=auth, json={"email": "meera@brightpath.example", "name": "Meera", "role": "admin"}).json()
    token = r["invite_link"].rsplit("/", 1)[1]
    meera = client.post(f"/api/auth/invite/{token}", json={"name": "Meera", "password": GOOD_PW}).json()
    meera_auth = {"Authorization": f"Bearer {meera['token']}"}
    with SessionLocal() as db:  # hand her the seeded finance batch
        ap = db.scalars(select(Approval).where(Approval.status == "pending")).first()
        original, ap_id = ap.assigned_to, ap.id
        ap.assigned_to = meera["user"]["id"]
        db.commit()
    me = client.get("/api/auth/me", headers=auth).json()["user"]
    assert client.post(f"/api/team/{me['id']}/deactivate", headers=auth).status_code == 409  # not yourself
    r = client.post(f"/api/team/{meera['user']['id']}/deactivate", headers=auth)
    assert r.status_code == 200 and r.json()["approvals_moved"] == 1 and r.json()["active"] is False
    with SessionLocal() as db:
        assert db.get(Approval, ap_id).assigned_to == me["id"] == original
    assert client.get("/api/auth/me", headers=meera_auth).status_code == 401  # immediately, not at expiry
    r = client.post("/api/auth/login", json={"email": "meera@brightpath.example", "password": GOOD_PW})
    assert r.status_code == 403 and "deactivated" in r.json()["detail"]
    members = {m["email"]: m for m in client.get("/api/team", headers=auth).json()}
    assert members["meera@brightpath.example"]["active"] is False
    assert client.post(f"/api/team/{meera['user']['id']}/activate", headers=auth).json()["active"] is True
    assert client.post("/api/auth/login", json={"email": "meera@brightpath.example", "password": GOOD_PW}).status_code == 200
