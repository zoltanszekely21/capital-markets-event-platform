# ADR-0003: Workload Identity over AAD Pod Identity

**Status:** Accepted
**Date:** 2026-03

## Context

Pods on AKS need to authenticate to Azure resources — Key Vault for secrets,
ACR for image pulls (handled by kubelet identity), Postgres via AAD auth, and
in future a Service Bus or Storage account. Two mechanisms exist:

1. **AAD Pod Identity** (now deprecated): a `NodeManagedIdentity` and a `MIC`
   controller sit in the cluster and intercept calls to the IMDS endpoint
   (`169.254.169.254`), returning a token scoped to the pod's identity.
2. **Workload Identity** (current): AKS exposes an OIDC issuer; Azure AD trusts
   tokens signed by that issuer for federated identity. Pods receive a
   projected service account token; the Azure SDK exchanges it for an AAD
   token directly with `login.microsoftonline.com`.

## Decision

Workload Identity for all pod-to-Azure authentication. No AAD Pod Identity.

## Rationale

| Concern | AAD Pod Identity | Workload Identity |
|---------|------------------|-------------------|
| Supported by Microsoft | Deprecated | Yes, GA |
| Privileged daemon required (`mic`/`nmi`) | Yes | No |
| IMDS interception attack surface | Yes (a misbehaving sidecar can reach IMDS too) | No (no IMDS interception at all) |
| Cross-cluster portability | Azure-specific | OIDC federation — works for any K8s |
| Token caching | In `nmi` | In Azure SDK in-process |
| Latency | One extra hop through `nmi` | Direct |

The IMDS-interception concern is the operational driver: any pod on the same
node could, in principle, attempt the same IMDS call. Workload Identity has no
such cluster-wide interceptor.

## Implementation

- AKS cluster enabled with `oidc_issuer_enabled = true` and
  `workload_identity_enabled = true` (see `infra/terraform/modules/aks`).
- One **User-Assigned Managed Identity** per service.
- Federated credential on each MI references:
  `system:serviceaccount:capital-markets:<service-name>`
- Service accounts are annotated with `azure.workload.identity/client-id`
  and pods labelled `azure.workload.identity/use: "true"`.
- Key Vault roles (Secrets Store CSI uses the MI to read secrets) are granted
  via `azurerm_role_assignment` in Terraform — not via Key Vault access
  policies, since we run Key Vault in RBAC mode.

## Consequences

- Onboarding a new service is a fixed checklist (one MI, one federated
  credential, one role assignment, one annotated SA). Codified in the chart
  values.
- Cluster-admin no longer implies "can impersonate any pod's identity": with
  Pod Identity, anyone on the cluster could have manipulated `nmi`; with
  Workload Identity the trust is in the OIDC issuer, which is managed by AKS.
- We do *not* use the in-cluster system-assigned identity for application
  workloads — that's for AKS itself.

## Revisit if

- Microsoft introduces a non-Azure-specific replacement (unlikely).
- We encounter a workload that genuinely needs the IMDS interception model
  (none in this platform).
