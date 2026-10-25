"""Demo workspace upkeep. Named to run last: the reset test rebuilds the workspace."""
from sqlalchemy import select


def test_legacy_demo_admin_is_renamed(client):
    from app.db import SessionLocal
    from app.models import User
    from app.seed import DEMO_EMAIL, LEGACY_DEMO_EMAIL, rename_legacy_demo_admin
    from app.models import AuditEvent, Suppression
    with SessionLocal() as db:  # simulate a database created before the rename, with history
        u = db.scalars(select(User).where(User.email == DEMO_EMAIL)).one()
        u.email, u.name = LEGACY_DEMO_EMAIL, "Priya Raman"
        db.add(AuditEvent(org_id=u.org_id, actor="Priya Raman", action="auth.login", entity_type="user",
                          entity_id=u.id, detail="Signed in", meta={}))
        db.scalars(select(Suppression)).first().created_by = "Priya Raman"
        db.commit()
    rename_legacy_demo_admin()
    with SessionLocal() as db:
        u = db.scalars(select(User).where(User.email == DEMO_EMAIL)).one()
        assert u.name == "Naveen"
        assert not db.scalars(select(AuditEvent).where(AuditEvent.actor == "Priya Raman")).first()
        assert not db.scalars(select(Suppression).where(Suppression.created_by == "Priya Raman")).first()
    r = client.post("/api/auth/login", json={"email": DEMO_EMAIL, "password": "demo1234"})
    assert r.status_code == 200 and r.json()["user"]["name"] == "Naveen"


def test_reset_keeps_saved_email_settings(client, auth):
    from app.secret_box import PREFIX
    client.patch("/api/settings", headers=auth, json={"smtp": {
        "enabled": False, "host": "smtp.gmail.com", "port": 587, "username": "demo.sender@gmail.example",
        "password": "kept-across-reset", "from_email": "demo.sender@gmail.example", "from_name": "Naveen"}})
    assert client.post("/api/demo/reset", headers=auth).status_code == 200
    tok = client.post("/api/auth/login", json={"email": "naveen@brightpath.example", "password": "demo1234"}).json()["token"]
    smtp = client.get("/api/settings", headers={"Authorization": f"Bearer {tok}"}).json()["smtp"]
    assert smtp["username"] == "demo.sender@gmail.example" and smtp["password"] == "••••••••"
    from app.db import SessionLocal
    from app.models import Organization
    with SessionLocal() as db:
        assert db.scalars(select(Organization)).one().settings["smtp"]["password"].startswith(PREFIX)
