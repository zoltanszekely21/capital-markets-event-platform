"""
Capital Markets - Market Data Ingestor

Accepts trade events over REST (or synthesizes them from a built-in generator)
and publishes validated, schema-conformant records to Kafka topic `trades.raw`.

Instrumented with Datadog APM (ddtrace) and structured JSON logging.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import sys
import uuid
from datetime import datetime, timezone
from typing import Any

from aiokafka import AIOKafkaProducer
from aiokafka.errors import KafkaError
from fastapi import FastAPI, HTTPException, status
from fastapi.requests import Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator
from pythonjsonlogger import jsonlogger

# ---------------------------------------------------------------------------
# Datadog APM
# ---------------------------------------------------------------------------
try:
    import ddtrace
    from ddtrace.contrib.fastapi import TraceMiddleware  # type: ignore[import]

    ddtrace.patch_all(aiokafka=True)
    _DD_ENABLED = True
except Exception:
    _DD_ENABLED = False
    TraceMiddleware = None  # type: ignore[assignment,misc]


# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
def _configure_logging() -> logging.Logger:
    log_level = os.environ.get("LOG_LEVEL", "INFO").upper()
    handler = logging.StreamHandler(sys.stdout)
    formatter = jsonlogger.JsonFormatter(
        fmt="%(asctime)s %(name)s %(levelname)s %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
        rename_fields={"asctime": "timestamp", "levelname": "level"},
    )
    handler.setFormatter(formatter)
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(log_level)
    return logging.getLogger("market-data-ingestor")


logger = _configure_logging()


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
ENV: str = os.environ.get("ENV", "dev")
SERVICE_NAME: str = os.environ.get("SERVICE_NAME", "market-data-ingestor")
KAFKA_BOOTSTRAP: str = os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "kafka-bootstrap.kafka:9092")
KAFKA_TOPIC: str = os.environ.get("KAFKA_TOPIC", "trades.raw")
KAFKA_CLIENT_ID: str = os.environ.get("KAFKA_CLIENT_ID", "market-data-ingestor")
PRODUCER_ACKS: str = os.environ.get("KAFKA_PRODUCER_ACKS", "all")
PRODUCER_LINGER_MS: int = int(os.environ.get("KAFKA_LINGER_MS", "10"))
PRODUCER_COMPRESSION: str = os.environ.get("KAFKA_COMPRESSION", "lz4")

# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

_ALLOWED_SIDES = {"BUY", "SELL"}
_ALLOWED_VENUES = {"XLON", "XETR", "XNYS", "XPAR", "XAMS", "XMIL"}


class TradeEvent(BaseModel):
    """A single trade event from a venue."""

    instrument: str = Field(..., min_length=1, max_length=12, description="Ticker or ISIN")
    venue: str = Field(..., description="MIC code (XLON, XETR, ...)")
    side: str = Field(..., description="BUY or SELL")
    quantity: float = Field(..., gt=0)
    price: float = Field(..., gt=0)
    currency: str = Field(..., min_length=3, max_length=3)
    timestamp: str | None = Field(default=None, description="ISO-8601; server-set if missing")
    trader_id: str | None = Field(default=None, description="Optional trader/desk id")

    @field_validator("side")
    @classmethod
    def _side_upper(cls, v: str) -> str:
        v = v.upper()
        if v not in _ALLOWED_SIDES:
            raise ValueError(f"side must be one of {_ALLOWED_SIDES}")
        return v

    @field_validator("venue")
    @classmethod
    def _venue_upper(cls, v: str) -> str:
        v = v.upper()
        if v not in _ALLOWED_VENUES:
            raise ValueError(f"venue must be one of {_ALLOWED_VENUES}")
        return v


class IngestResponse(BaseModel):
    event_id: str
    topic: str
    partition: int | None = None
    offset: int | None = None


# ---------------------------------------------------------------------------
# Kafka producer lifecycle
# ---------------------------------------------------------------------------
_producer: AIOKafkaProducer | None = None


async def _start_producer() -> AIOKafkaProducer:
    p = AIOKafkaProducer(
        bootstrap_servers=KAFKA_BOOTSTRAP,
        client_id=KAFKA_CLIENT_ID,
        acks=PRODUCER_ACKS,  # type: ignore[arg-type]
        linger_ms=PRODUCER_LINGER_MS,
        compression_type=PRODUCER_COMPRESSION,
        enable_idempotence=True,
        max_in_flight_requests_per_connection=5,
        value_serializer=lambda v: json.dumps(v).encode("utf-8"),
        key_serializer=lambda v: v.encode("utf-8") if isinstance(v, str) else v,
    )
    await p.start()
    logger.info(
        "Kafka producer started",
        extra={"event": "kafka.producer.start", "bootstrap": KAFKA_BOOTSTRAP},
    )
    return p


# ---------------------------------------------------------------------------
# FastAPI app
# ---------------------------------------------------------------------------
app = FastAPI(
    title="Capital Markets - Market Data Ingestor",
    description="Validates and publishes trade events to Kafka.",
    version="1.0.0",
    docs_url="/docs" if ENV != "prod" else None,
    redoc_url=None,
)

if _DD_ENABLED and TraceMiddleware is not None:
    app.add_middleware(TraceMiddleware, service=SERVICE_NAME)


@app.on_event("startup")
async def _on_startup() -> None:
    global _producer
    _producer = await _start_producer()


@app.on_event("shutdown")
async def _on_shutdown() -> None:
    if _producer is not None:
        await _producer.stop()
        logger.info("Kafka producer stopped", extra={"event": "kafka.producer.stop"})


# ---------------------------------------------------------------------------
# Health / readiness
# ---------------------------------------------------------------------------
@app.get("/health", tags=["ops"])
async def health() -> dict[str, str]:
    return {"status": "ok", "service": SERVICE_NAME}


@app.get("/ready", tags=["ops"])
async def ready() -> dict[str, str]:
    # We consider ourselves ready only if the producer is live.
    if _producer is None:
        raise HTTPException(status_code=503, detail="producer not started")
    return {"status": "ready", "service": SERVICE_NAME}


# ---------------------------------------------------------------------------
# Ingest endpoints
# ---------------------------------------------------------------------------
@app.post(
    "/trades",
    response_model=IngestResponse,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["ingest"],
)
async def ingest_trade(trade: TradeEvent) -> IngestResponse:
    """Validate and publish a single trade event to Kafka."""
    if _producer is None:
        raise HTTPException(status_code=503, detail="producer not started")

    event_id = str(uuid.uuid4())
    payload: dict[str, Any] = trade.model_dump()
    payload["event_id"] = event_id
    payload["ingested_at"] = datetime.now(tz=timezone.utc).isoformat()
    if not payload.get("timestamp"):
        payload["timestamp"] = payload["ingested_at"]

    # Key by instrument so all events for the same symbol go to the same
    # partition — preserves per-instrument ordering for the detector.
    key = trade.instrument

    try:
        md = await _producer.send_and_wait(KAFKA_TOPIC, value=payload, key=key)
    except KafkaError as exc:
        logger.error(
            "Kafka publish failed",
            extra={"event": "kafka.publish.error", "error": str(exc), "event_id": event_id},
        )
        raise HTTPException(status_code=502, detail="downstream kafka error") from exc

    logger.info(
        "Trade ingested",
        extra={
            "event": "trade.ingested",
            "event_id": event_id,
            "instrument": trade.instrument,
            "venue": trade.venue,
            "partition": md.partition,
            "offset": md.offset,
        },
    )
    return IngestResponse(
        event_id=event_id, topic=KAFKA_TOPIC, partition=md.partition, offset=md.offset
    )


@app.post("/trades/generate", tags=["ingest"])
async def generate_synthetic(count: int = 100) -> dict[str, int]:
    """Generate `count` synthetic trades (load-test helper, dev/uat only)."""
    if ENV == "prod":
        raise HTTPException(status_code=403, detail="synthetic generation disabled in prod")
    if count <= 0 or count > 10_000:
        raise HTTPException(status_code=422, detail="count must be in (0, 10000]")

    sent = 0
    for _ in range(count):
        evt = TradeEvent(
            instrument=random.choice(["VOD", "BARC", "HSBA", "BMW", "SAP", "AAPL"]),
            venue=random.choice(list(_ALLOWED_VENUES)),
            side=random.choice(list(_ALLOWED_SIDES)),
            quantity=round(random.uniform(1, 10_000), 2),
            price=round(random.uniform(1, 500), 4),
            currency=random.choice(["GBP", "EUR", "USD"]),
        )
        try:
            await ingest_trade(evt)
            sent += 1
        except HTTPException:
            # keep going on individual failures during load gen
            await asyncio.sleep(0)
            continue
    return {"sent": sent, "requested": count}


# ---------------------------------------------------------------------------
# Global exception handler
# ---------------------------------------------------------------------------
@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled exception", extra={"path": request.url.path})
    return JSONResponse(status_code=500, content={"detail": "An unexpected error occurred."})


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app:app", host="0.0.0.0", port=8080, workers=2, log_config=None, access_log=False)
