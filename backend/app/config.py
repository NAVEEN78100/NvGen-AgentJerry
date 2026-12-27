"""Runtime configuration. Everything is overridable through environment variables
so the same build runs on a laptop demo (SQLite, sandbox email) and in production
(PostgreSQL, SMTP, Claude API)."""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    """Read KEY=VALUE lines from backend/.env (local secrets, never committed).
    Real environment variables win over the file."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


if os.getenv("AGENTJERRY_IGNORE_DOTENV") != "1":
    _load_dotenv(BASE_DIR / ".env")
DATA_DIR = Path(os.getenv("AGENTJERRY_DATA_DIR", BASE_DIR / "data"))
UPLOAD_DIR = DATA_DIR / "uploads"
SAMPLES_DIR = BASE_DIR / "samples"
STATIC_DIR = Path(os.getenv("AGENTJERRY_STATIC_DIR", BASE_DIR / "static"))

DATA_DIR.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

DATABASE_URL = os.getenv("AGENTJERRY_DATABASE_URL", f"sqlite:///{DATA_DIR / 'agentjerry.db'}")
# Hosts (Neon, Render, Heroku) hand out postgres:// URLs; use the bundled psycopg 3 driver for them.
if DATABASE_URL.startswith(("postgres://", "postgresql://")):
    DATABASE_URL = "postgresql+psycopg://" + DATABASE_URL.split("://", 1)[1]

ENV = os.getenv("AGENTJERRY_ENV", "development").strip().lower()
IS_PRODUCTION = ENV == "production"

DEFAULT_JWT_SECRET = "change-me-in-production-agentjerry"
JWT_SECRET = os.getenv("AGENTJERRY_JWT_SECRET", DEFAULT_JWT_SECRET)
# Access tokens are short; the refresh cookie keeps people signed in on a device.
ACCESS_TTL_MINUTES = int(os.getenv("AGENTJERRY_ACCESS_TTL_MINUTES", "15"))
REFRESH_TTL_DAYS = int(os.getenv("AGENTJERRY_REFRESH_TTL_DAYS", "30"))
REFRESH_COOKIE = "aj_refresh"

# Key for encrypting stored secrets (SMTP password, OAuth tokens). Required in
# production; in development it falls back to the JWT secret.
SECRET_KEY = os.getenv("AGENTJERRY_SECRET_KEY", "").strip()

CORS_ORIGINS = [o.strip() for o in os.getenv(
    "AGENTJERRY_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if o.strip()]

# Write requests allowed per minute from one IP address; 0 turns the limit off.
RATE_LIMIT_PER_MIN = int(os.getenv("AGENTJERRY_RATE_LIMIT_PER_MIN", "300"))

MAX_UPLOAD_ROWS = int(os.getenv("AGENTJERRY_MAX_UPLOAD_ROWS", "50000"))
MAX_UPLOAD_COLUMNS = int(os.getenv("AGENTJERRY_MAX_UPLOAD_COLUMNS", "200"))

# LLM — when a key is present the hybrid engine uses Claude for understanding
# and drafting; otherwise the deterministic offline engine is used.
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "").strip()
ANTHROPIC_MODEL = os.getenv("AGENTJERRY_MODEL", "claude-sonnet-5-5")
LLM_TIMEOUT_S = float(os.getenv("AGENTJERRY_LLM_TIMEOUT", "40"))

# Google Gemini (free tier). Used sparingly: only when the offline engine can't
# understand a sentence, with hard caps well under Google's free limits.
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("AGENTJERRY_GEMINI_MODEL", "gemini-3.5-flash-lite")  # cheapest stable model
AI_DAILY_CAP = int(os.getenv("AGENTJERRY_AI_DAILY_CAP", "100"))
AI_MINUTE_CAP = int(os.getenv("AGENTJERRY_AI_MINUTE_CAP", "5"))

# Minimum visible duration of a workflow step (ms). Purely a UX pacing aid so
# people can follow a live run; set to 0 for tests/production.
STEP_PACING_MS = int(os.getenv("AGENTJERRY_STEP_PACING_MS", "550"))

# Estimated manual minutes saved per processed item (used for the dashboard
# "time saved" estimate; shown in the UI as an estimate).
# Address people open invite and reset links at (no trailing slash).
PUBLIC_URL = os.getenv("AGENTJERRY_PUBLIC_URL", "http://localhost:8000").rstrip("/")

MINUTES_SAVED_PER_ITEM = float(os.getenv("AGENTJERRY_MINUTES_PER_ITEM", "6"))

SCHEDULER_ENABLED = os.getenv("AGENTJERRY_SCHEDULER", "1") == "1"
SEED_DEMO = os.getenv("AGENTJERRY_SEED", "1") == "1"


def production_problems(env: str = ENV, jwt_secret: str = JWT_SECRET, secret_key: str = SECRET_KEY,
                        seed_demo: bool = SEED_DEMO) -> list[str]:
    """Settings that make a production start unsafe. The app refuses to start
    in production while any of these remain."""
    if env != "production":
        return []
    problems = []
    if jwt_secret == DEFAULT_JWT_SECRET or len(jwt_secret) < 32:
        problems.append("Set AGENTJERRY_JWT_SECRET to a random value of at least 32 characters.")
    if len(secret_key) < 32:
        problems.append("Set AGENTJERRY_SECRET_KEY to a random value of at least 32 characters.")
    if seed_demo:
        problems.append("Set AGENTJERRY_SEED=0 so the demo workspace and its known passwords aren't created.")
    return problems
