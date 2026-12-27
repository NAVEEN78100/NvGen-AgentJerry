"""Security hardening: tenant isolation over every route, sign-in lockout,
password rules, encrypted secrets, upload checks, formula injection, headers,
and refusing to start in production with unsafe settings."""
import io
import re

import pytest
from sqlalchemy import select


def _second_org_token(client):
    from app.db import SessionLocal
    from app.models import Organization, User
    from app.security import hash_password
    with SessionLocal() as db:
        if not db.scalars(select(User).where(User.email == "eve@othercorp.example")).first():
            org = Organization(name="Other Corp", settings={})
            db.add(org)
            db.flush()
            db.add(User(org_id=org.id, name="Eve Other", email="eve@othercorp.example", role="admin",
                        password_hash=hash_password("other-corp-pass-42")))
            db.commit()
    r = client.post("/api/auth/login", json={"email": "eve@othercorp.example", "password": "other-corp-pass-42"})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _first_org_ids(client, auth):
    """One real id per path parameter, all owned by Naveen's workspace."""
    from app.db import SessionLocal
    from app import models as M
    org_id = client.get("/api/auth/me", headers=auth).json()["org"]["id"]
    ids = {}
    with SessionLocal() as db:
        def first(model, **extra):
            q = select(model)
            if hasattr(model, "org_id"):
                q = q.where(model.org_id == org_id)
            for k, v in extra.items():
                q = q.where(getattr(model, k) == v)
            return db.scalars(q).first()
        agent = first(M.Agent)
        ids["agent_id"] = agent.id
        run = db.scalars(select(M.Execution).where(M.Execution.agent_id == agent.id)).first() \
            or db.scalars(select(M.Execution).join(M.Agent, M.Agent.id == M.Execution.agent_id)
                          .where(M.Agent.org_id == org_id)).first()
        ids["run_id"] = run.id
        ids["approval_id"] = first(M.Approval).id
        ids["file_id"] = first(M.DataFile).id
        ids["kid"] = first(M.KnowledgeSource).id
        ids["member_id"] = first(M.User).id
        for name, model in (("msg_id", M.OutboxMessage), ("rid", M.Reply), ("sid", M.Suppression)):
            row = first(model)
            ids[name] = str(row.id) if row else "missing"
        mem = db.scalars(select(M.MemoryEntry).join(M.Agent, M.Agent.id == M.MemoryEntry.agent_id)
                         .where(M.Agent.org_id == org_id)).first()
        ids["entry_id"] = str(mem.id) if mem else "0"
        ses = db.scalars(select(M.AuthSession).where(M.AuthSession.org_id == org_id)).first()
        ids["session_id"] = ses.id  # a real signed-in device of Naveen's
        ids["index"] = "0"  # which result table of a run
        ids["token"] = "guessed-not-issued-token"  # invite/reset links: a guess must be refused
    return ids


# Bodies that pass validation, so the request reaches the ownership check.
BODIES = {
    ("POST", "/api/studio/{agent_id}/answer"): {"answers": {}},
    ("POST", "/api/studio/{agent_id}/refine"): {"text": "make it formal"},
    ("POST", "/api/agents/{agent_id}/recommend"): {"prompt": "sales leads"},
    ("PUT", "/api/agents/{agent_id}/search-prompt"): {"prompt": "sales leads"},
    ("PATCH", "/api/agents/{agent_id}"): {"name": "Stolen"},
    ("POST", "/api/agents/{agent_id}/runs"): {"mode": "test"},
    ("POST", "/api/approvals/{approval_id}/decide"): {"decisions": []},
    ("POST", "/api/outbox/{msg_id}/reply"): {"body": "hello"},
    ("POST", "/api/replies/{rid}/respond"): {"subject": "Re: hello", "body": "hello"},
    ("POST", "/api/replies/{rid}/status"): {"status": "done"},
    ("PATCH", "/api/team/{member_id}"): {"role": "member"},
    ("POST", "/api/auth/invite/{token}"): {"name": "Eve Other", "password": "lantern-river-77"},
    ("POST", "/api/auth/reset/{token}"): {"password": "lantern-river-77"},
}
PUBLIC = {"/api/samples/{name}"}  # shared demo files, not workspace data


