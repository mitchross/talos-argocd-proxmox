# Langfuse

**Parked.** Langfuse only received LiteLLM traces, and LiteLLM is archived
(`../_archive/litellm`). Every workload runs at `replicas: 0`, the routes and the
bucket hook are out of `kustomization.yaml`, and both kopiur `SnapshotSchedule`s
are suspended. `KopiurBackupStale` skips the `langfuse` namespace while it is parked.

The data stays: the PostgreSQL, ClickHouse and Valkey PVCs, the kopiur snapshots
in `cluster-kopia`, the `langfuse` RustFS bucket and the 1Password item. Do not
move this app to `_archive/`: Argo CD would delete the namespace and its PVCs.
Deleting the data needs a separate yes from the owner.

To unpark, revert the PR that parked it, or by hand: set `replicas: 1` in
`values.yaml`, `clickhouse/clickhouse.yaml`, `redis/redis.yaml` and
`postgres-19/deployment.yaml`; add `httproute.yaml`, `s3-route.yaml` and
`bucket-init/job.yaml` back to `kustomization.yaml`; remove `suspend: true` from
both `kopiur/*.yaml` schedules and the `langfuse` filter from `KopiurBackupStale`
in `monitoring/metrics/prometheus-stack/kopiur-alerts.yaml`.

## Layout

This application uses the official Langfuse chart with app-owned PostgreSQL,
ClickHouse, and Valkey. No database operator is installed. PostgreSQL and
ClickHouse have daily kopiur backups and restore-before-bind. Valkey keeps an
AOF across restarts but is backup-exempt: losing its volume can lose pending
jobs. The `langfuse` RustFS bucket must survive alongside the database backups;
PVC backups do not include that bucket.

The `langfuse` 1Password item supplies stable application secrets and the initial
owner/project credentials. Headless initialization creates missing resources;
rotating those fields does not reset passwords or rotate API keys in
an existing database. Keep the salt and encryption key with the backups.

ArgoCD orders namespace/secrets at wave -1, data stores at 0, the bucket/CORS
initialization hook at 1, and Langfuse at 3. Database migration startup probes
allow 15 minutes before liveness can restart the application. The Helm chart's
empty generated app Secret is removed because External Secrets owns all keys.

When running, `langfuse.vanillax.me` and `langfuse-s3.vanillax.me` use the
internal gateway. The S3 route exposes only this bucket's media/export paths and
preserves the signed Host header. Event/export writes use the RustFS LAN
endpoint. Media and presigned downloads use HTTPS so a browser can reach them
without mixed-content errors; bucket CORS permits the Langfuse origin.
Authentication still requires valid S3 signatures.
