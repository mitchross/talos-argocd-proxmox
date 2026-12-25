# MLflow 3.19 Workbench

MLflow is Databricks' open-source platform for LLM tracing, prompt and skill registries, evaluations, and AI Gateway experiments (`ghcr.io/mlflow/mlflow:v3.19.0-full`). It runs alongside Bifrost as a learning and observability workbench. No production apps point at it.

## Endpoints

- LAN / Web UI: `https://mlflow.vanillax.me`
- In-cluster base URL: `http://mlflow.mlflow.svc.cluster.local:5000`
- Health: `GET /health`
- Prometheus metrics: `GET /metrics`
- OTLP trace ingest: `POST /v1/traces`
- AI Gateway (OpenAI passthrough, keeps raw `llama.cpp` fields such as `timings`): `POST /gateway/openai/v1/chat/completions`
- AI Gateway (unified MLflow endpoint, normalizes response schema): `POST /gateway/mlflow/v1/chat/completions`

## Configuration notes

- `--workers 1` avoids SQLite write-lock contention for a single-operator workbench. Move to plain Postgres if concurrent writes grow.
- `--artifacts-destination /mlflow/artifacts` with `--serve-artifacts` stores uploaded artifacts on the backed-up PVC via `mlflow-artifacts:/` rather than on client filesystems.
- `MLFLOW_GATEWAY_API_BASE_ALLOW_PRIVATE_IPS=true` and `MLFLOW_GATEWAY_API_BASE_ALLOWED_SCHEMES=http,https` allow gateway endpoints configured in the UI to reach plaintext cluster-internal `llama.cpp` services.
- `MLFLOW_ENABLE_AI_GATEWAY=true` turns on the built-in gateway routes and UI.
- `--allowed-hosts` permits the LAN hostname, in-cluster Service names, and the pod CIDR (`10.244.*.*:5000`) for Prometheus `/metrics` scrapes.

## Storage and backups

- PVC `mlflow-data`: `10Gi` on `longhorn` (two wired replicas; holds `mlflow.db` and artifacts).
- Backup: daily kopiur snapshot at `03:49` (`keepDaily: 14`, `keepWeekly: 8`), mover UID/GID `1000:1000` matching the container.

## Post-merge verification

```bash
kubectl -n mlflow get deploy,pod,pvc,httproute,servicemonitor,vpa
kubectl -n mlflow get secret kopiur-rustfs
kubectl -n mlflow get snapshotpolicy,snapshotschedule,restore,snapshot
kubectl -n mlflow exec deploy/mlflow -- python3 -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:5000/health').read().decode())"
```

## Rollback

No production apps depend on MLflow. Revert the PR (ArgoCD prunes the app) or scale `deploy/mlflow` to `0`.
