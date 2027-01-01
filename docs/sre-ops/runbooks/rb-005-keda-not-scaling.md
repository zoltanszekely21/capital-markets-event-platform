# RB-005: KEDA not scaling consumers

**Triggered by:** Composite — lag is high (RB-001 fires) but replica count
is not increasing.
**Severity:** SEV-2 (the autoscaling guarantee has failed; manual operation
required)
**Service(s) affected:** `anomaly-detector`, `alert-dispatcher`

## What it means

KEDA is responsible for scaling our two Kafka consumers based on consumer-group
lag. If KEDA is not reacting, we lose the platform's primary mechanism for
handling load bursts.

## First 5 minutes

1. **Confirm the symptom:**
   ```bash
   kubectl -n capital-markets get scaledobject
   kubectl -n capital-markets describe scaledobject anomaly-detector
   ```
   Look at:
   - `Status.Conditions` — should have `Ready=True, Active=True`.
   - `Status.LastActiveTime` — when did it last scale?

2. **Inspect the underlying HPA** (KEDA creates one):
   ```bash
   kubectl -n capital-markets get hpa
   kubectl -n capital-markets describe hpa keda-hpa-anomaly-detector
   ```
   If the HPA shows `ScalingActive=False` with a reason like
   `FailedGetExternalMetric`, KEDA can't see the lag metric.

3. **KEDA operator logs:**
   ```bash
   kubectl -n keda logs deploy/keda-operator --tail=300
   kubectl -n keda logs deploy/keda-metrics-apiserver --tail=300
   ```

## Common causes

### A. KEDA cannot reach Kafka

KEDA metrics-apiserver needs to query the Kafka admin API to compute lag. If
NetworkPolicy, DNS, or AAD token issues block it, scaling stops.

**Test:**
```bash
kubectl -n keda exec deploy/keda-operator -- \
  nslookup kafka-cluster-kafka-bootstrap.kafka
```

**Mitigation:** restore connectivity. KEDA picks up automatically on the next
`pollingInterval` tick.

### B. KEDA operator or metrics-apiserver is unhealthy

Check pod readiness in the `keda` namespace. A common failure is the
metrics-apiserver pod evicted under node pressure and not being rescheduled
because its PDB is at minAvailable.

**Mitigation:** delete the unhealthy pod; it'll be rescheduled. If the issue
recurs, look at node-level resource pressure.

### C. ScaledObject misconfigured

Someone changed `lagThreshold` to a value that effectively never triggers,
or set `minReplicaCount = maxReplicaCount` (which makes KEDA a no-op).

**Mitigation:** revert via `git revert` of the offending commit; reapply.

### D. We've hit `maxReplicaCount`

KEDA is correctly scaling but cannot go further. This is RB-001 Branch A,
not strictly a KEDA failure. The fix is to raise `maxReplicaCount`
(after first confirming the topic has enough partitions to host that many
consumers — `maxReplicaCount > partitions` is wasted because the extra pods
will just be idle).

## Emergency manual scaling

If you cannot recover KEDA quickly and lag is causing customer-visible
impact, manually scale and document it:

```bash
kubectl scale -n capital-markets deploy/anomaly-detector --replicas=12
```

KEDA, when restored, will reconcile back to its desired replica count. **Do
not** delete the ScaledObject — that loses the autoscaling target, and you'll
forget to put it back.

## Recovery confirmation

- ScaledObject `Active=True` again.
- HPA `ScalingActive=True`.
- Replica count is responding to lag changes (verify by watching the dashboard
  for 10 minutes).

## After the incident

KEDA itself is the meta-control system; a KEDA outage is something to
postmortem because:

- The pipeline becomes brittle without it.
- We may need to add monitoring on KEDA's own health (operator pod uptime,
  metrics-apiserver error rate) — currently this is implicit, via the lag
  monitor firing while replicas stay flat.
