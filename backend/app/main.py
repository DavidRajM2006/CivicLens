import logging
import threading
import time
import uuid
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api import admin, auth, operations, reports
from app.api.deps import Db
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.matching.embeddings import get_provider, similarities

configure_logging(get_settings().log_level)
log = logging.getLogger("civiclens.http")


def _warm_matching() -> None:
    """Load the text-similarity library or model up front; a cold load can take many seconds."""
    try:
        similarities(get_provider(), "warm up", ["warm up"])
        log.info("matching ready", extra={"fields": {"provider": get_provider().name}})
    except Exception:
        log.exception("matching provider failed to load; reports are still accepted without suggestions")


@asynccontextmanager
async def lifespan(_: FastAPI):
    threading.Thread(target=_warm_matching, daemon=True).start()
    yield


app = FastAPI(
    lifespan=lifespan,
    title="CivicLens API", version="0.1.0",
    docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json",
    description="Civic complaint intelligence. **Not an official complaint channel**: nothing submitted "
                "here is sent to a municipality. Sign in through `POST /api/auth/login`; the session "
                "is an httpOnly cookie.")


@app.middleware("http")
async def guard_and_log(request: Request, call_next):
    request_id, started = uuid.uuid4().hex[:12], time.perf_counter()
    origin = request.headers.get("origin")
    if (request.method not in ("GET", "HEAD", "OPTIONS") and origin
            and origin not in get_settings().origins
            and urlsplit(origin).netloc != request.headers.get("host")):
        # The session is a cookie, so refuse state changes started by other websites.
        response = JSONResponse({"detail": "Cross-site request refused"}, status_code=403)
    else:
        try:
            response = await call_next(request)
        except Exception:
            log.exception("unhandled error", extra={"fields": {"request_id": request_id}})
            response = JSONResponse({"detail": "Something went wrong. Please try again",
                                     "request_id": request_id}, status_code=500)
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    log.info("request", extra={"fields": {
        "request_id": request_id, "method": request.method, "path": request.url.path,
        "status": response.status_code, "ms": round((time.perf_counter() - started) * 1000, 1)}})
    return response


for module in (auth, reports, operations, admin):
    app.include_router(module.router, prefix="/api")


@app.get("/api/health", tags=["health"])
def health(db: Db):
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        raise HTTPException(503, "Database unavailable") from exc
    return {"status": "ok"}