def test_cross_org_access_is_refused_on_every_route(client, auth):
    from app.main import app
    other = _second_org_token(client)
    ids = _first_org_ids(client, auth)
    checked = []
    for path, ops in app.openapi()["paths"].items():
        if not path.startswith("/api/") or "{" not in path or path in PUBLIC:
            continue
        params = re.findall(r"{(\w+)}", path)
        url = path.format(**{p: ids[p] for p in params})
        for method in sorted(m.upper() for m in ops):
            kwargs = {}
            if path.endswith("/replace"):
                kwargs["files"] = {"file": ("x.csv", io.BytesIO(b"Name,Email\nA,a@b.example\n"), "text/csv")}
            elif method in ("POST", "PATCH", "PUT"):
                kwargs["json"] = BODIES.get((method, path), {})
            r = client.request(method, url, headers=other, **kwargs)
            assert r.status_code in (403, 404), f"{method} {path} as another org -> {r.status_code}: {r.text[:200]}"
            checked.append(f"{method} {path}")
    assert len(checked) >= 30, checked
    # and Naveen's data is still intact
    assert client.get(f"/api/agents/{ids['agent_id']}", headers=auth).status_code == 200


def test_lists_never_show_another_orgs_data(client, auth):
    other = _second_org_token(client)
    for path in ("/api/agents", "/api/runs", "/api/approvals", "/api/files", "/api/knowledge", "/api/outbox",
                 "/api/suppressions"):
        body = client.get(path, headers=other).json()
        items = body.get("items", body) if isinstance(body, dict) else body
        assert items == [] or items == {}, f"{path} leaked {str(items)[:200]}"
    activity = client.get("/api/activity", headers=other).json()
    assert activity and {e["actor"] for e in activity} == {"Eve Other"}  # only her own sign-ins
    team = client.get("/api/team", headers=other).json()
    members = team.get("members", team) if isinstance(team, dict) else team
    assert [m["email"] for m in members] == ["eve@othercorp.example"]


def test_login_lockout_after_five_failures(client):
    from app import security
    email = "lockout-test@brightpath.example"
    try:
        for _ in range(5):
            assert client.post("/api/auth/login", json={"email": email, "password": "wrong"}).status_code == 401
        r = client.post("/api/auth/login", json={"email": email, "password": "wrong"})
        assert r.status_code == 429 and "Try again in" in r.json()["detail"]
    finally:
        security._hits.clear()


def test_password_rules(client):
    from app.security import password_problem
    assert password_problem("short") == "Use at least 10 characters."
    assert "too common" in password_problem("password123")
    assert "too common" in password_problem("aaaaaaaaaaaa")
    assert password_problem("priyasharma", "priyasharma@brightpath.example")
    assert password_problem("blue-kettle-rain-42") is None
    r = client.post("/api/auth/login", json={"email": "arun@brightpath.example", "password": "demo1234"})
    arun = {"Authorization": f"Bearer {r.json()['token']}"}
    r = client.post("/api/auth/password", headers=arun, json={"current": "demo1234", "new": "1234567890"})
    assert r.status_code == 422 and "too common" in r.json()["detail"]


def test_smtp_password_is_encrypted_and_never_returned(client, auth):
    from app.db import SessionLocal
    from app.models import Organization
    from app.secret_box import PREFIX, decrypt
    r = client.patch("/api/settings", headers=auth, json={"smtp": {
        "enabled": False, "host": "smtp.example.com", "port": 587, "username": "u", "password": "s3cret-app-pass",
        "from_email": "sales@brightpath.example", "from_name": "Naveen"}})
    assert r.status_code == 200
    assert "s3cret-app-pass" not in r.text
    org_id = client.get("/api/auth/me", headers=auth).json()["org"]["id"]
    with SessionLocal() as db:
        stored = db.get(Organization, org_id).settings["smtp"]["password"]
    assert stored.startswith(PREFIX) and "s3cret" not in stored
    assert decrypt(stored) == "s3cret-app-pass"
    # saving again with the mask keeps the same password, still encrypted once
    client.patch("/api/settings", headers=auth, json={"smtp": {
        "enabled": False, "host": "smtp.example.com", "port": 587, "username": "u", "password": "••••••••",
        "from_email": "sales@brightpath.example", "from_name": "Naveen"}})
    with SessionLocal() as db:
        assert decrypt(db.get(Organization, org_id).settings["smtp"]["password"]) == "s3cret-app-pass"
    # test email refuses while SMTP is off
    assert client.post("/api/settings/test-email", headers=auth).status_code == 409


