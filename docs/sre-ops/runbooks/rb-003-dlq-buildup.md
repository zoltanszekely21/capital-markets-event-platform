# RB-003: DLQ buildup (`trades.anomalous.dlq`)

**Triggered by:** Monitor `[capital-markets] DLQ depth growing (trades.anomalous.dlq)`
**Severity:** SEV-2 (real anomalies are not being dispatched to operators)
**Service(s) affected:** `alert-dispatcher` → external alert sink

## What it means

Events are arriving on `trades.anomalous.dlq` faster than they're being
cleared. This means `alert-dispatcher` is unable to deliver anomalies and is
falling back to the DLQ path. Anomalies are still being persisted to Postgres
(so `surveillance-api` queries are fine), but the **external alert sink is
not seeing them**.

Three primary causes:

1. The alert sink is hard-down or rate-limiting hard (`dlq_reason: circuit_open`
   or `retries_exhausted`).
2. The alert sink is rejecting messages permanently (`dlq_reason: permanent:...`).
3. A bad detector release is generating malformed events that fail to dispatch.

## First 5 minutes

1. **Look at the DLQ reason breakdown.** From an alert-dispatcher pod log
   query in Datadog Logs:
   ```
   service:alert-dispatcher event:alert.dlq
   ```
   Group by `reason`. The dominant reason determines the branch below.

2. **Confirm dispatcher health:**
   ```bash
   kubectl -n capital-markets get pods -l app.kubernetes.io/name=alert-dispatcher
   ```
   Pods should be `Running`; if they are CrashLooping, see RB-002.

3. **Confirm circuit state:**
   Search Datadog Logs for `event:alert.sink.skip` (dev only) or breaker
   events. The DD dashboard "Event Pipeline Health" has a chart
   `dispatched / DLQed / breaker-open` for this.

## Branch A: `circuit_open` dominates

The pybreaker has tripped — 5 consecutive failures to the external sink.
This is the *correct* behaviour; the platform is protecting itself.

- Verify the sink is genuinely degraded (try the sink URL from a known-good
  client, or check the sink owner's status page).
- Reach out to the sink owner team. The breaker will half-open after
  `BREAKER_RESET_TIMEOUT_S=30` and self-recover when the sink does.
- **Do not** code around the breaker; do not bump `BREAKER_FAIL_MAX` to a
  much higher value to "make the symptom go away". That just stalls the
  pipeline harder when the sink comes back.

## Branch B: `retries_exhausted` dominates

Sink is intermittently slow / rate-limiting but not enough to fully trip the
breaker. Each event burns its 4 retry attempts and falls into DLQ.

- Check sink p99 latency on the dispatcher side (Datadog APM trace for
  `alert-dispatcher`). If consistently above `ALERT_HTTP_TIMEOUT_S=3.0`,
  the sink is the bottleneck.
- If the sink owner confirms a planned slowdown, consider temporarily
  raising `RETRY_MAX_WAIT_S` so retries are spread out more.
- Document any tuning change here so the next person on-call knows what
  was changed and why.

## Branch C: `permanent:*` dominates

The sink is returning 4xx (typically 400 or 401). This is either:

- An auth/config drift (the webhook URL or auth header changed).
- A schema change at the sink (a required field is now missing or
  malformed in our payload).

**Mitigation:**

1. Check the actual response body in DD Logs — pybreaker's `PermanentSinkError`
   captures the first 200 chars of the response.
2. If auth: rotate the relevant secret via `infra/scripts/rotate-secrets.sh`
   prod alert-webhook-url '<new value>'`. This triggers a rolling restart
   of the dispatcher.
3. If schema: this is a code change. Fast-fix in a branch, deploy through
   the normal pipeline (do not hot-patch prod).

## Branch D: `unexpected:*` dominates

A real bug in the dispatcher. Capture a stack trace from the logs, roll back
to the previous release (`helm rollback alert-dispatcher`), and open a
high-priority issue.

## Reprocessing the DLQ

Once the underlying cause is fixed, anomalies sitting in the DLQ still need
to be dispatched. Reprocessing tool is a small consumer that reads
`trades.anomalous.dlq` and produces back to `trades.anomalous`. It is not
included in the platform repo for safety reasons (it can amplify a bad
release). When required, operate manually:

```bash
# from a temporary debug pod (with kafka client tools), run a console consumer
# on the DLQ and pipe to a console producer on the main topic. Confirm the
# event count matches before / after.
```

**Always reprocess by hand and in small batches** — never blanket-reprocess
the DLQ without confirming the cause is gone, or you will instantly refill it.

## Recovery confirmation

- DLQ depth dashboard widget is flat or decreasing.
- Dispatched / DLQ rate ratio is back to normal (typically > 99:1).
- Sink owner confirms healthy (where applicable).

## After the incident

- If the cause was sink degradation, document in the postmortem whether our
  retry+breaker tuning was appropriate.
- If the cause was a deploy, see the canary discipline from postmortem
  `2026-05-XX-dlq-flood-detector-bug`.
