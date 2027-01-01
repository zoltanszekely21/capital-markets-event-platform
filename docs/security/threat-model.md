# Threat Model

STRIDE-based threat model for the Capital Markets Event Processing Platform.
Scope is the platform itself; external trading systems, identity providers
(Entra ID), and Datadog are treated as trust-boundary peers, not as
in-scope assets.

## Trust boundaries

```
┌─ Internet ─────────────────────────────────────────┐
│                                                    │
│   trader / API client ──> [TB1] ──> Ingress / WAF  │
│                                                    │
└────────────────────────────────────────────────────┘
       │
       ▼
┌─ AKS cluster (capital-markets ns) ─────────────────┐
│                                                    │
│  market-data-ingestor    surveillance-api          │
│        │                       ▲                   │
│        ▼                       │                   │
│      [TB2] Kafka (kafka ns)    │                   │
│        │                       │                   │
│        ▼                       │                   │
│  anomaly-detector ─> alert-dispatcher ─┐           │
│                              │         │           │
│                              ▼         │           │
│                            [TB3]       │           │
└─────────────────────────────│──────────│───────────┘
                              │          │
                              ▼          ▼
                       external sink   Postgres / Redis / Key Vault
                                        (private endpoints, [TB4])
```

## Asset inventory

| Asset | Sensitivity | Owner |
|-------|-------------|-------|
| Trade events in flight | Medium-high (MNPI possible) | Platform |
| Anomaly records in Postgres | High (informs compliance) | Surveillance |
| Datadog API key | High | Platform |
| Kafka cluster certs | High | Platform |
| AKS cluster admin credentials | Critical | Platform |
| Audit log container in Azure Storage | High (immutable, regulator-relevant) | Platform |

## Threats by category

### Spoofing

| # | Threat | Mitigation |
|---|--------|------------|
| S1 | Attacker submits fabricated trades via `/trades` | Ingress gateway in front (out of scope) provides client-cert mTLS; internally, ingestor itself does not authenticate clients in v1 (acknowledged gap, documented in `identity-and-access.md`) |
| S2 | Pod assumes another pod's identity | Workload Identity binds a federated credential to one specific `namespace:serviceaccount`; pods cannot mount arbitrary service accounts |
| S3 | A workload reaches Postgres with stolen creds | AAD auth on Postgres + private endpoint + NetworkPolicy egress restricted by namespace + IP range |

### Tampering

| # | Threat | Mitigation |
|---|--------|------------|
| T1 | Tampering with Kafka messages at rest | Kafka uses TLS in-cluster; brokers run on encrypted PVs |
| T2 | Tampering with container images | ACR Premium with content trust + scan-on-push; Trivy gate in CI; OPA constraint denies `:latest` |
| T3 | Tampering with Terraform state | tfstate storage account has `shared_access_key_enabled=false` → AAD-only; blob versioning + soft delete enabled |
| T4 | Tampering with audit logs | Storage account container has an immutability policy; in prod the policy is `locked=true` (legal-hold semantics) |

### Repudiation

| # | Threat | Mitigation |
|---|--------|------------|
| R1 | "Who deployed this?" cannot be answered | GitHub Actions deploys use OIDC federation; deploy events are published to Datadog with the actor metadata |
| R2 | Operator action on prod cluster not traceable | AKS local accounts disabled; access is via AAD; kube-audit logs flow to Log Analytics with 90d retention |

### Information disclosure

| # | Threat | Mitigation |
|---|--------|------------|
| I1 | Secrets in environment variables of pod manifests | All secrets come from Key Vault via Secrets Store CSI; manifests reference secret names only |
| I2 | Secrets exposed in logs | Structured JSON logging never logs raw env vars; `requests.txt` doesn't include any libs known for logging credentials |
| I3 | Trade payloads exposed in APM | Datadog APM does not capture request bodies by default; we leave it that way |
| I4 | Datadog API key in git | `.gitignore` excludes `.tfvars`; gitleaks scans every PR |
| I5 | Postgres exposed to public internet | `public_network_access_enabled=false` in `module.postgres`; AAD auth enforced; SSL `require_secure_transport=ON` |

### Denial of service

| # | Threat | Mitigation |
|---|--------|------------|
| D1 | Burst of `/trades` requests overwhelms the ingestor | HPA scales ingestor to 10 replicas on CPU; LimitRange ensures no single pod can OOM the node |
| D2 | Burst of trades overwhelms the detector | KEDA scales detector to partition count; if upper bound is hit, lag alert fires and we choose between raising partitions and shedding load |
| D3 | A pod consumes the namespace's resources | `ResourceQuota` caps the namespace; per-pod `LimitRange` enforces sensible defaults |
| D4 | Slow alert sink stalls the entire pipeline | Circuit breaker opens after 5 consecutive failures, after which alerts route to DLQ — the detector and ingestor are unaffected |

### Elevation of privilege

| # | Threat | Mitigation |
|---|--------|------------|
| E1 | Compromised pod gains node-level access | `runAsNonRoot=true`, `allowPrivilegeEscalation=false`, drop `ALL` capabilities, `readOnlyRootFilesystem=true`, seccomp `RuntimeDefault`. Enforced by OPA Gatekeeper |
| E2 | Compromised service reaches an unrelated managed service | Workload Identity scopes per service; Key Vault RBAC role assignments are per-service; NetworkPolicy default-deny on egress |
| E3 | Compromised CI runner deploys to prod | GitHub Environments protection: required reviewers for `prod`; OIDC token scoped to a specific federated identity that only has rights on the prod resource group |

## Residual risks accepted

- **Insider with cluster-admin** can do anything. We mitigate via small,
  audited AAD group; the group is the named asset that requires periodic
  recertification.
- **Detector model drift** is not a security risk per se but is a correctness
  risk; covered by [ADR-0005](../architecture/adr/0005-anomaly-detection-approach.md).
- **No mTLS between application pods.** NetworkPolicy + same-VNet + namespace
  isolation is judged sufficient for v1. mTLS via a service mesh is a
  candidate for v2.
