# Identity & Access

## Identity model

Every workload that needs to talk to an Azure managed service has its **own
User-Assigned Managed Identity**. Identities are federated to the AKS OIDC
issuer and assumed by pods via Workload Identity.

| Workload | Managed Identity | Federated subject | Azure RBAC |
|----------|------------------|--------------------|------------|
| `market-data-ingestor` | `mi-market-data-ingestor` | `system:serviceaccount:capital-markets:market-data-ingestor` | (none — only Kafka) |
| `anomaly-detector` | `mi-anomaly-detector` | `system:serviceaccount:capital-markets:anomaly-detector` | (none — only Kafka) |
| `surveillance-api` | `mi-surveillance-api` | `system:serviceaccount:capital-markets:surveillance-api` | Key Vault Secrets User (postgres-dsn, redis-url) |
| `alert-dispatcher` | `mi-alert-dispatcher` | `system:serviceaccount:capital-markets:alert-dispatcher` | Key Vault Secrets User (postgres-dsn, alert-webhook-url) |

The AKS **kubelet identity** is what pulls images from ACR — it gets the
`AcrPull` role on the ACR resource (see `infra/terraform/modules/acr`).

## Human access

Cluster access is via Azure RBAC for Kubernetes. **Local accounts are
disabled** on every cluster (`local_account_disabled = true` in the AKS
module). The only way in is via Entra ID group membership.

| Group | Role | Environments |
|-------|------|--------------|
| `platform-eng-cluster-admin` | Azure Kubernetes Service Cluster Admin Role | dev, uat (auto), prod (audited) |
| `platform-eng-developer` | Custom: read everything, exec into pods, port-forward | dev, uat |
| `surveillance-analyst` | Azure Kubernetes Service Cluster User (read-only) | uat, prod |
| `on-call-prod` | Azure Kubernetes Service Cluster Admin Role | prod (JIT, 4h max) |

Production cluster-admin is **time-bounded** via PIM (Privileged Identity
Management) elevation. The "always-on" prod admin group is empty.

## CI/CD identity

GitHub Actions to Azure is via **OIDC federation only**. There are no
long-lived service principal secrets in GitHub.

| Workflow | Federated identity | Permissions |
|----------|---------------------|-------------|
| `container-build.yml` | `gh-actions-ci` MI | `AcrPush` on ACR |
| `terraform.yml` (plan) | `gh-actions-tf-plan` MI | Reader on env RG |
| `terraform.yml` (apply) | `gh-actions-tf-apply-<env>` MI | Owner on the **single env RG** (one per environment, never cross-env) |
| `deploy.yml` | `gh-actions-deploy-<env>` MI | AKS Cluster User on env cluster; AcrPull |

Apply identities for `prod` require a GitHub Environment review (named
approvers, optional wait timer) before the federated token is issued.