def test_legacy_plaintext_secret_is_encrypted_on_start(client, auth):
    from app.db import SessionLocal
    from app.models import Organization
    from app.secret_box import PREFIX, decrypt, encrypt_stored_secrets
    org_id = client.get("/api/auth/me", headers=auth).json()["org"]["id"]
    with SessionLocal() as db:
        org = db.get(Organization, org_id)
        org.settings = {**org.settings, "smtp": {**org.settings.get("smtp", {}), "password": "old-plain"}}
        db.commit()
    assert encrypt_stored_secrets() >= 1
    with SessionLocal() as db:
        stored = db.get(Organization, org_id).settings["smtp"]["password"]
    assert stored.startswith(PREFIX) and decrypt(stored) == "old-plain"


def test_upload_checks(client, auth):
    fake_xlsx = ("leads.xlsx", io.BytesIO(b"Name,Email\nA,a@b.example\n"), "application/octet-stream")
    r = client.post("/api/files", headers=auth, files={"file": fake_xlsx})
    assert r.status_code == 415 and "real .xlsx" in r.json()["detail"]
    fake_pdf = ("brief.pdf", io.BytesIO(b"not a pdf at all"), "application/pdf")
    assert client.post("/api/knowledge", headers=auth, files={"file": fake_pdf}).status_code == 415
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("xl/vbaProject.bin", b"macro")
    r = client.post("/api/files", headers=auth, files={"file": ("macro.xlsx", io.BytesIO(buf.getvalue()), "application/octet-stream")})
    assert r.status_code == 415 and "macros" in r.json()["detail"]
    wide = ",".join(f"c{i}" for i in range(201)) + "\n" + ",".join("x" for _ in range(201)) + "\n"
    r = client.post("/api/files", headers=auth, files={"file": ("wide.csv", io.BytesIO(wide.encode()), "text/csv")})
    assert r.status_code == 422 and "201 columns" in r.json()["detail"]


def test_formula_injection_is_neutralised_on_write():
    from app.runtime.files import safe_cell
    assert safe_cell("=HYPERLINK(\"http://evil\")") == "'=HYPERLINK(\"http://evil\")"
    assert safe_cell("+cmd|' /C calc'!A0") == "'+cmd|' /C calc'!A0"
    assert safe_cell("@SUM(A1)") == "'@SUM(A1)"
    assert safe_cell("-5") == "-5" and safe_cell("-2.5") == "-2.5"
    assert safe_cell("Contacted") == "Contacted" and safe_cell(42) == 42


def test_security_headers(client):
    r = client.get("/api/health")
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "DENY"
    assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]


def test_write_rate_limit(client, auth, monkeypatch):
    from app import config, security
    monkeypatch.setattr(config, "RATE_LIMIT_PER_MIN", 3)
    security._hits.clear()
    try:
        codes = [client.post("/api/auth/login", json={"email": "x@y.example", "password": "z"}).status_code for _ in range(4)]
        assert codes[:3] == [401, 401, 401] and codes[3] == 429
    finally:
        security._hits.clear()


@pytest.mark.parametrize("env,jwt,key,seed,ok", [
    ("development", "change-me-in-production-agentjerry", "", True, True),
    ("production", "change-me-in-production-agentjerry", "k" * 40, False, False),
    ("production", "j" * 40, "", False, False),
    ("production", "j" * 40, "k" * 40, True, False),
    ("production", "j" * 40, "k" * 40, False, True),
])
def test_production_refuses_unsafe_settings(env, jwt, key, seed, ok):
    from app.config import production_problems
    assert (production_problems(env, jwt, key, seed) == []) is ok
