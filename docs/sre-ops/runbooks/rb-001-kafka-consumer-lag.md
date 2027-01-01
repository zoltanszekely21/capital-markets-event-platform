# RB-001: Kafka consumer lag

**Triggered by:** Monitor `[capital-markets] Kafka consumer lag > 5000 (anomaly-detector)`
**Severity:** SEV-2 (→ SEV-1 if e2e latency SLO is being burned)
**Service(s) affected:** `anomaly-detector`, `alert-dispatcher` (similar runbook applies)

## What it means

Average consumer-group lag on `trades.raw` exceeded 5000 messages over 5
minutes. The detector is not keeping up with the producer. End-to-end
ingest→alert latency is degrading; downstream `alert-dispatcher` will see the
delay shortly. KEDA should be scaling the detector — if lag is climbing
despite KEDA, something else is wrong.

## First 5 minutes — confirm and triage

1. **Open the "Event Pipeline Health" dashboard.** Look at:
   - Consumer lag by group (which topic, which group?)
   - `anomaly-detector` replica count over time — is KEDA scaling?
   - Kafka broker CPU and under-replicated partitions

2. **Identify the scope:**
   ```bash
   kubectl -n capital-markets get pods -l app.kubernetes.io/name=anomaly-detector
   kubectl -n capital-markets get scaledobject anomaly-detector -o yaml | yq .status
   ```

3. **Check producer side:** is ingestor throughput abnormally high?
   - If yes → traffic burst; KEDA should handle it. Skip to "KEDA scaling
     not working" below if replicas are not climbing.
   - If no → consumer-side problem.

## Branches

### A. Replicas are climbing but lag still growing

The detector is scaled to its `maxReplicaCount: 12` (which equals
`trades.raw` partition count) and is still falling behind.

- Confirm: `kubectl -n capital-markets get deploy anomaly-detector -o jsonpath='{.spec.replicas}'`
- Check per-pod CPU: are pods CPU-throttled?
  `kubectl -n capital-markets top pods -l app.kubernetes.io/name=anomaly-detector`
- Check pod restarts in the last 30m — frequent restarts cause lag to
  re-accumulate after each rebalance.

**Mitigation options (in priority order):**

1. **Vertical bump.** Raise CPU limits in the chart values (`resources.limits.cpu`
   from `1000m` to `2000m`), Helm upgrade. Faster than re-partitioning.
2. **Reduce work per event.** If a recent detector release added expensive
   logic, consider rolling back.
3. **Increase partition count.** Last resort because it's one-way and changes
   ordering guarantees for keys already in the topic. Document the change
   in a postmortem.

### B. KEDA scaling not working

Replicas not climbing despite lag clearly above `lagThreshold: 500`.

1. Is the ScaledObject healthy?
   ```bash
   kubectl -n capital-markets describe scaledobject anomaly-detector
   ```
   Look for `Active=True` and the condition `Ready=True`. Common failure:
   KEDA can't reach the Kafka bootstrap server (DNS, NetworkPolicy).
2. Is the underlying HPA created?
   ```bash
   kubectl -n capital-markets get hpa
   ```
   If the HPA exists but `metrics-server` can't get the metric, KEDA can't
   trigger.
3. Check KEDA operator logs:
   ```bash
   kubectl -n keda logs deploy/keda-operator --tail=200
   ```

**Mitigation:**

- If KEDA is unreachable to Kafka, manually scale: `kubectl scale -n capital-markets deploy/anomaly-detector --replicas=12`
- After 30 min of stable lag drain, restore KEDA control by deleting the
  manual scale (KEDA reconciles in 15s).

### C. Kafka brokers struggling

- Check broker CPU/heap/under-replicated partitions on the dashboard.
- If under-replicated partitions > 0: a broker may be down or the leader
  for some partitions has been failing election. Strimzi auto-recovers in
  most cases.
- If broker CPU is at 90%+: the detector is starving for poll responses.
  This is typically a sizing problem — the path is broker vertical scaling
  via the Strimzi Kafka CR.

## Recovery confirmation

Lag has recovered when:

- Consumer lag on the dashboard is back in the low hundreds.
- KEDA has scaled the detector back down to its `minReplicaCount`.
- "Capital Markets - Overview" shows e2e latency p95 < 2s again.

## After the incident

If we hit `maxReplicaCount` and had to manually intervene, raise a postmortem
even if it was a clean recovery — that's a signal we need either bigger
partitions or a faster detector.
