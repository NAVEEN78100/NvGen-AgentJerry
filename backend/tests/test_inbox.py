"""Reading replies from a connected mailbox (IMAP), against a simulated mailbox:
matching by thread and by address, skipping lists and our own copies, bounces,
dedupe, the reading position, and a refused sign-in. Plus threading headers on
the emails we send."""
import imaplib
import re
from email.message import EmailMessage

import pytest
from sqlalchemy import select

MAILBOX = "agent@brightpath.example"
PASSWORD = "mailbox-app-pass"


def _mail(frm, subject, body, **headers) -> bytes:
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = frm, MAILBOX, subject
    for k, v in headers.items():
        m[k.replace("_", "-")] = v
    m.set_content(body)
    return m.as_bytes()


class FakeIMAP:
    messages: dict[int, bytes] = {}
    logins: list[str] = []

    def __init__(self, host, port):
        assert host == "imap.example.com" and port == 993
        self.readonly = None

    def login(self, user, password):
        FakeIMAP.logins.append(user)
        if password != PASSWORD:
            raise imaplib.IMAP4.error("[AUTHENTICATIONFAILED] Invalid credentials")

    def select(self, box, readonly=False):
        assert box == "INBOX" and readonly is True  # never changes the mailbox
        return "OK", [b"1"]

    def uid(self, cmd, *args):
        if cmd == "search":
            m = re.match(r"UID (\d+):\*", args[1])
            start = int(m.group(1)) if m else 1
            return "OK", [" ".join(str(u) for u in sorted(self.messages) if u >= start).encode()]
        if cmd == "fetch":
            raw = self.messages[int(args[0])]
            assert args[1] == "(BODY.PEEK[])"  # peek: messages stay unread
            return "OK", [(f"{args[0]} (BODY[] {{{len(raw)}}}".encode(), raw), b")"]
        raise AssertionError(cmd)

    def logout(self):
        pass


@pytest.fixture()
def mailbox(client, auth, monkeypatch):
    from app.runtime import inbox
    monkeypatch.setattr(inbox, "IMAP_FACTORY", FakeIMAP)
    FakeIMAP.messages, FakeIMAP.logins = {}, []
    r = client.patch("/api/settings", headers=auth, json={"smtp": {
        "enabled": True, "host": "smtp.example.com", "port": 587, "username": MAILBOX, "password": PASSWORD,
        "from_email": MAILBOX, "from_name": "Naveen", "read_replies": True}})
    assert r.status_code == 200 and r.json()["smtp"]["read_replies"] is True
    yield FakeIMAP
    client.patch("/api/settings", headers=auth, json={"smtp": {"enabled": False, "read_replies": False}})


def _outbox(client, auth):
    """Three emails 'sent' by one of Priya's agents, each with a Message-ID."""
    from app.db import SessionLocal
    from app.models import Agent, OutboxMessage
    org_id = client.get("/api/auth/me", headers=auth).json()["org"]["id"]
    with SessionLocal() as db:
        agent = db.scalars(select(Agent).where(Agent.org_id == org_id).order_by(Agent.created_at)).first()
        rows = []
        for i, to in enumerate(("lead.one@acme.example", "lead.two@acme.example", "lead.three@acme.example"), 1):
            m = OutboxMessage(org_id=org_id, agent_id=agent.id, execution_id="run_inbox_test",
                              idempotency_key=f"inbox-test:{to}", to=to, to_name=f"Lead {i}",
                              subject=f"Following up {i}", body="Hello", message_id=f"<m{i}@brightpath.example>")
            db.add(m)
            rows.append(m)
        db.commit()
        return {r.to: r.id for r in rows}


def test_sync_matches_replies_skips_noise_and_handles_bounces(client, auth, mailbox):
    from app.db import SessionLocal
    from app.models import OutboxMessage, Reply, Suppression
    ids = _outbox(client, auth)
    mailbox.messages = {
        # 1. a colleague answers on the thread: matched by In-Reply-To, quoted original dropped
        11: _mail("Ravi <colleague@acme.example>", "Re: Following up 1",
                  "Yes, interested! Let's book a call next week.\n\nOn Mon, 3 Nov 2026 at 10:00, Priya wrote:\n> Hello",
                  In_Reply_To="<m1@brightpath.example>", Message_ID="<r1@acme.example>"),
        # 2. no thread headers: matched by sender address, and the unsubscribe is honoured
        12: _mail("lead.two@acme.example", "Re: Following up 2", "Please remove me from your list.",
                  Message_ID="<r2@acme.example>"),
        # 3. newsletter, 4. our own sent copy, 6. unrelated email: all skipped
        13: _mail("news@vendor.example", "Weekly digest", "News", List_Unsubscribe="<mailto:u@vendor.example>",
                  Message_ID="<n1@vendor.example>"),
        14: _mail(MAILBOX, "Following up 1", "Hello", Message_ID="<m1@brightpath.example>"),
        # 5. bounce for lead three
        15: _mail("Mail Delivery Subsystem <mailer-daemon@googlemail.com>", "Delivery Status Notification (Failure)",
                  "Address not found", X_Failed_Recipients="lead.three@acme.example", Message_ID="<b1@google.example>"),
        16: _mail("stranger@elsewhere.example", "Hello", "Unrelated", Message_ID="<s1@elsewhere.example>"),
        # 7. the same reply delivered twice
        17: _mail("Ravi <colleague@acme.example>", "Re: Following up 1", "Yes, interested!",
                  In_Reply_To="<m1@brightpath.example>", Message_ID="<r1@acme.example>"),
    }
    r = client.post("/api/mail/sync", headers=auth)
    assert r.status_code == 200, r.text
    res = r.json()
    assert (res["checked"], res["replies"], res["bounces"], res["skipped"]) == (7, 2, 1, 4)
    assert mailbox.logins == [MAILBOX]

    with SessionLocal() as db:
        r1 = db.scalars(select(Reply).where(Reply.provider_message_id == "<r1@acme.example>")).all()
        assert len(r1) == 1  # deduped
        assert r1[0].outbox_id == ids["lead.one@acme.example"] and r1[0].category == "interested"
        assert "Priya wrote" not in r1[0].body and r1[0].body.startswith("Yes, interested")
        r2 = db.scalars(select(Reply).where(Reply.provider_message_id == "<r2@acme.example>")).one()
        assert r2.outbox_id == ids["lead.two@acme.example"] and r2.category == "unsubscribe"
        blocked = {s.email: s.source for s in db.scalars(select(Suppression))}
        assert blocked.get("lead.two@acme.example") == "reply"
        assert blocked.get("lead.three@acme.example") == "bounce"
        bounced = db.get(OutboxMessage, ids["lead.three@acme.example"])
        assert bounced.status == "failed" and "Bounced" in bounced.error
        assert db.get(OutboxMessage, ids["lead.one@acme.example"]).reply_category == "interested"

    # the reading position moved on: nothing new, nothing re-read
    res2 = client.post("/api/mail/sync", headers=auth).json()
    assert res2["checked"] == 0
    s = client.get("/api/settings", headers=auth).json()
    assert s["inbox"]["last_synced_at"] and s["inbox"]["last_error"] is None
    assert "mail-sync" not in s["smtp"].get("password", "")  # password stays masked


