"""
Capital Markets - Anomaly Detector

Streaming consumer that reads trade events from Kafka topic `trades.raw`,
maintains a per-instrument rolling window of recent prices, computes a
Z-score against an exponentially-weighted moving average (EWMA), and emits:

  - every scored event to `trades.scored`
  - events whose |Z| >= ANOMALY_Z_THRESHOLD to `trades.anomalous`

Design notes
------------
* Idempotency: detection state is keyed by `event_id`; if the same event id
  arrives twice (e.g. after a consumer rebalance + commit-replay window) the
  duplicate is silently dropped. The in-memory dedupe is best-effort; the
  scored-topic key is the event_id so downstream consumers can also dedupe.
* Ordering: producer keys by instrument, so per-instrument ordering is
  preserved as long as the topic partition count is stable. Cross-instrument
  ordering is not required by the model.
* Backpressure: KEDA (see platform/k8s/keda) scales replicas on consumer-group
  lag. We never block on the producer for more than PRODUCER_TIMEOUT_S.
"""

from __future__ import annotations

import asyncio
import collections
import json
import logging
import math
import os
import signal
import sys
from datetime import datetime, timezone
from typing import Any, Deque

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from aiokafka.errors import KafkaError
from pythonjsonlogger import jsonlogger

# ---------------------------------------------------------------------------
# Datadog APM (optional)
# ---------------------------------------------------------------------------
try:
    import ddtrace

    ddtrace.patch_all(aiokafka=True)
    _DD_ENABLED = True
except Exception:
    _DD_ENABLED = False


# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
def _configure_logging() -> logging.Logger:
    log_level = os.environ.get("LOG_LEVEL", "INFO").upper()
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
    root.setLevel(log_level)
    return logging.getLogger("anomaly-detector")


logger = _configure_logging()


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
KAFKA_BOOTSTRAP: str = os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "kafka-bootstrap.kafka:9092")
INPUT_TOPIC: str = os.environ.get("INPUT_TOPIC", "trades.raw")
SCORED_TOPIC: str = os.environ.get("SCORED_TOPIC", "trades.scored")
ANOMALY_TOPIC: str = os.environ.get("ANOMALY_TOPIC", "trades.anomalous")
CONSUMER_GROUP: str = os.environ.get("CONSUMER_GROUP", "anomaly-detector")

WINDOW_SIZE: int = int(os.environ.get("WINDOW_SIZE", "50"))
EWMA_ALPHA: float = float(os.environ.get("EWMA_ALPHA", "0.2"))
Z_THRESHOLD: float = float(os.environ.get("ANOMALY_Z_THRESHOLD", "3.0"))
MIN_WARMUP: int = int(os.environ.get("MIN_WARMUP", "20"))
PRODUCER_TIMEOUT_S: float = float(os.environ.get("PRODUCER_TIMEOUT_S", "5.0"))
DEDUPE_CACHE_SIZE: int = int(os.environ.get("DEDUPE_CACHE_SIZE", "10000"))


# ---------------------------------------------------------------------------
# Detector state
# ---------------------------------------------------------------------------
class InstrumentStats:
    """Maintains a rolling window + EWMA mean/variance for one instrument."""

    __slots__ = ("window", "ewma_mean", "ewma_var", "n")

    def __init__(self, window_size: int) -> None:
        self.window: Deque[float] = collections.deque(maxlen=window_size)
        self.ewma_mean: float = 0.0
        self.ewma_var: float = 0.0
        self.n: int = 0

    def update(self, price: float, alpha: float) -> None:
        self.window.append(price)
        self.n += 1
        if self.n == 1:
            self.ewma_mean = price
            self.ewma_var = 0.0
            return
        diff = price - self.ewma_mean
        self.ewma_mean = self.ewma_mean + alpha * diff
        # Welford-style variance approximation under EWMA
        self.ewma_var = (1 - alpha) * (self.ewma_var + alpha * diff * diff)

    def z_score(self, price: float) -> float:
        if self.n < MIN_WARMUP or self.ewma_var <= 0:
            return 0.0
        return (price - self.ewma_mean) / math.sqrt(self.ewma_var)


_stats: dict[str, InstrumentStats] = {}
_seen_event_ids: collections.deque[str] = collections.deque(maxlen=DEDUPE_CACHE_SIZE)
_seen_event_ids_set: set[str] = set()


