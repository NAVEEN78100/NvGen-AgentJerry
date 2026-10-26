from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import config
from .api.routes import router
from .api.team import router as team_router
from .api.insights import router as insights_router
from .api.accounts import router as accounts_router
from .api.sessions import router as sessions_router
from .db import Base, engine
from .runtime import scheduler
from .plans import LimitReached
from .security import rate_limited

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    problems = config.production_problems()
    if problems:
        raise RuntimeError("AgentJerry won't start in production until these are fixed:\n- " + "\n- ".join(problems))
    from .db import init_schema
    from .secret_box import encrypt_stored_secrets
    logging.getLogger("agentjerry").info("database schema: %s", init_schema())
    encrypt_stored_secrets()
    from .runtime import housekeeping
    housekeeping.run()
    from .runtime.executor import recover_interrupted
    recover_interrupted()
    if config.SEED_DEMO:
        from .seed import seed
        seed()
    if config.SCHEDULER_ENABLED:
        scheduler.start()
    yield
    scheduler.shutdown()


app = FastAPI(title="AgentJerry API", version="1.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS,
                   allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
       "font-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; "
       "frame-ancestors 'none'")
_API_DOCS = ("/docs", "/redoc", "/openapi.json")  # FastAPI's docs pages load their own CDN assets
_WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


@app.middleware("http")
async def security_middleware(request: Request, call_next):
    if request.method in _WRITE_METHODS and request.url.path.startswith("/api/"):
        ip = request.client.host if request.client else "unknown"
        if rate_limited(f"write:{ip}", config.RATE_LIMIT_PER_MIN):
            return JSONResponse(status_code=429, content={"detail": "Too many requests. Wait a minute and try again."})
    response = await call_next(request)
    h = response.headers
    h.setdefault("X-Content-Type-Options", "nosniff")
    h.setdefault("X-Frame-Options", "DENY")
    h.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    if not request.url.path.startswith(_API_DOCS):
        h.setdefault("Content-Security-Policy", CSP)
    if config.IS_PRODUCTION:
        h.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return response
app.include_router(router)
app.include_router(team_router)
app.include_router(insights_router)
app.include_router(accounts_router)
app.include_router(sessions_router)


@app.get("/api/health")
def health():
    from .engine import llm
    return {"ok": True, "engine": llm.status()}


@app.exception_handler(LimitReached)
async def plan_limit(request: Request, exc: LimitReached):
    return JSONResponse(status_code=402, content={"detail": str(exc), "plan_limit": True})


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):  # pragma: no cover
    logging.getLogger("agentjerry").exception("unhandled error")
    return JSONResponse(status_code=500, content={"detail": "Something went wrong on the server. Try again."})


# Serve the built frontend (single-page app) when present
if config.STATIC_DIR.exists():
    app.mount("/assets", StaticFiles(directory=config.STATIC_DIR / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        candidate = config.STATIC_DIR / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(config.STATIC_DIR / "index.html")
