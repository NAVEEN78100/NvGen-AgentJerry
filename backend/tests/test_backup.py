"""Backups: the restore drill (back up, lose data, restore, everything is back),
pruning to the newest N, and the admin endpoints."""
import json
import os
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent

DRILL = r"""
import json
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from app import backup, config
from app.main import app
from app.db import SessionLocal, engine
from app.models import Agent, DataFile
out = {}
with TestClient(app):  # seeds the demo workspace
    with SessionLocal() as db:
        out["agents_before"] = db.scalar(select(func.count()).select_from(Agent))
        out["files_before"] = sorted(p.name for p in config.UPLOAD_DIR.iterdir())
    z = backup.create()
    # disaster: data deleted and uploads lost
    with engine.begin() as c:
        c.execute(text("DELETE FROM execution_logs")); c.execute(text("DELETE FROM approval_items"))
        c.execute(text("DELETE FROM approvals")); c.execute(text("DELETE FROM executions"))
        c.execute(text("DELETE FROM workflows")); c.execute(text("DELETE FROM agents"))
    for p in config.UPLOAD_DIR.iterdir():
        p.unlink()
    with SessionLocal() as db:
        out["agents_lost"] = db.scalar(select(func.count()).select_from(Agent))
engine.dispose()  # as when the server is stopped for a restore
backup.restore(z)
with SessionLocal() as db:
    out["agents_after"] = db.scalar(select(func.count()).select_from(Agent))
    out["files_after"] = sorted(p.name for p in config.UPLOAD_DIR.iterdir())
    f = db.scalars(select(DataFile)).first()
    from app.tools.spreadsheet import read_table
    out["sheet_rows"] = len(read_table(f.path, f.kind)[1])
for _ in range(3):
    backup.create(keep=2)
out["kept"] = len(backup.list_backups())
print("RESULT" + json.dumps(out))
"""


def test_restore_drill_brings_everything_back(tmp_path):
    env = {**os.environ, "AGENTJERRY_DATA_DIR": str(tmp_path), "AGENTJERRY_SCHEDULER": "0", "AGENTJERRY_SEED": "1",
           "AGENTJERRY_SYNC_EXECUTION": "1", "AGENTJERRY_STEP_PACING_MS": "0",
           "AGENTJERRY_DATABASE_URL": os.getenv("AGENTJERRY_DRILL_DATABASE_URL", f"sqlite:///{tmp_path / 'aj.db'}")}
    p = subprocess.run([sys.executable, "-c", DRILL], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=300)
    line = next((ln for ln in p.stdout.splitlines() if ln.startswith("RESULT")), None)
    assert line, p.stderr[-3000:]
    out = json.loads(line[len("RESULT"):])
    assert out["agents_before"] >= 1 and out["agents_lost"] == 0
    assert out["agents_after"] == out["agents_before"]
    assert out["files_after"] == out["files_before"] and out["sheet_rows"] > 0
    assert out["kept"] == 2


def test_admin_backup_endpoints(client, auth):
    import shutil
    import pytest
    from app import config
    if not config.DATABASE_URL.startswith("sqlite") and not (os.getenv("AGENTJERRY_PG_DUMP") or shutil.which("pg_dump")):
        r = client.post("/api/admin/backups", headers=auth)
        assert r.status_code == 502 and "pg_dump" in r.json()["detail"]  # says exactly what's missing
        pytest.skip("pg_dump isn't installed here; the restore drill covers PostgreSQL where it is")
    r = client.post("/api/admin/backups", headers=auth)
    assert r.status_code == 200, r.text
    assert r.json()["backups"][0]["name"].startswith("agentjerry-") and r.json()["keep"] == 14
    arun = client.post("/api/auth/login", json={"email": "arun@brightpath.example", "password": "demo1234"}).json()["token"]
    assert client.post("/api/admin/backups", headers={"Authorization": f"Bearer {arun}"}).status_code == 403
