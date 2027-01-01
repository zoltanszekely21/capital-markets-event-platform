# Terraform Modules

| Module | Purpose |
|--------|---------|
| `networking` | Resource group, VNet, subnets (AKS nodes, private endpoints), node-subnet NSG with default-deny baseline |
| `aks` | AKS cluster with Workload Identity (OIDC), Azure RBAC, Calico NetworkPolicy, multi-zone system + user node pools, Defender for Containers, Log Analytics diagnostics |
| `acr` | Premium ACR with content trust, AAD-only auth, geo-replication option, AcrPull role assignment to AKS kubelet |
| `postgres` | Azure DB for PostgreSQL Flexible Server with private DNS integration, SSL enforced, AAD auth, optional zone-redundant HA |
| `redis` | Azure Cache for Redis (Basic→Premium), TLS-only, optional private endpoint |
| `keyvault` | Key Vault in RBAC mode, soft-delete + purge protection (prod), role assignments for Workload-Identity-backed service accounts |
| `monitoring` | Immutable audit-logs storage account (legal-hold immutability policy), locked in prod |

Each module follows the same convention:
- `main.tf`     — resources
- `variables.tf`— inputs, with `validation` blocks where useful
- `outputs.tf`  — values consumed by env compositions
