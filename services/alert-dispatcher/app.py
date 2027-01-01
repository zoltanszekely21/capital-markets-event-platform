"""
Capital Markets - Alert Dispatcher

Consumes `trades.anomalous` and dispatches alerts to an external sink
(Slack-style webhook stub). Demonstrates the full reliability toolkit:

  - Exponential-backoff retries (tenacity)
  - Circuit breaker on the alert sink (pybreaker)
  - Dead-letter queue: events that exhaust retries OR trip the breaker
    are routed to `trades.anomalous.dlq` with failure metadata
  - Idempotent persistence to Postgres (ON CONFLICT DO NOTHING)
  - Manual offset commit only after successful handling OR DLQ routing
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import sys
from datetime import datetime, timezone
from typing import Any

import asyncpg
import httpx
import pybreaker
from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from aiokafka.errors import KafkaError
from pythonjsonlogger import jsonlogger
from tenacity import (
    AsyncRetrying,
    RetryError,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

# ---------------------------------------------------------------------------
# Datadog APM (optional)
# ---------------------------------------------------------------------------
try:
    import ddtrace

    ddtrace.patch_all(aiokafka=True, asyncpg=True, httpx=True)
    _DD_ENABLED = True
except Exception:
    _DD_ENABLED = False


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
    return logging.getLogger("alert-dispatcher")


logger = _configure_logging()


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
KAFKA_BOOTSTRAP: str = os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "kafka-bootstrap.kafka:9092")
INPUT_TOPIC: str = os.environ.get("INPUT_TOPIC", "trades.anomalous")
DLQ_TOPIC: str = os.environ.get("DLQ_TOPIC", "trades.anomalous.dlq")
CONSUMER_GROUP: str = os.environ.get("CONSUMER_GROUP", "alert-dispatcher")

ALERT_WEBHOOK_URL: str = os.environ.get("ALERT_WEBHOOK_URL", "")
ALERT_HTTP_TIMEOUT_S: float = float(os.environ.get("ALERT_HTTP_TIMEOUT_S", "3.0"))

RETRY_MAX_ATTEMPTS: int = int(os.environ.get("RETRY_MAX_ATTEMPTS", "4"))
RETRY_INITIAL_WAIT_S: float = float(os.environ.get("RETRY_INITIAL_WAIT_S", "0.5"))
RETRY_MAX_WAIT_S: float = float(os.environ.get("RETRY_MAX_WAIT_S", "8.0"))

BREAKER_FAIL_MAX: int = int(os.environ.get("BREAKER_FAIL_MAX", "5"))
BREAKER_RESET_TIMEOUT_S: int = int(os.environ.get("BREAKER_RESET_TIMEOUT_S", "30"))

PG_DSN: str = os.environ.get(
    "POSTGRES_DSN",
    "postgresql://surveillance:changeme@postgres.capital-markets:5432/surveillance",
)


# ---------------------------------------------------------------------------
# Circuit breaker (around the external alert sink)
# ---------------------------------------------------------------------------
_breaker = pybreaker.CircuitBreaker(
    fail_max=BREAKER_FAIL_MAX,
    reset_timeout=BREAKER_RESET_TIMEOUT_S,
    name="alert-sink",
)


class TransientSinkError(Exception):
    """Retryable error from the alert sink (5xx, timeout, conn reset)."""


class PermanentSinkError(Exception):
    """Non-retryable error from the alert sink (4xx other than 429)."""


# ---------------------------------------------------------------------------
# Sink call with retry + breaker
# ---------------------------------------------------------------------------
async def _post_to_sink(client: httpx.AsyncClient, payload: dict[str, Any]) -> None:
    """Single HTTP call to the alert sink. Raises Transient/Permanent SinkError."""
    if not ALERT_WEBHOOK_URL:
        # In dev we may run without a webhook; treat as success for the demo.
        logger.debug(
            "Alert sink not configured; skipping HTTP call",
            extra={"event": "alert.sink.skip"},
        )
        return
    try:
        resp = await client.post(
            ALERT_WEBHOOK_URL, json=payload, timeout=ALERT_HTTP_TIMEOUT_S
        )
    except (httpx.TimeoutException, httpx.TransportError) as exc:
        raise TransientSinkError(f"transport error: {exc}") from exc

    if resp.status_code >= 500 or resp.status_code == 429:
        raise TransientSinkError(f"sink returned {resp.status_code}")
    if resp.status_code >= 400:
        raise PermanentSinkError(f"sink returned {resp.status_code}: {resp.text[:200]}")


@_breaker
async def _dispatch_with_retries(
    client: httpx.AsyncClient, payload: dict[str, Any]
) -> None:
    """Dispatch to the sink with exponential-backoff retries on transient errors."""
    async for attempt in AsyncRetrying(
        stop=stop_after_attempt(RETRY_MAX_ATTEMPTS),
        wait=wait_exponential(multiplier=RETRY_INITIAL_WAIT_S, max=RETRY_MAX_WAIT_S),
        retry=retry_if_exception_type(TransientSinkError),
        reraise=True,
    ):
        with attempt:
            await _post_to_sink(client, payload)


# ---------------------------------------------------------------------------
# Persistence (idempotent)
# ---------------------------------------------------------------------------
async def _persist(pool: asyncpg.Pool, payload: dict[str, Any]) -> None:
    async with pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO anomalies
              (event_id, instrument, venue, side, quantity, price, currency,
               z_score, detected_at)
            VALUES ($1,$2,$3,$4,$5,$6,$7,$8, COALESCE($9, NOW()))
            ON CONFLICT (event_id) DO NOTHING
            """,
            payload.get("event_id"),
            payload.get("instrument"),
            payload.get("venue"),
            payload.get("side"),
            float(payload.get("quantity", 0)),
            float(payload.get("price", 0)),
            payload.get("currency"),
            float(payload.get("z_score", 0)),
            _parse_ts(payload.get("scored_at")),
        )


