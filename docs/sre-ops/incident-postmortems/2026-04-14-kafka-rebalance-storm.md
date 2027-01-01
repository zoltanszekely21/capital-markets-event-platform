# Postmortem: Kafka rebalance storm during anomaly-detector rollout

**Date:** 2026-04-14
**Severity:** SEV-2
**Author:** Z. Szekely
**Incident commander:** A. Marin
**Duration:** 47 minutes (14:08–14:55 UTC)

## Summary

A rolling restart of `anomaly-detector` (10 pods) triggered a cascade of
Kafka consumer-group rebalances. Each rebalance paused consumption for the
entire group for 20–60 seconds. The rolling restart kept new pods joining
and old pods leaving, so the group entered a rebalance loop. Consumer lag on
`trades.raw` climbed to ~2.4M messages. End-to-end ingest→alert latency p95
hit 84 seconds (SLO is 2 s). No data was lost; no anomalies were missed;
the SLO error budget for the month was halved in 47 minutes.

## Impact

- E2E latency p95 exceeded SLO for 47 minutes.
- Surveillance analysts saw alert delays of 30–90 seconds for anomalies
  detected during the window.
- No data loss. All trades were eventually scored and persisted.

## Timeline (UTC)

- **14:00** — Routine `helm upgrade` of `anomaly-detector` triggered via
  `deploy.yml` GitHub Action (image bump for a logging change).
- **14:02** — Rolling update begins. `maxSurge=1, maxUnavailable=0`. New pod
  spins up, joins consumer group → rebalance #1.
- **14:08** — Lag monitor `kafka.consumer_lag > 5000` fires.
- **14:09** — On-call (Z.S.) acks; opens dashboard. Sees lag climbing while
  rolling update continues.
- **14:14** — Lag at ~800K. On-call recognises rebalance loop pattern from
  consumer logs (`partitions revoked` / `partitions assigned` every ~30s).
- **14:18** — On-call pauses the rolling update:
  `kubectl -n capital-markets rollout pause deploy/anomaly-detector`.
  Rebalances stop. The 7 already-restarted pods start draining lag.
- **14:32** — Lag has drained to ~50K and is decreasing.
- **14:42** — Lag back to baseline. Remaining 3 old-version pods are still
  running.
- **14:48** — On-call resumes the rollout with a much slower cadence (5-min
  gap between pod replacements, by editing the deployment to
  `minReadySeconds: 300`). Remaining 3 pods cycle without lag spike.
- **14:55** — Rollout complete. Incident closed.

## Root cause

`anomaly-detector` uses the **default** Kafka consumer rebalance protocol
(`RangeAssignor`). On every group membership change, all partitions are
revoked from all members and re-assigned. With 12 partitions and 10 pods
each holding 1–2 partitions, each rolling-update pod swap caused a full
group pause of ~30 seconds.

A normal rolling update on 10 pods takes 5–10 minutes. With a 30-second pause
per pod swap and 1 swap every minute, we spent roughly half of every minute
paused. Under steady-state load, that's enough to backlog lag faster than we
were processing it. Once lag climbed past a few hundred thousand, the
detector pods, each grinding through their backlog, weren't reaching the
heartbeat in time, which caused **additional** unwanted rebalances on top of
the deliberate ones.

## What went well

- The lag monitor (RB-001) fired within ~6 minutes and pointed at the right
  service.
- Pausing the rollout was the right call and stopped the cascade immediately.
- No data lost; no anomalies missed (just delayed).
- Postgres, Redis, and surveillance-api were unaffected.

## What went poorly

- The rolling update was kicked off during a moderate-load window without a
  pre-deploy lag-headroom check.
- The Helm chart's default `maxSurge=1, maxUnavailable=0` is wrong for a
  Kafka consumer — it actively *creates* rebalances on every pod swap. For
  HTTP services that pattern is correct, so we'd copied it without thinking.
- We did not know what the "right" consumer rebalance protocol was for our
  case. (It's `CooperativeStickyAssignor` — sticky + incremental.)

## Action items

| # | Owner | Action | Status |
|---|-------|--------|--------|
| 1 | Z.S. | Switch `anomaly-detector` and `alert-dispatcher` to `CooperativeStickyAssignor` (`partition_assignment_strategy=...`). | **Done** (PR #213) |
| 2 | Z.S. | Raise `minReadySeconds` on consumer deployments to give the group time to stabilise between pod swaps. | **Done** (PR #213) |
| 3 | A.M. | Add a dashboard widget: "rebalance events in last hour" — surfaces the loop pattern at a glance. | **Done** |
| 4 | Platform team | Document consumer-rollout protocol: pause-on-symptom, slow cadence. Added as appendix to RB-001. | **Done** |
| 5 | Z.S. | Open an investigation: should consumer pods use static group membership (`group.instance.id`) to avoid rebalances on rolling restart entirely? | **Open**, due 2026-05-30 |

## Lessons

The HTTP-service rolling-update defaults are wrong for stateful Kafka
consumers. We had unthinkingly inherited a Helm chart pattern. The general
lesson: when a chart template applies to a fundamentally different workload
shape, the defaults need to be re-derived, not copied.
