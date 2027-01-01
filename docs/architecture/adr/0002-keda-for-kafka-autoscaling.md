# ADR-0002: KEDA for Kafka consumer autoscaling

**Status:** Accepted
**Date:** 2026-03

## Context

`anomaly-detector` and `alert-dispatcher` are Kafka consumers. They are
I/O-bound: most of their wall-clock time is spent waiting on Kafka or on
the alert sink, not on the CPU. We need a way to scale them out under bursty
load.

The default in Kubernetes is the **HorizontalPodAutoscaler** with a CPU or
memory target. There is also **KEDA**, which is essentially HPA with extra
trigger types (Kafka lag, Azure Service Bus depth, Prometheus query, etc.).

## Decision

KEDA, triggering on Kafka consumer-group lag.

## Rationale

The signal we actually want is *backlog per replica*. CPU is a poor proxy:

- In normal operation: CPU sits at maybe 5–10%. Lag is in the low hundreds.
- Under a 10× burst: CPU climbs to perhaps 20–30%. Lag explodes to millions.

HPA with `targetCPUUtilization=70%` will **never trigger** on this workload.
By the time CPU hit 70%, lag would already be at a point that exceeds our
end-to-end latency SLO by orders of magnitude.

KEDA's Kafka trigger reads `kafka.consumer_lag` for the consumer group and
creates an internal HPA whose target is `(current lag) / (desired lag per
replica)`. That maps directly to the operational question we care about:
"is the backlog growing faster than we can drain it?"

## Configuration

For `anomaly-detector`:

- `lagThreshold: 500` — scale up when avg lag per replica exceeds 500
- `pollingInterval: 15s`
- `cooldownPeriod: 120s` — avoid flapping after a burst subsides
- `minReplicaCount: 1`, `maxReplicaCount: 12` — bounded by partition count

For `alert-dispatcher`:

- `lagThreshold: 50` — anomalies are rare; we want low e2e latency
- `maxReplicaCount: 6` — partition count for `trades.anomalous`

## Consequences

- KEDA operator is one more component to upgrade and monitor.
- We are bounded by partition count on the upper end; increasing partitions
  later requires careful coordination because Kafka does not redistribute
  existing keys.
- KEDA's `fallback` behaviour means that if it can't fetch the lag metric
  (Kafka admin API unreachable), it falls back to a static replica count
  rather than scaling to zero.

## Alternatives considered and rejected

- **HPA with `external metrics` adapter pointed at Datadog.** Works, but
  introduces a dependency on Datadog's metrics being recent enough for a
  fast-moving signal. KEDA goes straight to Kafka, which is more direct.
- **Static replica counts sized for peak.** Wastes money on the 23 hours of
  the day we are not at peak. Also gives no graceful response to the rare
  >peak burst.

## Revisit if

- We move to Azure Event Hubs (the Kafka trigger no longer applies cleanly).
- We need scale-to-zero for cost reasons in dev (currently `minReplicaCount: 1`).
