#!/usr/bin/env bash
# Configure kubectl context for one of the AKS environments.
# Usage: ./aks-kubeconfig.sh <dev|uat|prod>

set -euo pipefail

ENV="${1:-dev}"
case "$ENV" in
  dev|uat|prod) ;;
  *) echo "usage: $0 <dev|uat|prod>"; exit 1 ;;
esac

PROJECT="${PROJECT:-capmkts}"
RG="${PROJECT}-${ENV}-rg"
CLUSTER="${PROJECT}-${ENV}-aks"

echo "Fetching credentials for cluster=${CLUSTER} rg=${RG}..."

# Use AAD/RBAC auth (admin flag is intentionally NOT passed; local accounts
# are disabled and cluster-admin requires AAD group membership).
az aks get-credentials \
    --resource-group "$RG" \
    --name "$CLUSTER" \
    --overwrite-existing

kubectl get nodes -o wide
