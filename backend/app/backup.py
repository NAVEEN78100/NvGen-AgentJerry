"""Backups and restore.

A backup is one zip: the database (a consistent SQLite copy taken while the app
runs, or a PostgreSQL `pg_dump` custom-format dump) plus the uploads folder
(spreadsheets and documents). The newest AGENTJERRY_BACKUP_KEEP (14) are kept.
A nightly job runs at 2 AM; admins can also back up from Settings.

Restore (server stopped):
    python -m app.backup list
    python -m app.backup restore data/backups/agentjerry-20261026-020000.zip
"""
from __future__ import annotations

import logging
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from . import config

log = logging.getLogger("agentjerry.backup")

BACKUP_DIR = Path(os.getenv("AGENTJERRY_BACKUP_DIR", config.DATA_DIR / "backups"))
KEEP = int(os.getenv("AGENTJERRY_BACKUP_KEEP", "14"))


class BackupError(RuntimeError):
    pass


def _is_sqlite() -> bool:
    return config.DATABASE_URL.startswith("sqlite")


def _sqlite_path() -> Path:
    return Path(config.DATABASE_URL.split("sqlite:///", 1)[1])


def _pg_url() -> str:
    """libpq URL (pg_dump doesn't understand SQLAlchemy's +driver suffix)."""
    return "postgresql://" + config.DATABASE_URL.split("://", 1)[1]


def _pg_tool(name: str) -> str:
    found = os.getenv(f"AGENTJERRY_{name.upper()}") or shutil.which(name)
    if not found:
        raise BackupError(f"{name} isn't installed on this server. Install the PostgreSQL client tools, "
                          f"or set AGENTJERRY_{name.upper()} to its path.")
    return found


def create(dest_dir: Path | None = None, keep: int | None = None) -> Path:
    """Write a new backup zip and prune old ones. Returns its path."""
    dest = Path(dest_dir or BACKUP_DIR)
    dest.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    out, n = dest / f"agentjerry-{stamp}.zip", 1
    while out.exists():  # two backups in the same second never overwrite each other
        n += 1
        out = dest / f"agentjerry-{stamp}-{n}.zip"
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        if _is_sqlite():
            db_file = tmp / "database.sqlite"
            src = sqlite3.connect(_sqlite_path())
            dst = sqlite3.connect(db_file)
            with dst:
                src.backup(dst)  # consistent even while the app is writing
            src.close()
            dst.close()
        else:
            db_file = tmp / "database.pgdump"
            r = subprocess.run([_pg_tool("pg_dump"), "--format=custom", "--no-owner", "--file", str(db_file), _pg_url()],
                               capture_output=True, text=True, timeout=1800)
            if r.returncode != 0:
                raise BackupError(f"pg_dump failed: {r.stderr.strip()[:300]}")
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(db_file, db_file.name)
            if config.UPLOAD_DIR.exists():
                for f in config.UPLOAD_DIR.rglob("*"):
                    if f.is_file():
                        z.write(f, Path("uploads") / f.relative_to(config.UPLOAD_DIR))
            z.writestr("BACKUP.txt", f"NvGen-AgentJerry backup\ncreated {stamp} UTC\ndatabase: "
                                     f"{'sqlite' if _is_sqlite() else 'postgresql'}\n")
    prune(dest, keep if keep is not None else KEEP)
    log.info("backup written: %s", out.name)
    return out


def prune(dest: Path, keep: int) -> list[Path]:
    old = sorted(dest.glob("agentjerry-*.zip"))[:-keep] if keep > 0 else []
    for p in old:
        p.unlink(missing_ok=True)
    return old


def list_backups(dest_dir: Path | None = None) -> list[dict]:
    dest = Path(dest_dir or BACKUP_DIR)
    return [{"name": p.name, "size": p.stat().st_size,
             "created_at": datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).isoformat()}
            for p in sorted(dest.glob("agentjerry-*.zip"), reverse=True)] if dest.exists() else []


def restore(zip_path: Path) -> None:
    """Replace the current database and uploads with a backup. Stop the server first."""
    zip_path = Path(zip_path)
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(zip_path) as z:
        tmp = Path(tmp)
        z.extractall(tmp)
        if (tmp / "database.sqlite").exists():
            if not _is_sqlite():
                raise BackupError("This backup is from a SQLite server, but this server uses PostgreSQL.")
            target = _sqlite_path()
            for suffix in ("-wal", "-shm"):  # stale write-ahead files would corrupt the restored copy
                Path(str(target) + suffix).unlink(missing_ok=True)
            shutil.copyfile(tmp / "database.sqlite", target)
        elif (tmp / "database.pgdump").exists():
            if _is_sqlite():
                raise BackupError("This backup is from a PostgreSQL server, but this server uses SQLite.")
            r = subprocess.run([_pg_tool("pg_restore"), "--clean", "--if-exists", "--no-owner", "--dbname", _pg_url(),
                                str(tmp / "database.pgdump")], capture_output=True, text=True, timeout=1800)
            if r.returncode != 0:
                raise BackupError(f"pg_restore failed: {r.stderr.strip()[:300]}")
        else:
            raise BackupError("That file isn't a NvGen-AgentJerry backup.")
        if (tmp / "uploads").exists():
            shutil.rmtree(config.UPLOAD_DIR, ignore_errors=True)
            shutil.copytree(tmp / "uploads", config.UPLOAD_DIR)
        else:
            config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


def nightly() -> None:
    """Scheduler job; never raises."""
    try:
        create()
    except Exception as exc:
        log.error("nightly backup failed: %s", exc)


if __name__ == "__main__":  # pragma: no cover - command line
    cmd = sys.argv[1] if len(sys.argv) > 1 else "help"
    if cmd == "create":
        print(create())
    elif cmd == "list":
        for b in list_backups():
            print(f"{b['name']}  {b['size'] // 1024} KB  {b['created_at']}")
    elif cmd == "restore" and len(sys.argv) > 2:
        restore(Path(sys.argv[2]))
        print("Restored. Start the server again.")
    else:
        print(__doc__)
