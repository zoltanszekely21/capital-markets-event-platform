# Architecture Overview

## What this platform does

The Capital Markets Event Processing Platform simulates a **real-time trade
surveillance pipeline** of the kind found at sell-side investment banks and
trading venues. It accepts trade events as they happen, scores each one against
a streaming statistical model, flags anomalies (price spikes, volume bursts,
off-distribution moves on illiquid names), persists those anomalies for analyst
query, and dispatches alerts to downstream sinks (Slack / PagerDuty / a
compliance ticketing system — represented here by a webhook stub).

The platform is **not** designed to be a market data system in the strict
sense; it's an honest reference implementation of the *infrastructure and
operational patterns* that a system like that requires:

- Sub-second end-to-end latency from ingest to alert at moderate throughput
- Bounded scale-out on bursty input
- Graceful degradation when one downstream is slow or down
- Operability: lag is paged on, DLQs are paged on, deploys are zero-downtime

## High-level flow

```
                 +---------------------+
                 | external feeds      |
                 | (simulated by gen)  |
                 +----------+----------+
                            |
                            | HTTP POST /trades
                            v
                +-----------------------+
                | market-data-ingestor  |  (FastAPI, HPA on CPU)
                |  validate + enrich    |
                +-----------+-----------+
                            |
                            | Kafka produce (keyed by instrument)
                            v
                +-------- trades.raw -----+----------------+
                |                                          |
                v                                          |
       +-------------------+                               |
       | anomaly-detector  |  (KEDA-scaled by lag)         |
       |  rolling Z-score  |                               |
       |  EWMA per symbol  |                               |
       +-------+-----------+                               |
               | scored                                    |
               v                                           |
        trades.scored                                      |
               |                                           |
               | flagged subset                            |
               v                                           |
        trades.anomalous                                   |
               |                                           |
               v                                           |
       +-------------------+      retry/breaker     +------+----------+
       | alert-dispatcher  |---------------------> | external alert  |
       |  tenacity         |                       | sink (webhook)  |
       |  pybreaker        |                       +-----------------+
       |  DLQ              |
       +-------+-----------+
               |  persist (idempotent)
               v
        Postgres (anomalies table)
               ^
               |
       +-------+-----------+
       | surveillance-api  |  (FastAPI, HPA on CPU)
       |  Redis cache 30s  |
       +-------------------+
```

## Why this architecture (vs. obvious alternatives)

### Why Kafka and not a queue?

A FIFO queue would lose two things this platform needs:

1. **Replay.** When we ship a new detector or fix a scoring bug, we want to
   re-process the last N hours. Topics with retention give us that for free.
2. **Multiple independent consumer groups.** `trades.scored` is consumed by the
   alert dispatcher today; tomorrow a reporting service can join the same
   topic at the same offsets without changing the producer.

### Why partition by instrument?

Cross-instrument ordering does not matter to the detector. Per-instrument
ordering matters a lot — the rolling Z-score assumes events arrive in the
order they happened. Partitioning by instrument (the Kafka message key)
guarantees that all events for one ticker land on the same partition and are
therefore consumed in order by one consumer instance. This is the standard
pattern but it has consequences: max parallelism for a consumer group is
bounded by partition count, which is why `trades.raw` has 12 partitions —
that's the ceiling KEDA can scale `anomaly-detector` to.

### Why a separate `trades.anomalous` topic?

We could have made `alert-dispatcher` filter `trades.scored` itself. Splitting
gives us:

- **A smaller, longer-retained topic for anomalies** (30 days vs 3 days). The
  data analysts who care about anomalies don't need to re-scan terabytes of
  normal trades.
- **Smaller blast radius for an alert-dispatcher bug.** A bad alert-dispatcher
  release that crash-loops doesn't pile lag on the much larger `trades.scored`
  topic.

### Why KEDA over plain HPA?

`anomaly-detector` and `alert-dispatcher` are I/O-bound consumers, not CPU-bound
services. Under a sudden burst of input, their CPU usage stays roughly flat
(more Kafka polls) while lag climbs into the millions. HPA would never scale
them. KEDA reads `kafka.consumer_lag` directly and creates an HPA whose target
metric is *lag per replica*, which is what we actually care about. See
[ADR-0002](adr/0002-keda-for-kafka-autoscaling.md).

### Why Workload Identity?

Two reasons. First, the older AAD Pod Identity is deprecated. Second, Workload
Identity uses OIDC federation between the AKS cluster and Entra ID — there is
no privileged daemon ("mic"/"nmi") sitting in the cluster intercepting IMDS
calls, which removes a meaningful attack surface. See
[ADR-0003](adr/0003-workload-identity-vs-pod-identity.md).

### Why Datadog?

We need APM, metrics, and logs. We have a team of platform engineers, not a
team of observability engineers. Running self-hosted Prometheus + Grafana +
Loki + Tempo + Alertmanager on-call is itself a platform; Datadog lets us
spend that budget elsewhere. See
[ADR-0004](adr/0004-observability-datadog.md).

## What is intentionally *not* in this platform

To stay honest about scope, the following are noted but not implemented:

- **Schema registry.** In a real environment, `trades.raw` would be Avro/Protobuf
  with a Confluent or Apicurio registry. Here it's JSON with pydantic
  validation at the ingest boundary.
- **Real-time exactly-once.** Producers use idempotent writes and consumers
  use manual commit + dedupe on event id, which gets us *effectively-once*.
  True exactly-once (Kafka transactions across read-process-write) was judged
  not worth the operational complexity for v1.
- **A real ML model.** The detector uses rolling Z-score over EWMA, which is
  interpretable and has no model-artifact governance overhead. A future
  iteration could A/B against an Isolation Forest or an LSTM autoencoder by
  adding a second consumer on `trades.raw`. See
  [ADR-0005](adr/0005-anomaly-detection-approach.md).
- **Replay tooling.** The topic retention enables replay; a CLI to drive it
  (rewind a consumer group to a timestamp) is not included.

## Failure modes we explicitly handle

| Failure | How we handle it |
|---------|------------------|
| Detector pod crashes mid-batch | Manual commit per batch — uncommitted offsets are re-delivered on rebalance |
| Detector receives duplicate event | In-memory `event_id` dedupe (best effort) plus idempotent downstream persist |
| External alert sink is degraded (5xx, timeout) | Tenacity exponential-backoff retries (4 attempts) |
| External alert sink is hard-down | Pybreaker opens after 5 consecutive failures; events route to DLQ |
| External alert sink rejects permanently (4xx) | Event routed to DLQ with reason `permanent` |
| Postgres unavailable | Persistence failure → no commit → message re-delivered (back-pressure naturally builds) |
| Kafka broker reboot / rebalance | Brokers RF=3, min.insync=2; consumers `session.timeout.ms=30s`; static membership not used (acceptable rebalance for v1) |
| Burst of trades 10× normal | KEDA scales detector to 12 replicas (= partition count); ingestor HPA scales to 10; surveillance-api unaffected because reads are cache-hot |
| Detector emits floods of false anomalies | Postmortem [2026-05-XX-dlq-flood-detector-bug](../sre-ops/incident-postmortems/2026-05-XX-dlq-flood-detector-bug.md) shows the canary discipline we now apply |