def _parse_ts(s: Any) -> datetime | None:
    if not isinstance(s, str):
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------
_shutdown = asyncio.Event()


def _install_signal_handlers(loop: asyncio.AbstractEventLoop) -> None:
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, _shutdown.set)


async def _send_to_dlq(
    producer: AIOKafkaProducer, payload: dict[str, Any], reason: str
) -> None:
    dlq_payload = {
        **payload,
        "dlq_reason": reason,
        "dlq_at": datetime.now(tz=timezone.utc).isoformat(),
    }
    await producer.send_and_wait(
        DLQ_TOPIC, value=dlq_payload, key=payload.get("instrument", "")
    )
    logger.warning(
        "Event sent to DLQ",
        extra={
            "event": "alert.dlq",
            "event_id": payload.get("event_id"),
            "reason": reason,
        },
    )


async def _handle_record(
    record: Any,
    client: httpx.AsyncClient,
    pool: asyncpg.Pool,
    dlq_producer: AIOKafkaProducer,
) -> None:
    try:
        payload: dict[str, Any] = json.loads(record.value.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        logger.error(
            "Malformed event dropped to DLQ",
            extra={
                "event": "alert.malformed",
                "error": str(exc),
                "offset": record.offset,
            },
        )
        await _send_to_dlq(dlq_producer, {"raw": record.value.decode("utf-8", errors="replace")}, reason="malformed")
        return

    # 1. Persist first (idempotent). This makes the surveillance-api query
    #    surface the anomaly even if the external sink is degraded.
    try:
        await _persist(pool, payload)
    except Exception as exc:  # noqa: BLE001
        # Persistence failure is treated as a hard failure — re-raise so the
        # consumer does NOT commit and the message will be redelivered.
        logger.error(
            "Persistence failed",
            extra={"event": "alert.persist.error", "error": str(exc)},
        )
        raise

    # 2. Dispatch to external sink with retries + breaker.
    try:
        await _dispatch_with_retries(client, payload)
    except pybreaker.CircuitBreakerError:
        await _send_to_dlq(dlq_producer, payload, reason="circuit_open")
    except RetryError as exc:
        await _send_to_dlq(
            dlq_producer, payload, reason=f"retries_exhausted:{exc.last_attempt.exception()}"
        )
    except PermanentSinkError as exc:
        await _send_to_dlq(dlq_producer, payload, reason=f"permanent:{exc}")
    except Exception as exc:  # noqa: BLE001
        await _send_to_dlq(dlq_producer, payload, reason=f"unexpected:{exc}")
    else:
        logger.info(
            "Alert dispatched",
            extra={
                "event": "alert.dispatched",
                "event_id": payload.get("event_id"),
                "instrument": payload.get("instrument"),
            },
        )


async def _run() -> None:
    pool = await asyncpg.create_pool(dsn=PG_DSN, min_size=2, max_size=10, command_timeout=10)
    consumer = AIOKafkaConsumer(
        INPUT_TOPIC,
        bootstrap_servers=KAFKA_BOOTSTRAP,
        group_id=CONSUMER_GROUP,
        enable_auto_commit=False,
        auto_offset_reset="earliest",
        max_poll_records=50,
    )
    producer = AIOKafkaProducer(
        bootstrap_servers=KAFKA_BOOTSTRAP,
        client_id="alert-dispatcher-dlq",
        acks="all",
        enable_idempotence=True,
        value_serializer=lambda v: json.dumps(v).encode("utf-8"),
        key_serializer=lambda v: v.encode("utf-8") if isinstance(v, str) else v,
    )
    await consumer.start()
    await producer.start()

    async with httpx.AsyncClient() as client:
        logger.info(
            "Alert dispatcher started",
            extra={"event": "alert.start", "topic": INPUT_TOPIC, "dlq": DLQ_TOPIC},
        )
        try:
            while not _shutdown.is_set():
                batch = await consumer.getmany(timeout_ms=500, max_records=50)
                if not batch:
                    continue
                for tp, records in batch.items():
                    for record in records:
                        await _handle_record(record, client, pool, producer)
                await consumer.commit()
        finally:
            logger.info("Alert dispatcher shutting down", extra={"event": "alert.stop"})
            await consumer.stop()
            await producer.stop()
            await pool.close()


def main() -> None:
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    _install_signal_handlers(loop)
    try:
        loop.run_until_complete(_run())
    finally:
        loop.close()


if __name__ == "__main__":
    main()