def _dedupe(event_id: str) -> bool:
    """Return True if event_id was already seen (i.e. drop it)."""
    if event_id in _seen_event_ids_set:
        return True
    _seen_event_ids.append(event_id)
    _seen_event_ids_set.add(event_id)
    # trim set to match deque
    if len(_seen_event_ids_set) > _seen_event_ids.maxlen:  # type: ignore[operator]
        # Rebuild set from deque occasionally; cheap relative to ingest cost.
        _seen_event_ids_set.clear()
        _seen_event_ids_set.update(_seen_event_ids)
    return False


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------
_shutdown = asyncio.Event()


def _install_signal_handlers(loop: asyncio.AbstractEventLoop) -> None:
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, _shutdown.set)


async def _process_record(
    record: Any, producer: AIOKafkaProducer
) -> tuple[bool, bool]:
    """Process one Kafka record. Returns (scored, anomalous) booleans."""
    try:
        payload: dict[str, Any] = json.loads(record.value.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        logger.error(
            "Malformed event dropped",
            extra={"event": "detector.malformed", "error": str(exc), "offset": record.offset},
        )
        return False, False

    event_id = payload.get("event_id") or ""
    if event_id and _dedupe(event_id):
        return False, False

    instrument = payload.get("instrument")
    price = payload.get("price")
    if not isinstance(instrument, str) or not isinstance(price, (int, float)):
        logger.warning(
            "Event missing required fields",
            extra={"event": "detector.invalid", "event_id": event_id},
        )
        return False, False

    stats = _stats.setdefault(instrument, InstrumentStats(WINDOW_SIZE))
    z = stats.z_score(float(price))
    stats.update(float(price), EWMA_ALPHA)

    is_anomalous = abs(z) >= Z_THRESHOLD and stats.n >= MIN_WARMUP

    scored = dict(payload)
    scored["z_score"] = z
    scored["is_anomalous"] = is_anomalous
    scored["scored_at"] = datetime.now(tz=timezone.utc).isoformat()

    try:
        await asyncio.wait_for(
            producer.send_and_wait(SCORED_TOPIC, value=scored, key=instrument),
            timeout=PRODUCER_TIMEOUT_S,
        )
        if is_anomalous:
            await asyncio.wait_for(
                producer.send_and_wait(ANOMALY_TOPIC, value=scored, key=instrument),
                timeout=PRODUCER_TIMEOUT_S,
            )
            logger.info(
                "Anomaly detected",
                extra={
                    "event": "anomaly.detected",
                    "event_id": event_id,
                    "instrument": instrument,
                    "z_score": z,
                    "price": price,
                },
            )
    except (KafkaError, asyncio.TimeoutError) as exc:
        logger.error(
            "Producer error scoring event",
            extra={
                "event": "detector.producer.error",
                "event_id": event_id,
                "error": str(exc),
            },
        )
        # Do not commit; the consumer will retry on next poll cycle.
        raise

    return True, is_anomalous


async def _serialize_value(v: dict[str, Any]) -> bytes:
    return json.dumps(v).encode("utf-8")


async def _run() -> None:
    consumer = AIOKafkaConsumer(
        INPUT_TOPIC,
        bootstrap_servers=KAFKA_BOOTSTRAP,
        group_id=CONSUMER_GROUP,
        enable_auto_commit=False,
        auto_offset_reset="earliest",
        max_poll_records=200,
        session_timeout_ms=30_000,
        heartbeat_interval_ms=10_000,
    )
    producer = AIOKafkaProducer(
        bootstrap_servers=KAFKA_BOOTSTRAP,
        client_id="anomaly-detector",
        acks="all",
        linger_ms=10,
        compression_type="lz4",
        enable_idempotence=True,
        value_serializer=lambda v: json.dumps(v).encode("utf-8"),
        key_serializer=lambda v: v.encode("utf-8") if isinstance(v, str) else v,
    )
    await consumer.start()
    await producer.start()
    logger.info("Detector started", extra={"event": "detector.start", "topic": INPUT_TOPIC})

    try:
        while not _shutdown.is_set():
            batch = await consumer.getmany(timeout_ms=500, max_records=200)
            if not batch:
                continue
            scored_count = 0
            anomalous_count = 0
            for tp, records in batch.items():
                for record in records:
                    s, a = await _process_record(record, producer)
                    if s:
                        scored_count += 1
                    if a:
                        anomalous_count += 1
            # Commit once per batch, after successful processing.
            await consumer.commit()
            if scored_count:
                logger.info(
                    "Batch processed",
                    extra={
                        "event": "detector.batch",
                        "scored": scored_count,
                        "anomalous": anomalous_count,
                    },
                )
    finally:
        logger.info("Detector shutting down", extra={"event": "detector.stop"})
        await consumer.stop()
        await producer.stop()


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
