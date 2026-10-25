from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import DATABASE_URL

_is_sqlite = DATABASE_URL.startswith("sqlite")
engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False, "timeout": 30} if _is_sqlite else {},
    pool_pre_ping=True,
)

if _is_sqlite:
    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_conn, _):  # pragma: no cover - driver hook
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def migrate() -> None:
    """Create missing tables and add any new nullable/defaulted columns to
    existing tables, so an older database upgrades in place."""
    from sqlalchemy import inspect, text
    Base.metadata.create_all(engine)
    insp = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if not insp.has_table(table.name):
                continue
            have = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in have:
                    continue
                ddl_type = col.type.compile(engine.dialect)
                default = ""
                if col.default is not None and getattr(col.default, "is_scalar", False):
                    v = col.default.arg
                    default = f" DEFAULT {int(v) if isinstance(v, bool) else repr(v) if isinstance(v, str) else v}"
                conn.execute(text(f'ALTER TABLE {table.name} ADD COLUMN {col.name} {ddl_type}{default}'))
        # indexes added after a table was first created
        for table in Base.metadata.sorted_tables:
            for ix in table.indexes:
                ix.create(conn, checkfirst=True)


def alembic_config():
    from pathlib import Path
    from alembic.config import Config
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parent.parent / "migrations"))
    return cfg


def init_schema() -> str:
    """Bring the database to the current schema on start.

    * PostgreSQL (production): `alembic upgrade head` — reversible, reviewed migrations.
    * SQLite (laptop, demo): create missing tables/columns in place, then record the
      migration it now matches, so moving to Alembic later is seamless.
    * A database created before migrations existed is upgraded in place and marked current.
    Set AGENTJERRY_MIGRATIONS=alembic to use Alembic on SQLite too."""
    import os
    from alembic import command
    from sqlalchemy import inspect
    cfg = alembic_config()
    insp = inspect(engine)
    has_tables, has_version = insp.has_table("organizations"), insp.has_table("alembic_version")
    if engine.dialect.name == "sqlite" and os.getenv("AGENTJERRY_MIGRATIONS", "auto") != "alembic":
        migrate()
        command.stamp(cfg, "head")
        return "in-place"
    if has_tables and not has_version:
        migrate()
        command.stamp(cfg, "head")
        return "adopted"
    command.upgrade(cfg, "head")
    return "alembic"
