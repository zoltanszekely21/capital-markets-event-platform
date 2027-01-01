# SLOs / SLAs

## SLOs (internal)

| SLO | Target | Window | Definition |
|-----|--------|--------|------------|
| Surveillance API availability | 99.9% | 30 days rolling | `2xx + 3xx` / total responses |
| End-to-end ingest→alert latency | 95% < 2 s | 30 days rolling | Time from `/trades` 202 to `alert.dispatched` log line for that event |

### Error budget policy

For each SLO, the error budget is `(1 - target) × window`.

| SLO | Monthly error budget |
|-----|----------------------|
| API availability 99.9% | ~43.2 minutes |
| E2E latency 95% < 2s | ~5% of events allowed > 2s = "burn budget" |

**Budget burn rules:**

- If we burn > 25% of monthly budget in a single day → SEV-3 review.
- If we burn > 50% in a single week → freeze non-emergency deploys; root-cause
  must complete before feature work resumes.
- If we burn > 100% before month-end → all on-call work is dedicated to
  reliability until the next window starts.

These rules are enforced by the platform team and visible on the
"Capital Markets - Overview" dashboard.

## SLA (external, illustrative)

For consumers of `surveillance-api` (analyst tools, compliance batch jobs):

| Commitment | Target |
|------------|--------|
| Availability | 99.5% monthly |
| Read latency p99 | < 1 s |
| Notification of planned maintenance | 5 working days |

The SLA is intentionally looser than the SLO so we have headroom to absorb a
bad day without breaching contractual commitments.

## Out of scope of the SLO

Out of an abundance of caution we **do not** SLO the anomaly *quality*
(precision/recall). That is owned by the surveillance team, not the platform
team, and is reported separately on a monthly basis.
