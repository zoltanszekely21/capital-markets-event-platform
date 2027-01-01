# Network Policies

## Design

Calico is the network policy enforcer. The model is **default-deny** on
both ingress and egress for every pod in the `capital-markets` namespace,
with the minimum-necessary allow rules added back.

## Allow rules summary

| Allow | Source | Destination | Why |
|-------|--------|-------------|-----|
| DNS | all pods | kube-dns | Service resolution |
| Egress to Kafka | label `app.kubernetes.io/part-of=capital-markets` | `kafka` namespace, ports 9092/9093 | Producers + consumers |
| Egress to managed services | label `app.kubernetes.io/part-of=capital-markets` | VNet CIDR `10.0.0.0/8`, ports 5432/6380/443 | Postgres / Redis / Key Vault / ACR (private endpoints) |
| Egress to Datadog agent | label `app.kubernetes.io/part-of=capital-markets` | `datadog` namespace, ports 8126/8125 | APM traces + DogStatsD |
| Ingress to surveillance-api | `ingress-nginx` namespace | label `app.kubernetes.io/name=surveillance-api`, port 8080 | Public query API |

The four service pods cannot:

- Talk to each other directly (the pipeline is mediated entirely by Kafka).
- Reach the public internet except by going through the egress allow rules.
- Be reached from outside their own namespace except via the ingress controller
  (and then only `surveillance-api`).

## Why not just trust the namespace?

Namespace isolation is a soft boundary in Kubernetes — without NetworkPolicy,
a compromised pod in `capital-markets` could reach a pod in `kube-system` or
exfiltrate to the public internet. NetworkPolicy makes the isolation a
hard runtime control.

## Verifying

After deployment, the SRE on-call should be able to run:

```
kubectl -n capital-markets exec deploy/surveillance-api -- \
  curl -s --max-time 2 http://1.1.1.1 || echo "blocked (expected)"
```

…and see "blocked (expected)". If it returns a response, the egress
NetworkPolicy is missing or the wrong CNI is in use.
