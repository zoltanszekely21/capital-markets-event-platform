# ADR-0005: Rolling-window Z-score with EWMA for the v1 detector

**Status:** Accepted
**Date:** 2026-03

## Context

`anomaly-detector` needs to flag outlier trades on a per-instrument basis,
in real time, on a streaming feed of unknown distribution per symbol. Several
families of approach are reasonable:

1. **Statistical baseline:** rolling-window mean + variance, flag events past
   N standard deviations. Cheap, interpretable.
2. **EWMA + statistical control limits:** like (1) but recent data weighted
   more heavily — better tracking of changing volatility regimes.
3. **Isolation Forest** (offline-trained, online-scored).
4. **LSTM / autoencoder** reconstruction-error models.

## Decision

A hybrid of (1) and (2): a rolling window per instrument feeds an
exponentially-weighted moving mean and variance; Z-score is computed against
that EWMA; events with `|Z| >= 3.0` after a warmup period are flagged.

## Rationale

The v1 detector exists to prove the pipeline. The pipeline characteristics
we care about — partition strategy, lag-driven autoscaling, idempotency,
DLQ behavior, end-to-end latency — are independent of which detector we run.
Spending three months on an LSTM that we'd then have to govern as a model
artifact is the wrong order of priority.

The chosen approach has properties we want for v1:

- **No model artifact.** No registry, no `model.pkl` versioning, no
  retraining cadence to manage, no per-environment training data leakage
  worries. The "model" is purely in-process state.
- **Interpretable.** Every alert can be answered with "the price was 3.2σ
  above its EWMA over the last 50 events on this symbol". Analysts can sanity-
  check this in their head; they cannot sanity-check an autoencoder loss.
- **Cheap.** O(1) update per event. Easily handles the load the rest of the
  platform is sized for.
- **Streaming-native.** Window slides per event. There is no notion of a
  training/serving split.

The losses are real:

- **No multi-feature correlation.** A trade that is anomalous *given the
  current state of the order book* but normal in isolation will not be
  flagged. v2 could add a feature-stream join.
- **Cold-start.** First 20 events on a new instrument cannot be scored
  (`MIN_WARMUP=20`). Acceptable for an internal platform; would not be
  acceptable for an external compliance-grade product.
- **No labeled-data feedback loop.** Analysts marking alerts as
  false-positive does not (yet) tighten or loosen the threshold.

## Implementation notes

- `WINDOW_SIZE=50`: a deliberate choice — large enough to absorb a single
  large but legitimate trade, small enough to react when regime changes
  arrive.
- `EWMA_ALPHA=0.2`: half-life of about 3 events. Tracks volatility regimes
  without over-fitting to a single tick.
- `Z_THRESHOLD=3.0`: ~0.3% of normally-distributed events flagged. Tunable
  per-environment via Helm values.

## Consequences

- Detector state is pod-local and rebuilt on restart. After a rolling restart,
  every instrument re-enters warmup for `MIN_WARMUP` events. Postmortem
  [2026-05-XX-dlq-flood](../sre-ops/incident-postmortems/2026-05-XX-dlq-flood-detector-bug.md)
  records the time we tightened the threshold without re-checking warmup
  semantics; we now require canary deploys for detector changes.
- We have a clean A/B path for v2: a second consumer group on `trades.raw`
  running the candidate model writes to `trades.scored.candidate`. The
  alerting topic remains v1 until shadow comparison shows v2 is at least as
  good.

## Revisit if

- Analyst false-positive feedback consistently exceeds 10%.
- Cross-instrument or cross-feature anomalies become the dominant compliance
  question (this is an outright limitation of the model, not a tuning issue).
