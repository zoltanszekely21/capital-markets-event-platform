"""
Capital Markets - Surveillance API

Analyst-facing REST API for querying anomalous trades.

  - Backed by Postgres (where alert-dispatcher and/or a sink writer persists)
  - Redis cache for hot per-instrument queries
  - Instrumented with Datadog APM + structured JSON logging
"""

from __future__ import annotations

import json
import logging
import os
import sys
from typing import Any

import asyncpg
import redis.asyncio as redis
from fastapi import FastAPI, HTTPException, Query, status
from fastapi.requests import Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from pythonjsonlogger import jsonlogger

# ---------------------------------------------------------------------------
# Datadog APM
# ---------------------------------------------------------------------------
try:
    import ddtrace
    from ddtrace.contrib.fastapi import TraceMiddleware  # type: ignore[import]

    ddtrace.patch_all(asyncpg=True, redis=True)
    _DD_ENABLED = True
except Exception:
    _DD_ENABLED = False
    TraceMiddleware = None  # type: ignore[assignment,misc]


# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
def _configure_logging() -> logging.Logger:
    handler = logging.StreamHandler(sys.stdout)
    fmt = jsonlogger.JsonFormatter(
        fmt="%(asctime)s %(name)s %(levelname)s %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
        rename_fields={"asctime": "timestamp", "levelname": "level"},
    )
    handler.setFormatter(fmt)
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(os.environ.get("LOG_LEVEL", "INFO").upper())
    return logging.getLogger("surveillance-api")


logger = _configure_logging()

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
ENV: str = os.environ.get("ENV", "dev")
SERVICE_NAME: str = os.environ.get("SERVICE_NAME", "surveillance-api")
PG_DSN: str = os.environ.get(
    "POSTGRES_DSN",
    "postgresql://surveillance:changeme@postgres.capital-markets:5432/surveillance",
)
REDIS_URL: str = os.environ.get("REDIS_URL", "redis://redis.capital-markets:6379/0")
REDIS_TTL_S: int = int(os.environ.get("REDIS_TTL_S", "30"))
PG_POOL_MIN: int = int(os.environ.get("PG_POOL_MIN", "2"))
PG_POOL_MAX: int = int(os.environ.get("PG_POOL_MAX", "10"))


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------
class Anomaly(BaseModel):
    event_id: str
    instrument: str
    venue: str
    side: str
    quantity: float
    price: float
    currency: str
    z_score: float
    detected_at: str


# ---------------------------------------------------------------------------
# Connections
# ---------------------------------------------------------------------------
_pg_pool: asyncpg.Pool | None = None
_redis: redis.Redis | None = None


