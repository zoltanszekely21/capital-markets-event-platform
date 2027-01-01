# Secrets Strategy

## Where secrets live

**Azure Key Vault** is the single source of truth for all application secrets.
There are no plain-text secrets in:

- Pod manifests / Helm values (the env keys are templated, the values come
  from a mounted CSI volume).
- GitHub Actions repo/environment secrets (those hold only federated identity
  client IDs and infra metadata like resource group names).
- Terraform state (sensitive outputs are marked `sensitive=true`; the state
  backend is access-controlled with AAD-only auth).

## Injection path

```
Azure Key Vault ─(CSI driver, polling every 5m)─> tmpfs in pod ─> env vars
```

Mechanism: **Secrets Store CSI driver** with the Azure provider, configured
per service via a `SecretProviderClass`. Each SPC declares the specific
secret names that service is allowed to mount — no service has blanket
read on the vault.

The CSI driver authenticates to Key Vault using the pod's Workload Identity
(see [identity-and-access.md](identity-and-access.md)). The Key Vault is in
**RBAC mode** (not access-policy mode); each service identity gets
`Key Vault Secrets User` scoped to the vault.

Auto-rotation is enabled (`secret_rotation_interval = "5m"` on the AKS
`key_vault_secrets_provider` add-on). For deterministic rotation, see
[`infra/scripts/rotate-secrets.sh`](../../infra/scripts/rotate-secrets.sh)
which writes a new secret value and triggers a rolling restart of dependent
deployments.

## Rotation policy

| Secret | Cadence | Trigger |
|--------|---------|---------|
| Postgres admin password | 90 days | scheduled in cron + rotate-secrets.sh |
| Datadog API key | 365 days | rotation request from Datadog org admin |
| Alert webhook URL credential | 30 days | rotation request from downstream owner |
| TLS certs (ingress) | 60 days | Let's Encrypt via cert-manager (renews automatically at 30d remaining) |

All rotations are recorded in the audit log container; expired secrets are
**not** deleted from Key Vault — soft-delete (30d) + purge-protection (prod)
preserve a recovery window.

## What we don't do

- We do not mount secrets as Kubernetes `Secret` objects when the CSI driver
  can mount them directly. K8s `Secret` is base64, not encrypted at rest by
  default in all AKS configurations, and ends up in etcd snapshots.
- We do not check secrets into git (Gitleaks runs on every PR).
- We do not put secrets in container image layers (multi-stage Dockerfiles
  do not COPY tfvars or `.env` files).
