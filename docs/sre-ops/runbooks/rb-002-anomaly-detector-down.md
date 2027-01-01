# RB-002: anomaly-detector down (or crashlooping)

**Triggered by:** Monitor `[capital-markets] pod in CrashLoopBackOff` for
`anomaly-detector`, or sustained absence of `scored` events.
**Severity:** SEV-2 (no anomalies will be detected until recovered)
**Service(s) affected:** `anomaly-detector` → downstream pipeline halted

## What it means

Either all `anomaly-detector` pods are crashing on startup, or they are
running but not processing. Detection has stopped. `trades.raw` is filling
up; lag will trigger RB-001 in parallel.

## First 5 minutes

1. **Get the pod state:**
   ```bash
   kubectl -n capital-markets get pods -l app.kubernetes.io/name=anomaly-detector
   kubectl -n capital-markets describe pod -l app.kubernetes.io/name=anomaly-detector | tail -50
   ```

2. **Look at the most recent logs (including previous container if it died):**
   ```bash
   kubectl -n capital-markets logs -l app.kubernetes.io/name=anomaly-detector --tail=200
   kubectl -n capital-markets logs -l app.kubernetes.io/name=anomaly-detector --previous --tail=200
   ```

3. **Check what changed in the last hour:**
   - Datadog → Events → filter by `service:anomaly-detector` → look for
     deploy events.
   - Or: `helm history anomaly-detector -n capital-markets`

## Common causes

### A. Bad release

A recent Helm upgrade introduced a bug or a broken image. Logs typically show
a Python traceback near startup, or a `ImagePullBackOff` if the tag doesn't
exist.

**Mitigation:** roll back.
```bash
helm rollback anomaly-detector -n capital-markets
kubectl -n capital-markets rollout status deploy/anomaly-detector
```

Then investigate the cause on a branch — do not redeploy "fixed" until tested.

### B. Kafka unreachable

Logs show `aiokafka.errors.KafkaConnectionError` or similar.

- Is the bootstrap service reachable from the pod?
  ```bash
  kubectl -n capital-markets run dbg --rm -i --restart=Never --image=busybox -- \
    nslookup kafka-cluster-kafka-bootstrap.kafka
  ```
- Has a NetworkPolicy regressed? `kubectl -n capital-markets get netpol`
- Is Strimzi healthy? `kubectl -n kafka get kafka,kafkanodepool`

**Mitigation:** Fix the connectivity issue (typically a NetworkPolicy drift
or a Kafka broker rolling). The detector self-recovers once Kafka is reachable.

### C. Postgres / Key Vault dependency hard-down

Not applicable to `anomaly-detector` (it doesn't talk to Postgres), but if
this runbook is being applied to `alert-dispatcher`: check the
SecretProviderClass mounted secrets.

```bash
kubectl -n capital-markets exec deploy/alert-dispatcher -- \
  ls /mnt/secrets-store
```

If the directory is empty or stale, the CSI mount failed — check the pod's
Workload Identity binding and the Key Vault role assignment.

### D. OOMKilled

`kubectl describe pod` shows `Reason: OOMKilled`. This usually points to one
of:

- The in-memory dedupe cache growing too large because of a runaway
  `DEDUPE_CACHE_SIZE` env override.
- A pathological number of unique instruments (one entry per instrument in
  the stats dict).

**Mitigation:** bump `resources.limits.memory` in chart values, redeploy.
Add a follow-up to cap the stats dict size.

## Recovery confirmation

- All pods `Running` and `Ready`.
- Logs show recent `Batch processed` events.
- Consumer lag on `trades.raw` is draining.
- Datadog "Capital Markets - Overview" shows anomaly rate is non-zero
  (assuming there is real traffic).

## After the incident

- If the cause was a bad release, the postmortem should call out the
  pre-merge gate that should have caught it (a unit test, an integration
  test, a staging soak).
- If the cause was Kafka connectivity, check whether the alert correctly
  pointed at the right runbook — it might be that this runbook should have
  been RB-001 instead.