def test_refused_sign_in_is_reported_once(client, auth, mailbox):
    client.patch("/api/settings", headers=auth, json={"smtp": {
        "enabled": True, "host": "smtp.example.com", "port": 587, "username": MAILBOX, "password": "wrong-pass",
        "from_email": MAILBOX, "from_name": "Naveen", "read_replies": True}})
    r = client.post("/api/mail/sync", headers=auth)
    assert r.status_code == 502 and "refused the sign-in" in r.json()["detail"]
    client.post("/api/mail/sync", headers=auth)
    notes = [n for n in client.get("/api/notifications", headers=auth).json()["items"]
             if n["title"] == "Couldn't read replies from your mailbox"]
    assert len(notes) == 1  # told once, not on every check
    assert client.get("/api/settings", headers=auth).json()["inbox"]["last_error"]


def test_sync_needs_reading_turned_on(client, auth):
    client.patch("/api/settings", headers=auth, json={"smtp": {"enabled": False, "read_replies": False}})
    assert client.post("/api/mail/sync", headers=auth).status_code == 409


def test_sent_emails_carry_message_id_and_thread_headers(monkeypatch):
    from app.tools import email_transport as T
    captured = []

    class FakeSMTP:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def starttls(self, **k): pass
        def login(self, *a): pass
        def send_message(self, msg): captured.append(msg)

    monkeypatch.setattr(T.smtplib, "SMTP", FakeSMTP)
    settings = {"smtp": {"enabled": True, "host": "smtp.example.com", "port": 587, "from_email": "sales@brightpath.example",
                         "from_name": "Priya Raman"}}
    assert T.deliver(settings, "a@acme.example", "Ánanya Iyer", "Hello", "Body") == "smtp"
    first = captured[-1]
    assert first["Message-ID"].endswith("@brightpath.example>") and first["In-Reply-To"] is None
    T.deliver(settings, "a@acme.example", "Ánanya Iyer", "Re: Hello", "Again", references=[first["Message-ID"]])
    follow = captured[-1]
    assert follow["In-Reply-To"] == first["Message-ID"] and first["Message-ID"] in follow["References"]
    assert "Ánanya" in str(follow["To"])  # non-ASCII names survive


def test_follow_up_references_earlier_emails_in_order(client, auth):
    from datetime import datetime, timedelta, timezone
    from app.db import SessionLocal
    from app.models import Agent, OutboxMessage
    from app.runtime.executor import thread_references
    org_id = client.get("/api/auth/me", headers=auth).json()["org"]["id"]
    with SessionLocal() as db:
        agent = db.scalars(select(Agent).where(Agent.org_id == org_id).order_by(Agent.created_at)).first()
        t0 = datetime.now(timezone.utc) - timedelta(days=8)
        for i in (1, 2):
            db.add(OutboxMessage(org_id=org_id, agent_id=agent.id, execution_id="run_thread", idempotency_key=f"thread:{i}",
                                 to="thread@acme.example", subject="Hi", body="x", touch=i,
                                 message_id=f"<t{i}@brightpath.example>", sent_at=t0 + timedelta(days=4 * i)))
        db.commit()
        assert thread_references(db, agent.id, "thread@acme.example") == ["<t1@brightpath.example>", "<t2@brightpath.example>"]


def test_sandbox_mode_never_reads_the_mailbox(client, auth, mailbox):
    from app.runtime import inbox
    client.patch("/api/settings", headers=auth, json={"smtp": {
        "enabled": False, "host": "smtp.example.com", "port": 587, "username": MAILBOX, "password": "••••••••",
        "from_email": MAILBOX, "from_name": "Naveen", "read_replies": True}})
    assert client.post("/api/mail/sync", headers=auth).status_code == 409
    inbox.sync_all()  # the scheduled check skips it too
    assert mailbox.logins == []
