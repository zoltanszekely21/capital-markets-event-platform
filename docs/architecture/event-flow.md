# Event Flow

This document walks one trade event through the platform end-to-end, naming the
topics, keys, partitions, and contracts at each hop.

## Topics

| Topic | Partitions | Retention | RF | min.insync | Purpose |
|-------|-----------:|----------:|---:|-----------:|---------|
| `trades.raw` | 12 | 7 days | 3 | 2 | All ingested trades |
| `trades.scored` | 12 | 3 days | 3 | 2 | Every event with a Z-score attached |
| `trades.anomalous` | 6 | 30 days | 3 | 2 | Subset where `|Z| >= threshold` |
| `trades.anomalous.dlq` | 3 | 30 days | 3 | 2 | Events the alert dispatcher could not handle |

Partition counts were chosen to give the detector enough room to scale
horizontally (12) while not over-provisioning the rarer anomaly stream (6) or
the DLQ (3). Increasing partitions later is a one-way operation in Kafka.

## Hop 1: REST → `trades.raw`

`market-data-ingestor` accepts a POST and validates the schema. Once accepted,
it produces to `trades.raw`:

| Field | Source |
|-------|--------|
| key | `instrument` (e.g. `"VOD"`) |
| value | full JSON payload + `event_id` (UUID v4) + `ingested_at` |
| headers | none in v1 (planned: `x-source`, `x-trace-id`) |

Producer config:
- `acks=all`
- `enable_idempotence=true`
- `compression.type=lz4`
- `linger.ms=10`

The combination of `acks=all` + `enable_idempotence=true` gives us
exactly-once *within a single producer session* and durability against single-
broker loss given `min.insync.replicas=2`.

## Hop 2: `trades.raw` → `trades.scored`

`anomaly-detector` is one consumer group reading `trades.raw`. Per partition:

1. Poll up to 200 records.
2. For each record:
   - dedupe by `event_id` against an in-memory bounded LRU
   - update the per-instrument rolling window + EWMA mean/variance
   - compute Z-score against the *previous* state (so the event being scored
     is not its own input)
3. Emit each record to `trades.scored` with the same key.
4. If `|Z| >= 3.0` and warmup is satisfied, also emit to `trades.anomalous`.
5. Commit offsets once per batch.

A consumer crash between step 4 and step 5 results in those messages being
re-delivered. The dedupe at step 2 makes that safe.

## Hop 3: `trades.anomalous` → external sink

`alert-dispatcher` is a separate consumer group on `trades.anomalous`:

1. Persist the anomaly to Postgres (`INSERT ... ON CONFLICT (event_id) DO NOTHING`)
2. POST to the configured alert webhook, wrapped in:
   - tenacity retry: 4 attempts, exponential backoff 0.5→8s, only on transient errors
   - pybreaker: 5 consecutive failures opens the breaker for 30s
3. On any of (retry exhausted, breaker open, permanent 4xx), publish the
   event to `trades.anomalous.dlq` with a `dlq_reason` field.
4. Commit offsets once per batch.

The persist-first-then-dispatch ordering is deliberate. It means
`surveillance-api` always sees the anomaly in the database even if the alert
sink is unreachable for hours — operators can query and act manually while
the external dependency recovers.

## End-to-end latency budget

Target SLO: **ingest → alert dispatched, p95 < 2 seconds** under steady state.

Indicative breakdown at p95 (measured in dev under synthetic load):

| Stage | Budget |
|-------|-------:|
| HTTP accept → Kafka write (`trades.raw`) | 50 ms |
| Detector poll + score + write (`trades.scored`/`trades.anomalous`) | 200 ms |
| Dispatcher poll + persist + POST | 400 ms |
| Headroom for retry on first failure | 1350 ms |
| **Total p95** | **2000 ms** |

When the budget is consistently exceeded, the most common cause is
`anomaly-detector` lag — KEDA should have scaled but did not (see
[RB-005](../sre-ops/runbooks/rb-005-keda-not-scaling.md)).
