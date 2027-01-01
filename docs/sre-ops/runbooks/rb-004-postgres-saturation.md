# RB-004: Postgres connection / query saturation

**Triggered by:** Monitor `[capital-markets] Postgres connection saturation > 80%`
**Severity:** SEV-2 (write-side and read-side both at risk)
**Service(s) affected:** `surveillance-api` (reads), `alert-dispatcher` (writes)

## What it means

Postgres connection usage on `surveillance` DB exceeded 80% of `max_connections`
over 5 minutes. New connections will start failing soon. Both
`surveillance-api` (read-heavy) and `alert-dispatcher` (write-heavy) will
see latency rise and eventually errors.

## First 5 minutes

1. **Identify the source of the connections.**
   Connect via `psql` (from a debug pod, or via the Azure portal Query editor
   if private endpoint allows):
   ```sql
   SELECT application_name, state, COUNT(*)
     FROM pg_stat_activity
    WHERE datname = 'surveillance'
    GROUP BY application_name, state
    ORDER BY 3 DESC;
   ```
2. **Check whether connections are idle or active.**
   - Many `idle in transaction`: leak — a client is holding transactions
     open. Branch A.
   - Many `active`: real load — Branch B.
   - Many short-lived connections turning over fast: probably a pooler
     misconfig — Branch C.

## Branch A: idle-in-transaction leak

A bug in a service is BEGIN-ing transactions but not committing/rolling back.

- Identify culprit: which `application_name` shows the leak? Both our services
  set their application_name; for asyncpg it defaults to `python` if not set
  explicitly.
- Roll back the most recent release of that service:
  `helm rollback <service> -n capital-markets`
- If the leak is from a long-running ad-hoc query (e.g. an analyst tool),
  terminate it:
  ```sql
  SELECT pg_terminate_backend(pid)
    FROM pg_stat_activity
   WHERE state = 'idle in transaction'
     AND state_change < NOW() - INTERVAL '5 minutes';
  ```

## Branch B: real query load

`surveillance-api` is being queried hard, or `alert-dispatcher` is firing
through a backlog of anomalies.

- Confirm Redis hit ratio on the dashboard. If hit ratio dropped, the cache
  is no longer absorbing reads — check whether Redis is evicting (RB-008
  if present, or the `Redis evictions sustained` monitor).
- Look at slow queries:
  ```sql
  SELECT query, calls, mean_exec_time, total_exec_time
    FROM pg_stat_statements
   ORDER BY total_exec_time DESC LIMIT 20;
  ```
- If a particular query is dominating, consider adding an index or raising
  Redis TTL temporarily so more reads hit the cache.

**Vertical bump.** As an immediate mitigation, the Postgres Flexible Server
SKU can be increased without downtime in most cases. Apply via Terraform
(`module.postgres.sku_name`) and `terraform apply` — Azure handles the resize.

## Branch C: connection pool misconfig

Our services use asyncpg pools sized by `PG_POOL_MIN=2, PG_POOL_MAX=10`. If
either env var has been bumped (or the replica count of a service has grown
dramatically), the total concurrent connections to Postgres can balloon.

- `surveillance-api` at 8 replicas × 10 connections = 80 connections from
  that service alone.
- `alert-dispatcher` at 6 replicas × 10 = 60. Add admin/migrations and you
  can hit Postgres's default `max_connections` (typically 100–200 depending
  on SKU).

**Mitigation:** lower `PG_POOL_MAX` in chart values, redeploy. Or move to
Azure's PgBouncer co-located connection pooler if available on the SKU.

## Recovery confirmation

- Connection usage on the dashboard drops back below 60%.
- `surveillance-api` p95 latency back to baseline.
- No `connection limit exceeded` errors in logs for 10 minutes.

## After the incident

- Add the actual root cause to `pg_stat_statements` monitoring so we catch
  the pattern earlier next time.
- If the cause was a service deploy, the canary discipline applies (see
  postmortem `2026-05-XX-dlq-flood-detector-bug` for the canary pattern).
