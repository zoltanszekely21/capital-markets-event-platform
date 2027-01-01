# Alerting Policy

## Severity levels

| Severity | Definition | Response time | Routing |
|----------|------------|---------------|---------|
| **SEV-1** | Customer-facing outage or compliance-relevant data loss / corruption | 5 min ack, 15 min response | PagerDuty (page) + Slack `#capital-markets-incidents` |
| **SEV-2** | Degraded service but not outage; or significant risk of SEV-1 if untreated | 15 min ack, 1 hr response | PagerDuty (page) + Slack |
| **SEV-3** | Operational issue, no customer impact, can wait for working hours | Next working day | Slack only |
| **SEV-4** | Informational, awareness only | n/a | Slack only |

## Monitor → severity mapping

| Monitor | Severity | Rationale |
|---------|---------|-----------|
| `surveillance-api 5xx rate > 1%` | SEV-2 → SEV-1 if sustained 30m | Read-side outage; compliance can still query Postgres directly |
| `surveillance-api p95 > 500ms` | SEV-3 | Quality degradation; rarely customer-blocking |
| `Kafka consumer lag > 5000 (anomaly-detector)` | SEV-2 → SEV-1 if e2e SLO breached | Pipeline backing up; alerts will be late |
| `DLQ depth > 100` | SEV-2 | Real anomalies are not being dispatched; compliance will notice |
| `Pod CrashLoopBackOff` | SEV-3 normally, SEV-2 if 2 of 4 services | One pod cycling is usually a release fault; multiple is a platform fault |
| `AKS node NotReady` | SEV-3 unless >1 node | Single-node loss is auto-remediated by VMSS |
| `Postgres connections > 80%` | SEV-2 | Read- and write-side imminent |
| `Redis evictions sustained` | SEV-3 | Surveillance reads will hit Postgres harder; not page-worthy at first sign |

## What we explicitly do NOT alert on

- Container CPU > X%: noisy, rarely indicates a real problem.
- Pod restart count > 0: a single restart on rollout is normal.
- Kafka offsets without lag context: the absolute offset number is meaningless;
  *lag* is what matters.
- Single 5xx response: 5xx rate is the right signal.

## Alert content requirements

Every monitor must include:

1. A short clear title (`[capital-markets] <subject>`).
2. The current value and threshold.
3. A link to the relevant runbook.
4. Routing tags (`@pagerduty-capital-markets`, `@slack-capital-markets-alerts`).
5. `evaluation_delay` set for monitors against metrics that lag (most APM
   metrics — we use 60s).

Alerts that wake humans up without a runbook are a defect against this policy
and should be fixed before being merged.
