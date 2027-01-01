# ADR-0001: Self-managed Kafka (Strimzi) over Azure Event Hubs Kafka surface

**Status:** Accepted
**Date:** 2026-03

## Context

The event pipeline needs a durable, partitioned, replayable log. Two obvious
options on Azure:

1. **Azure Event Hubs** with the Kafka-compatible endpoint (no broker management,
   pay-per-event, transparent scaling).
2. **Self-managed Apache Kafka** on AKS via the **Strimzi** operator (full
   control over broker config, ACLs, topic-level settings, and clients).

## Decision

Self-managed Kafka via Strimzi.

## Rationale

| Dimension | Event Hubs | Self-managed (Strimzi) |
|-----------|-----------|------------------------|
| Operational burden | Near-zero | Real — operator + JMX + capacity planning |
| Vendor lock-in | High (Azure-specific quotas/billing) | Low (portable to any K8s) |
| Per-topic retention | Up to 7 days (90 days on Premium) | Unlimited (subject to disk) |
| Compaction | Not supported | Native (`cleanup.policy=compact`) |
| Transactions / EoS | Limited | Full Kafka transactional API |
| Client library compat | Kafka protocol up to a point — some configs ignored | Full upstream Kafka |
| Cost at our throughput | Comparable until ~10MB/s; tilts toward self-managed at sustained load | Predictable VM cost |
| Schema registry | Separate Azure offering | Free to bring our own (Apicurio, Confluent) |

The deciding factors were **(a) the compaction limitation** in Event Hubs —
likely needed for a future "current position per instrument" topic — and
**(b) the operational learning**: this project exists in part as a vehicle to
demonstrate end-to-end ownership of a streaming platform. Hiding Kafka behind
Event Hubs would defeat that.

## Consequences

- We own broker upgrades, JVM tuning, and disk capacity planning.
- We need monitoring on under-replicated partitions, ISR shrinks, and broker
  GC pauses (Datadog Kafka integration handles this).
- We can use the full Kafka admin API for repartitioning, replay, and
  topic-level config changes without an Azure support ticket.
- Migrating off Azure later is one config change for the bootstrap servers.

## Alternatives considered and rejected

- **Confluent Cloud.** Clean API, fully managed. Rejected on cost at expected
  prod scale and on the same learning-objective argument as Event Hubs.
- **Redpanda.** Single-binary, Kafka API. Genuinely interesting but its
  operator and ecosystem are less battle-tested than Strimzi in 2026.

## Revisit if

- Sustained throughput drops permanently below ~1 MB/s — then Event Hubs is
  cheaper and lower-toil.
- The on-call burden of broker upgrades becomes the loudest pain point in
  postmortems for two consecutive quarters.
