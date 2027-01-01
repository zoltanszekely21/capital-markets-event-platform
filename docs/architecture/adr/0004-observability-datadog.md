# ADR-0004: Datadog over self-hosted Prometheus / Grafana / Loki / Tempo

**Status:** Accepted
**Date:** 2026-03

## Context

We need APM, metrics, logs, dashboards, and alerting. The two ends of the
spectrum:

1. **Self-hosted open-source stack:** Prometheus + Grafana + Loki + Tempo (or
   Jaeger) + Alertmanager. Many companies run this.
2. **Datadog:** single SaaS, one agent, one UI, one alerting model.

There are intermediates (Grafana Cloud, New Relic, Splunk Observability,
Azure Monitor + App Insights) but the choice is essentially "operate the
observability platform ourselves, or pay someone to operate it for us".

## Decision

Datadog. Azure Monitor / Log Analytics is used in parallel only for AKS
control-plane diagnostics (and immutable audit log retention), not for
application observability.

## Rationale

- **Single pane of glass.** Correlating an APM trace to its log lines to its
  host metrics is built-in. With the OSS stack you build that integration
  yourself with sidecars, label conventions, and Grafana plugins.
- **One agent.** The Datadog agent DaemonSet pulls cgroup metrics, scrapes
  Prometheus endpoints, tails container logs, and proxies APM traces. With
  the OSS stack we'd run prom-node-exporter + Loki Promtail + an OTel
  collector or a Jaeger agent.
- **Alert maturity.** Datadog's monitor types (composite, anomaly detection,
  forecast, outlier) cover cases that require custom recording rules and
  alertmanager templates in Prom.
- **On-call cost.** Running the OSS stack reliably is a half-FTE for the
  platform team that we'd rather spend on the actual platform.

The losing side has real virtues:

- **Cost.** Datadog gets expensive at scale — particularly custom metrics and
  high-cardinality APM. We accept this and apply hygiene (no metric tags
  with unbounded cardinality like `event_id`).
- **Vendor lock-in.** The query language, the dashboards, the alert
  definitions — all proprietary. We mitigate by storing all monitor and
  dashboard definitions as JSON in `platform/observability/datadog/` and
  applying them via API, which makes a future migration tedious but not
  intractable.
- **Data residency.** Important in EU finance. We use the `datadoghq.eu` site
  so logs and metrics stay in the EU.

## Consequences

- All monitors and dashboards are version-controlled JSON, not "set up by
  whoever was on call last quarter".
- Every Helm chart auto-injects DD APM env vars (`DD_AGENT_HOST`, `DD_ENV`,
  `DD_SERVICE`, `DD_VERSION`) and Datadog labels for the autodiscovery
  log pipeline. This standardisation is enforced by an OPA constraint
  (`pods-must-have-datadog-tags`).
- The `DD_API_KEY` is in Azure Key Vault and mounted via Secrets Store CSI.
- Custom application metrics (`capital_markets.anomaly.detected`,
  `capital_markets.alert.dispatched`, etc.) are emitted via DogStatsD over
  the agent's Unix socket.

## Revisit if

- Datadog spend exceeds the cost of two SREs to run the OSS stack
  (estimated threshold).
- Compliance requires log data to remain on-premises within a specific
  jurisdiction that doesn't have a Datadog region.
