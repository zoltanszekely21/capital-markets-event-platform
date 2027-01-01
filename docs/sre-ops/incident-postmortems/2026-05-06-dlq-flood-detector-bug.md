# Postmortem: DLQ flood from anomaly-detector threshold change

**Date:** 2026-05-06
**Severity:** SEV-2
**Author:** Z. Szekely
**Incident commander:** Z. Szekely
**Duration:** 1h 18m (09:42–11:00 UTC)

## Summary

A change to `ANOMALY_Z_THRESHOLD` from `3.0` to `2.0` was deployed to prod
with the intent of catching more borderline cases for an analyst experiment.
Under normal market data distribution, the change increases the anomaly
flag rate from ~0.3% of events to ~4.6% — roughly **15×**. The downstream
alert sink rate-limited at the higher rate; `alert-dispatcher` exhausted
retries and pushed ~31,000 events to `trades.anomalous.dlq` in under an
hour. The fix was a config rollback; the underlying capacity was not the
problem, the change-control was.

## Impact

- ~31,000 events landed in the DLQ over 78 minutes.
- The external alert sink rate-limited from ~10:05 onwards; legitimate
  anomalies from that window did not reach the sink in real time.
- All affected events were eventually replayed manually from the DLQ over
  the following 4 hours (see [reprocessing playbook](../runbooks/rb-003-dlq-buildup.md#reprocessing-the-dlq)).
- Surveillance analysts could query the anomalies via `surveillance-api`
  throughout (persistence path was unaffected — see ADR-0001 design choice).

## Timeline (UTC)

- **09:30** — Analyst team requests a threshold change for an experiment.
  Slack approval from senior analyst; PR opened.
- **09:35** — PR merged after lint/test pass. No load-test was run; no
  staging soak; deploy.yml triggered for prod.
- **09:42** — Helm rollout completes. Detector starts emitting at the new
  threshold.
- **09:48** — DLQ depth monitor `> 25` warning fires.
- **09:51** — DLQ depth monitor `> 100` critical fires. Page sent.
- **09:53** — On-call acks. Opens "Event Pipeline Health" dashboard.
- **09:58** — Confirms: anomaly emission rate is ~15× normal; alert sink is
  returning 429 on most calls; pybreaker is half-opening repeatedly; events
  are flowing to DLQ.
- **10:04** — Decision: roll back the threshold. PR opened.
- **10:07** — Rollback PR merged. (`helm rollback` would also have worked
  and would have been faster; reflex was to "fix forward".)
- **10:12** — New deploy reaches prod. Threshold back to 3.0.
- **10:14** — DLQ stops growing. Existing DLQ events remain queued.
- **10:30** — Alert sink rate-limit window resets.
- **11:00** — Manual reprocessing of DLQ kicked off in batches of 1,000;
  incident closed.

## Root cause

A configuration change with a high blast radius was deployed via the same
pipeline as a low-risk code change. There was no "canary" stage and no
mechanism to detect "the anomaly rate is now 15× normal — that's not what
was intended".

Specifically:

- **No canary.** We don't have a partial-traffic stage for the detector.
  The deploy is all-or-nothing.
- **No pre-deploy estimate.** The PR description said "lower the threshold
  to catch more cases". It did not include "the expected impact on
  downstream rate is N×, here's the math".
- **The deploy pipeline made no distinction** between "image tag bump for a
  logging change" and "config change to the model's headline parameter".

## Why the alert sink fell over

The sink's rate limit is `100 alerts/minute`. Our normal anomaly rate is
~2/minute. Going to 15× normal pushed us to ~30/minute — still under the
limit — but the burst pattern (many anomalies in clusters when volatility
spikes) caused short bursts of 100+/minute that did breach.

Crucially: pybreaker did exactly what it was supposed to. It tripped on
sustained 5xx-equivalent failures (429 was treated as transient → retry → eventual
exhaustion) and shuttled events to the DLQ. The platform behaved correctly.
The change-control did not.

## What went well

- The DLQ monitor (RB-003) fired within 6 minutes and routed to the right
  runbook.
- `surveillance-api` and the Postgres persistence path were unaffected — the
  ADR-0001 decision to persist *before* dispatching paid off here. Analysts
  could see all anomalies even during the dispatch outage.
- The circuit breaker prevented the alert sink from being repeatedly hammered
  past its rate limit — without it we'd have made the sink owner team's day
  much worse than it already was.

## What went poorly

- We deployed a config with 15× blast-radius impact via the same path as a
  logging tweak.
- The on-call instinct was to "fix forward" with a new PR rather than
  `helm rollback`. Cost us ~3 minutes of additional damage.
- We had no estimate of the impact before deploying, and we had no canary.

## Action items

| # | Owner | Action | Status |
|---|-------|--------|--------|
| 1 | Z.S. | Add a "config-change checklist" to the PR template for detector parameter changes: expected anomaly rate, expected downstream rate, sink-side confirmation. | **Done** |
| 2 | A.M. | Implement a canary stage for the detector: shadow-deploy with `trades.raw` consumer group `anomaly-detector-canary` writing only to `trades.scored.canary`, no DLQ side effect. Compare rates for 30 min before promotion. | **Open**, due 2026-06-30 |
| 3 | Platform team | Update on-call rotation training to include `helm rollback` as the first instinct, not "open a fix PR". | **Done** |
| 4 | Z.S. | Move detector tunables to a `ConfigMap` referenced by the deployment; changes to the ConfigMap require a separate approval workflow than image changes. | **Open**, due 2026-06-15 |
| 5 | Z.S. | Add `Datadog monitor:` "anomaly emission rate deviation > 3× rolling average" — catches future bad threshold changes within a minute. | **Done** |

## Lessons

A pipeline that is uniform across "logging change" and "model parameter change"
is uniform in the *wrong* direction. The blast radius of a change should
determine the deployment path, not the lines-of-diff count.

Also: the persist-before-dispatch design choice from ADR-0001 was the single
thing that kept this from being a SEV-1. It cost a small amount of complexity
in the dispatcher; it bought us a graceful degradation mode where analysts
were unblocked even while the alert sink was unreachable.
