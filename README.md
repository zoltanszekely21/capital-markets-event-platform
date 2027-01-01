# Capital Markets Event Processing Platform (Azure / AKS)

A production-shaped reference platform that simulates **real-time trade surveillance and anomaly detection** on **Azure**, designed to demonstrate end-to-end **DevOps + platform engineering ownership** on an **event-driven, high-throughput data plane**: self-managed Kafka on AKS, autoscaling consumers (KEDA), ML-in-the-loop, retry/DLQ/circuit-breaker patterns, Datadog observability, GitHub Actions CI/CD with security gates.

> **Sibling project to** *[Primary Markets DevOps Platform](https://github.com/zoltanszekely21/primary-markets-devops-platform)* (AWS/EKS).
> Where the Primary Markets platform focuses on **release engineering, lifecycle, and compliance**, this one focuses on **runtime: streaming throughput, latency, backpressure, and autoscaling under load**.

---

## Goals

- Build a low-latency event pipeline simulating trade surveillance on **AKS** (self-managed Kafka via Strimzi)
- Run a **Python/FastAPI** ingestor + a Python anomaly-detection consumer (statistical model) + a query API + an alert dispatcher
- Demonstrate **event-driven reliability patterns**: DLQ, exponential-backoff retries, circuit breakers, idempotent consumers
- Autoscale consumers on **Kafka lag** with **KEDA** (and CPU/memory with HPA where appropriate)
- Operationalize with **Datadog**: APM, metrics, logs, monitors, dashboards, SLOs, Kafka lag burn-rate alerts
- Provide L2-ready operational artifacts: runbooks, alerting policy, on-call model, two completed postmortems
- Enforce **Azure-native security**: Workload Identity, Key Vault CSI, Azure RBAC, default-deny NetworkPolicies, OPA Gatekeeper

---

## Architecture

The platform simulates a real-time trade surveillance pipeline:

```
External feed (simulated)
        │
        ▼
  market-data-ingestor  ──►  Kafka topic: trades.raw
   (FastAPI, REST in)              │
                                   ▼
                          anomaly-detector
                          (KEDA-scaled consumer)
                          ├──► trades.scored
                          └──► trades.anomalous  ──► alert-dispatcher
                                                    (DLQ + retries + breaker)
                                                            │
                                                            ▼
                                                   external alert sinks
                                                   (Slack / PagerDuty stub)

                          ┌──── surveillance-api (FastAPI, REST out) ────┐
                          │   reads anomalies from Postgres              │
                          │   Redis cache for hot queries                │
                          └──────────────────────────────────────────────┘
```

### Components

| Component | Technology | Purpose |
|-----------|-----------|---------|
| `market-data-ingestor` | FastAPI (Python) | Accepts/synthesizes trade events, publishes to Kafka with schema validation |
| `anomaly-detector` | Python consumer | Streaming anomaly detection (rolling-window Z-score + EWMA), publishes scored + flagged events |
| `surveillance-api` | FastAPI (Python) | Query API for analysts; Redis-cached, Postgres-backed |
| `alert-dispatcher` | Python consumer | Dispatches anomaly alerts with retry/DLQ/circuit-breaker patterns |
| `Kafka` | Strimzi 0.40 on AKS | Self-managed (3 brokers, 3 ZK replicas in dev; KRaft in uat/prod), TLS in-cluster |
| `AKS` | Azure Kubernetes Service 1.29 | Multi-zone, Workload Identity, Azure CNI Overlay, Calico NetworkPolicies |
| `Azure Database for PostgreSQL` | Flexible Server 15 | Anomaly store, private endpoint, AAD auth |
| `Azure Cache for Redis` | Standard tier | Hot-query cache for surveillance-api |
| `Azure Key Vault` | Vault + CSI driver | Secrets injected via Secrets Store CSI + Workload Identity |
| `ACR` | Azure Container Registry | Premium tier, content trust, scan on push |
| `Datadog` | Datadog Agent (Helm) | APM, metrics, logs, Kafka lag monitors, dashboards, SLOs |

### Why these choices (see ADRs)

- **Strimzi (self-managed Kafka) over Azure Event Hubs Kafka surface** → control over retention, broker config, ACLs; portable to other clouds. ([ADR-0001](docs/architecture/adr/0001-kafka-self-managed-vs-event-hubs.md))
- **KEDA for consumer scaling** → Kafka lag is the right scaling signal; HPA-on-CPU underscales for I/O-bound consumers. ([ADR-0002](docs/architecture/adr/0002-keda-for-kafka-autoscaling.md))
- **Workload Identity over older Pod Identity** → no MSI proxy daemon, no IMDS spoofing surface. ([ADR-0003](docs/architecture/adr/0003-workload-identity-vs-pod-identity.md))
- **Datadog over self-hosted Prom/Grafana/Jaeger** → single pane (APM + metrics + logs), one less platform to run on-call. ([ADR-0004](docs/architecture/adr/0004-observability-datadog.md))
- **Rolling-window Z-score + EWMA** for detection → interpretable, no model artifact to govern, easy to A/B with future ML. ([ADR-0005](docs/architecture/adr/0005-anomaly-detection-approach.md))

### Infrastructure layout

```
Azure (West Europe)
├── VNet (10.x.0.0/16)
│   ├── snet-aks-nodes      → AKS node pools
│   ├── snet-pe             → Private endpoints (Postgres, Redis, Key Vault, ACR)
│   └── snet-pods           → AKS pod CIDR (Azure CNI Overlay)
├── AKS (1.29)
│   ├── System node pool    (3 × Standard_D4s_v5, zone-redundant)
│   ├── User node pool      (3..12 × Standard_D8s_v5, KEDA-driven)
│   ├── Workload Identity (OIDC), Azure RBAC, Calico, Defender for Containers
│   └── Add-ons: Secrets Store CSI, Azure Monitor for containers (diagnostic only)
├── Strimzi operator        (Helm) → KafkaCluster CR (3 brokers, KRaft in uat/prod)
├── Azure DB for PostgreSQL Flexible Server (private, zone-redundant in prod)
├── Azure Cache for Redis   (private endpoint)
├── Azure Key Vault         (RBAC mode, private endpoint, soft-delete + purge protection)
├── ACR Premium             (content trust, scan-on-push, private endpoint)
└── Remote state: Azure Storage Account + blob container w/ state locking
```

---

## Repository layout

```
├── charts/                              # Helm charts for each service
│   ├── market-data-ingestor/
│   ├── anomaly-detector/
│   ├── surveillance-api/
│   └── alert-dispatcher/
├── docs/
│   ├── architecture/
│   │   ├── overview.md
│   │   ├── event-flow.md
│   │   └── adr/                         # 5 ADRs
│   ├── security/
│   │   ├── threat-model.md              # STRIDE incl. Kafka/event-pipe risks
│   │   ├── identity-and-access.md       # Workload Identity inventory
│   │   ├── secrets-strategy.md          # CSI + Key Vault rotation
│   │   └── network-policies.md          # Calico policy design
│   └── sre-ops/
│       ├── alerting-policy.md
│       ├── oncall-rotation.md
│       ├── slo-sla.md
│       ├── runbooks/                    # RB-001..RB-005
│       └── incident-postmortems/        # 2 completed postmortems
├── infra/
│   ├── scripts/
│   └── terraform/
│       ├── versions.tf
│       ├── global/remote-state/         # Bootstrap storage account
│       ├── modules/                     # networking, aks, acr, postgres, redis, keyvault, monitoring
│       └── envs/                        # dev / uat / prod
├── pipelines/
│   └── github-actions/
│       ├── ci.yml                       # Lint, unit tests, SonarQube
│       ├── security-scans.yml           # Trivy, Checkov, Gitleaks
│       ├── container-build.yml          # Build + push to ACR (OIDC)
│       ├── terraform.yml                # fmt/validate/plan/gated apply
│       └── deploy.yml                   # Helm deploy per env, smoke test
├── platform/
│   ├── k8s/
│   │   ├── namespaces/                  # ns + ResourceQuota + LimitRange
│   │   ├── kafka/                       # Strimzi Kafka + KafkaTopic CRs (incl. DLQ)
│   │   ├── keda/                        # ScaledObjects per consumer (Kafka lag trigger)
│   │   ├── network-policies/            # Default-deny + targeted allows
│   │   ├── pdb/                         # PodDisruptionBudgets
│   │   └── rbac/                        # Workload Identity ServiceAccounts
│   ├── observability/datadog/
│   │   ├── helm-values/                 # Agent values per env
│   │   ├── monitors/                    # 8 monitors incl. Kafka lag, DLQ depth
│   │   ├── dashboards/                  # 3 dashboards
│   │   ├── slo/                         # 2 SLOs (availability, end-to-end latency)
│   │   └── synthetic/
│   └── security/opa-gatekeeper/         # Constraint templates + Constraints
└── services/
    ├── market-data-ingestor/
    ├── anomaly-detector/
    ├── surveillance-api/
    └── alert-dispatcher/
```

---

## Environments

| Env | AKS user pool | Postgres | Redis | Kafka | Endpoints |
|-----|----------------|----------|-------|-------|-----------|
| `dev` | 1..3 × D4s_v5 | B_Standard_B1ms, no HA | Basic C0 | 3 brokers, 1 replica, ZK | public APIs OK |
| `uat` | 2..6 × D8s_v5 | GP_Standard_D2s_v3, ZRS | Standard C1 | 3 brokers, KRaft, RF=3 | public APIs, gated apply |
| `prod` | 3..12 × D8s_v5 | GP_Standard_D4s_v3, zone-redundant HA | Premium P1 | 3 brokers, KRaft, RF=3, min.insync=2 | **private APIs only** |

---

## Quick start

### 1. Bootstrap remote state (first time only)
```bash
cd infra/terraform/global/remote-state
terraform init && terraform apply
# Note the storage account + container names → put them in envs/*/backend.tf
```

### 2. Deploy dev infrastructure
```bash
cp infra/terraform/envs/dev/terraform.tfvars.example infra/terraform/envs/dev/terraform.tfvars
# fill in subscription_id and pg_admin_password
cd infra/terraform/envs/dev && terraform init && terraform apply
```

### 3. kubectl + Strimzi + KEDA
```bash
./infra/scripts/aks-kubeconfig.sh dev
helm repo add strimzi https://strimzi.io/charts/ && helm repo add kedacore https://kedacore.github.io/charts && helm repo update
helm upgrade --install strimzi strimzi/strimzi-kafka-operator -n kafka --create-namespace --version 0.40.0
helm upgrade --install keda kedacore/keda -n keda --create-namespace --version 2.13.2
kubectl apply -f platform/k8s/kafka/
kubectl apply -f platform/k8s/keda/
```

### 4. Datadog agent
```bash
export DD_API_KEY=<key>
helm upgrade --install datadog datadog/datadog -n datadog --create-namespace \
  --values platform/observability/datadog/helm-values/dev.yaml \
  --set datadog.apiKey=$DD_API_KEY
```

### 5. Deploy services
```bash
for svc in market-data-ingestor anomaly-detector surveillance-api alert-dispatcher; do
  helm upgrade --install $svc charts/$svc -n capital-markets --create-namespace
done
```

### 6. Apply Datadog monitors
```bash
export DD_API_KEY=<key> DD_APP_KEY=<app-key>
./infra/scripts/datadog-apply-monitors.sh dev
```

---

## CI/CD (GitHub Actions)

```
ci.yml                ──► lint, pytest, SonarQube                    (every PR)
security-scans.yml    ──► Checkov, Trivy, Gitleaks                   (every PR)
container-build.yml   ──► docker buildx, OIDC login to ACR, push     (on main)
terraform.yml         ──► fmt/validate/plan; manual approval apply   (per env)
deploy.yml            ──► Helm upgrade per env, smoke test           (after build)
```

- OIDC federation to Azure — **no long-lived service principal secrets in GitHub**
- Environment protection rules for `uat`/`prod` (required reviewers, wait timers)
- Slack notifications on failure; deployment status published to Datadog events

---

## Observability (Datadog)

| Artifact | Count | Notes |
|----------|-------|-------|
| Monitors | 8 | API p95 latency, 5xx rate, pod crashloop, node NotReady, **Kafka consumer lag**, **DLQ depth**, Postgres connections, Redis evictions |
| Dashboards | 3 | Capital Markets overview, event-pipeline health, infrastructure |
| SLOs | 2 | Surveillance API availability 99.9%; ingest→alert end-to-end p95 < 2s |
| Synthetic tests | 1 | Surveillance API health from West Europe + North Europe |

All monitors include: runbook link, triage steps, PagerDuty + Slack routing.

---

## Reliability patterns

| Pattern | Where it lives |
|---------|---------------|
| **Kafka lag-based autoscaling** | `platform/k8s/keda/` — ScaledObject targeting `kafka` trigger |
| **Dead-letter queues** | `platform/k8s/kafka/topics.yaml` — `*.dlq` topics; consumers `services/alert-dispatcher/app.py` |
| **Exponential-backoff retries** | `services/alert-dispatcher/app.py` (tenacity) |
| **Circuit breaker** | `services/alert-dispatcher/app.py` (pybreaker on alert sink) |
| **Idempotent consumers** | `services/anomaly-detector/app.py` — keyed by event id, last-write-wins per partition |
| **PodDisruptionBudgets** | `platform/k8s/pdb/` |
| **Multi-zone AKS** | `infra/terraform/modules/aks` — zones [1,2,3] |

---

## Security

| Control | Implementation |
|---------|----------------|
| Identity | Workload Identity (OIDC), one User-Assigned Managed Identity per service |
| Secrets | Azure Key Vault + Secrets Store CSI driver (no K8s `Secret` objects with sensitive values) |
| Cluster auth | Azure RBAC (Kubernetes), no local accounts |
| Encryption | CMK for ACR; TDE for Postgres; at-rest encryption for all PVs (Azure-managed key in dev, CMK in prod) |
| Network | Default-deny NetworkPolicy + targeted allows; private endpoints for Postgres/Redis/Key Vault/ACR |
| Container | Non-root (UID 10001), readOnlyRootFilesystem, drop ALL capabilities, distroless-style runtime |
| Admission | OPA Gatekeeper constraints: require labels, require non-root, deny `:latest`, deny `hostNetwork`/`hostPID` |
| CI gates | Gitleaks (secrets), Checkov (IaC), Trivy (images), SonarQube (SAST + coverage gate) |
| Audit | AKS diagnostic logs to Log Analytics + immutable container in Storage (legal-hold style) |

---

## SRE / operational readiness

| Artifact | Location |
|----------|----------|
| Runbooks | `docs/sre-ops/runbooks/` (RB-001..RB-005) |
| Alerting policy | `docs/sre-ops/alerting-policy.md` |
| On-call model | `docs/sre-ops/oncall-rotation.md` |
| SLO/SLA | `docs/sre-ops/slo-sla.md` |
| Postmortems | `docs/sre-ops/incident-postmortems/` (2 completed) |
| Secret rotation | `infra/scripts/rotate-secrets.sh` |

---

## Architecture Decision Records

| ADR | Decision |
|-----|----------|
| [0001](docs/architecture/adr/0001-kafka-self-managed-vs-event-hubs.md) | Self-managed Kafka (Strimzi) over Azure Event Hubs Kafka surface |
| [0002](docs/architecture/adr/0002-keda-for-kafka-autoscaling.md) | KEDA for consumer autoscaling on Kafka lag |
| [0003](docs/architecture/adr/0003-workload-identity-vs-pod-identity.md) | Workload Identity over AAD Pod Identity |
| [0004](docs/architecture/adr/0004-observability-datadog.md) | Datadog over Prometheus/Grafana/Jaeger |
| [0005](docs/architecture/adr/0005-anomaly-detection-approach.md) | Rolling-window Z-score + EWMA over heavier ML for detection v1 |

---

## What this project demonstrates

For interviewers, this repo is intended as a discussion artifact about:

1. **Event-driven design** — partitioning strategy, idempotency, DLQ semantics, ordering guarantees
2. **Autoscaling beyond CPU** — KEDA lag-driven scaling, why CPU/HPA is the wrong signal for I/O-bound consumers
3. **Operational maturity on a streaming platform** — what you actually page on (lag, DLQ depth, end-to-end latency), not just `5xx`
4. **Azure-native security** — Workload Identity, Key Vault CSI, private endpoints, RBAC at cluster and data-plane level
5. **CI/CD without long-lived credentials** — OIDC federation end-to-end