async def _init_pg() -> asyncpg.Pool:
    pool = await asyncpg.create_pool(
        dsn=PG_DSN, min_size=PG_POOL_MIN, max_size=PG_POOL_MAX, command_timeout=10
    )
    # Best-effort schema init (idempotent). In real prod, migrations would
    # be applied separately (e.g. Alembic) — this keeps the demo self-contained.
    async with pool.acquire() as conn:
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS anomalies (
                event_id     TEXT PRIMARY KEY,
                instrument   TEXT NOT NULL,
                venue        TEXT NOT NULL,
                side         TEXT NOT NULL,
                quantity     DOUBLE PRECISION NOT NULL,
                price        DOUBLE PRECISION NOT NULL,
                currency     TEXT NOT NULL,
                z_score      DOUBLE PRECISION NOT NULL,
                detected_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            CREATE INDEX IF NOT EXISTS idx_anomalies_instrument
                ON anomalies (instrument, detected_at DESC);
            """
        )
    return pool


# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------
app = FastAPI(
    title="Capital Markets - Surveillance API",
    description="Query API for anomalous trades.",
    version="1.0.0",
    docs_url="/docs" if ENV != "prod" else None,
    redoc_url=None,
)

if _DD_ENABLED and TraceMiddleware is not None:
    app.add_middleware(TraceMiddleware, service=SERVICE_NAME)


@app.on_event("startup")
async def _startup() -> None:
    global _pg_pool, _redis
    _pg_pool = await _init_pg()
    _redis = redis.from_url(REDIS_URL, encoding="utf-8", decode_responses=True)
    logger.info("Surveillance API started", extra={"event": "api.start"})


@app.on_event("shutdown")
async def _shutdown_handler() -> None:
    if _pg_pool is not None:
        await _pg_pool.close()
    if _redis is not None:
        await _redis.aclose()


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------
@app.get("/health", tags=["ops"])
async def health() -> dict[str, str]:
    return {"status": "ok", "service": SERVICE_NAME}


@app.get("/ready", tags=["ops"])
async def ready() -> dict[str, str]:
    if _pg_pool is None or _redis is None:
        raise HTTPException(status_code=503, detail="dependencies not ready")
    try:
        async with _pg_pool.acquire() as conn:
            await conn.fetchval("SELECT 1")
        await _redis.ping()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"dependency check failed: {exc}") from exc
    return {"status": "ready", "service": SERVICE_NAME}


# ---------------------------------------------------------------------------
# Query endpoints
# ---------------------------------------------------------------------------
@app.get("/anomalies", response_model=list[Anomaly], tags=["query"])
async def list_anomalies(
    instrument: str | None = Query(None, description="Filter by instrument"),
    limit: int = Query(50, ge=1, le=500),
) -> list[dict[str, Any]]:
    """Return the most recent anomalies, optionally filtered by instrument."""
    if _pg_pool is None:
        raise HTTPException(status_code=503, detail="db not ready")

    cache_key = f"anomalies:{instrument or '*'}:{limit}"
    if _redis is not None:
        cached = await _redis.get(cache_key)
        if cached:
            return json.loads(cached)  # type: ignore[no-any-return]

    if instrument:
        sql = """
            SELECT event_id, instrument, venue, side, quantity, price, currency,
                   z_score, detected_at
              FROM anomalies
             WHERE instrument = $1
             ORDER BY detected_at DESC
             LIMIT $2
        """
        args: tuple[Any, ...] = (instrument, limit)
    else:
        sql = """
            SELECT event_id, instrument, venue, side, quantity, price, currency,
                   z_score, detected_at
              FROM anomalies
             ORDER BY detected_at DESC
             LIMIT $1
        """
        args = (limit,)

    async with _pg_pool.acquire() as conn:
        rows = await conn.fetch(sql, *args)

    result = [
        {
            "event_id": r["event_id"],
            "instrument": r["instrument"],
            "venue": r["venue"],
            "side": r["side"],
            "quantity": r["quantity"],
            "price": r["price"],
            "currency": r["currency"],
            "z_score": r["z_score"],
            "detected_at": r["detected_at"].isoformat(),
        }
        for r in rows
    ]
    if _redis is not None and result:
        await _redis.set(cache_key, json.dumps(result), ex=REDIS_TTL_S)
    return result


@app.get("/anomalies/{event_id}", response_model=Anomaly, tags=["query"])
async def get_anomaly(event_id: str) -> dict[str, Any]:
    if _pg_pool is None:
        raise HTTPException(status_code=503, detail="db not ready")
    async with _pg_pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT event_id, instrument, venue, side, quantity, price, currency,
                   z_score, detected_at
              FROM anomalies WHERE event_id = $1
            """,
            event_id,
        )
    if row is None:
        raise HTTPException(status_code=404, detail="anomaly not found")
    return {
        "event_id": row["event_id"],
        "instrument": row["instrument"],
        "venue": row["venue"],
        "side": row["side"],
        "quantity": row["quantity"],
        "price": row["price"],
        "currency": row["currency"],
        "z_score": row["z_score"],
        "detected_at": row["detected_at"].isoformat(),
    }


# ---------------------------------------------------------------------------
# Global exception handler
# ---------------------------------------------------------------------------
@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled exception", extra={"path": request.url.path})
    return JSONResponse(status_code=500, content={"detail": "An unexpected error occurred."})


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app:app", host="0.0.0.0", port=8080, workers=2, log_config=None, access_log=False)
