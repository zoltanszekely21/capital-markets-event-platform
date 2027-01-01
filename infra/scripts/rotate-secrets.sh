#!/usr/bin/env bash
# Rotate a secret in Azure Key Vault and trigger a rolling restart of the
# consumers that depend on it. Secrets Store CSI driver is configured to
# auto-rotate every 5 minutes but explicit rollout gives a deterministic SLA.
#
# Usage: ./rotate-secrets.sh <env> <secret-name> <new-value>

set -euo pipefail

ENV="${1:?env required}"
NAME="${2:?secret name required}"
VALUE="${3:?new value required}"

PROJECT="${PROJECT:-capmkts}"
KV="${PROJECT}-${ENV}-kv"

echo "Setting secret ${NAME} in vault ${KV}"
az keyvault secret set --vault-name "$KV" --name "$NAME" --value "$VALUE" >/dev/null

echo "Triggering rolling restart of dependent workloads in capital-markets/"
for deploy in surveillance-api alert-dispatcher; do
  if kubectl -n capital-markets get deploy "$deploy" >/dev/null 2>&1; then
    kubectl -n capital-markets rollout restart "deploy/${deploy}"
    kubectl -n capital-markets rollout status "deploy/${deploy}" --timeout=5m
  fi
done

echo "Rotated ${NAME} in ${KV}; dependent workloads restarted."
