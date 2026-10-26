"""Alembic migrations: up/down round trip, models and migrations agree, and an
older database (made before migrations existed) is adopted without data loss.
Each case runs in a fresh process with its own empty database."""
import json
import os
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent

ROUND_TRIP = r"""
import json
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect
from app import models
from app.db import Base, alembic_config, engine
cfg = alembic_config()
out = {}
command.upgrade(cfg, "head")
out["tables_after_up"] = sorted(t for t in inspect(engine).get_table_names() if t != "alembic_version")
with engine.connect() as conn:
    out["drift"] = [str(d)[:120] for d in compare_metadata(MigrationContext.configure(conn), Base.metadata)]
command.downgrade(cfg, "base")
out["tables_after_down"] = sorted(t for t in inspect(engine).get_table_names() if t != "alembic_version")
command.upgrade(cfg, "head")
out["tables_after_up_again"] = len([t for t in inspect(engine).get_table_names() if t != "alembic_version"])
out["model_tables"] = sorted(Base.metadata.tables)
print("RESULT" + json.dumps(out))
"""

ADOPT = r"""
import json
from sqlalchemy import inspect, text
from app import models
from app.db import Base, engine, init_schema
# an older database: tables made directly, some data, no migration history
Base.metadata.create_all(engine)
with engine.begin() as c:
    c.execute(text("INSERT INTO organizations (id, name, plan, settings, created_at) VALUES ('org_old', 'Old Co', 'team', '{}', CURRENT_TIMESTAMP)"))
out = {"mode": init_schema()}
with engine.connect() as c:
    out["version"] = c.execute(text("SELECT version_num FROM alembic_version")).scalar()
    out["kept"] = c.execute(text("SELECT name FROM organizations WHERE id='org_old'")).scalar()
print("RESULT" + json.dumps(out))
"""


def _run(script: str, tmp_path: Path, **env) -> dict:
    e = {**os.environ, "AGENTJERRY_DATA_DIR": str(tmp_path), "AGENTJERRY_SCHEDULER": "0", "AGENTJERRY_SEED": "0",
         "AGENTJERRY_DATABASE_URL": f"sqlite:///{tmp_path / 'm.db'}", **env}
    p = subprocess.run([sys.executable, "-c", script], cwd=BACKEND, env=e, capture_output=True, text=True, timeout=180)
    line = next((ln for ln in p.stdout.splitlines() if ln.startswith("RESULT")), None)
    assert line, p.stderr[-3000:]
    return json.loads(line[len("RESULT"):])


def test_migrations_round_trip_and_match_the_models(tmp_path):
    out = _run(ROUND_TRIP, tmp_path)
    assert out["tables_after_up"] == out["model_tables"]
    assert out["drift"] == [], "models changed without a migration: run `alembic revision --autogenerate`"
    assert out["tables_after_down"] == []
    assert out["tables_after_up_again"] == len(out["model_tables"])


def test_older_database_is_adopted_and_keeps_its_data(tmp_path):
    from alembic.script import ScriptDirectory
    from app.db import alembic_config
    head = ScriptDirectory.from_config(alembic_config()).get_current_head()
    out = _run(ADOPT, tmp_path, AGENTJERRY_MIGRATIONS="alembic")
    assert out == {"mode": "adopted", "version": head, "kept": "Old Co"}


def test_postgres_urls_from_hosts_use_the_bundled_driver(tmp_path):
    script = "from app import config; print('RESULT' + __import__('json').dumps(config.DATABASE_URL))"
    url = _run(script, tmp_path, AGENTJERRY_DATABASE_URL="postgres://u:p@db.example:5432/aj")
    assert url == "postgresql+psycopg://u:p@db.example:5432/aj"
