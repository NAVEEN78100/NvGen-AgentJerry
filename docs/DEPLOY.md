# Deploying NvGen-AgentJerry

## On a laptop (demo)
```powershell
.\run.bat            # Windows
./run.sh             # macOS / Linux
```
Open http://localhost:8000. Data lives in `backend/data` (SQLite). Nothing else to install.

## On a server with PostgreSQL
1. Create a PostgreSQL 14+ database. Free options: Neon, Supabase, or the `postgres:16` Docker image.
2. Set these environment variables (never commit them):

| Variable | Value |
|---|---|
| `AGENTJERRY_ENV` | `production` (refuses to start with unsafe defaults) |
| `AGENTJERRY_DATABASE_URL` | the database URL; `postgres://…` and `postgresql://…` both work |
| `AGENTJERRY_JWT_SECRET` | 32+ random characters |
| `AGENTJERRY_SECRET_KEY` | 32+ random characters (encrypts stored passwords). **Back it up**: without it, saved mail passwords must be re-entered |
| `AGENTJERRY_SEED` | `0`, so the first visit shows **Create your workspace** |
| `AGENTJERRY_PUBLIC_URL` | the address people open, e.g. `https://agentjerry.example.com` (used in emailed links) |
| `AGENTJERRY_CORS_ORIGINS` | only if the UI is served from another address |

Generate a secret: `python -c "import secrets; print(secrets.token_urlsafe(48))"`

3. Start: `cd backend && uvicorn app.main:app --host 0.0.0.0 --port 8000`.
   On start the server runs `alembic upgrade head`, so the schema is always current.
4. Serve it over HTTPS (any reverse proxy or the host's built-in TLS). Sign-in cookies are `Secure` in production.

### Schema changes
Every model change ships with a migration:
```bash
cd backend
alembic revision --autogenerate -m "add X"   # review the generated file in migrations/versions
alembic upgrade head                          # apply
alembic downgrade -1                          # undo the last one if needed
```
`tests/test_migrations.py` fails if a model changes without a migration. CI runs the whole test suite on SQLite **and** PostgreSQL 16, plus `upgrade → downgrade → upgrade`.

## Backups
- **Nightly at 2 AM** (server time zone, `AGENTJERRY_TZ`): one zip with the database and the uploads folder, in `backend/data/backups` (`AGENTJERRY_BACKUP_DIR`). The newest 14 are kept (`AGENTJERRY_BACKUP_KEEP`). Turn off with `AGENTJERRY_BACKUPS=0`.
- **On demand:** Settings → Backups → *Back up now*, or `python -m app.backup create`.
- PostgreSQL backups use `pg_dump` (custom format). Install the PostgreSQL client tools on the server, or point `AGENTJERRY_PG_DUMP` / `AGENTJERRY_PG_RESTORE` at them.
- Copy the backup folder off the server (object storage, another disk). A backup on the same disk doesn't survive a lost disk.

### Restore drill (do it once before going live)
1. Stop the server.
2. `cd backend && python -m app.backup list` → pick a file.
3. `python -m app.backup restore data/backups/agentjerry-YYYYMMDD-HHMMSS.zip`
4. Start the server; sign in and check agents, runs and data files are there.

This exact drill (back up → delete agents and uploads → restore → everything back) runs as an automated test on SQLite, and was run against PostgreSQL 16 with `pg_dump`/`pg_restore`.

## Rolling back a release
1. Stop the server and take a backup (`python -m app.backup create`).
2. If the new release added migrations: `alembic downgrade <previous revision>` (see `alembic history`).
3. Deploy the previous version and start it. If anything looks wrong, restore the backup from step 1.
