# Bifrost AI Gateway

Bifrost is the cluster's unified AI and MCP gateway (`maximhq/bifrost:v2.9.2`). This initial deployment runs alongside the existing `vllm-service` (RTX 3090 `llama-server`) with no apps repointed yet.

## Endpoints

- LAN / Web UI: `https://bifrost.vanillax.me` (`/`)
- In-cluster OpenAI-compatible API: `http://bifrost.bifrost.svc.cluster.local:8080/v1` (LAN: `https://bifrost.vanillax.me/v1`)
- In-cluster Anthropic Messages API: `http://bifrost.bifrost.svc.cluster.local:8080/anthropic/v1/messages` (LAN: `https://bifrost.vanillax.me/anthropic/v1/messages`)
- MCP gateway: `http://bifrost.bifrost.svc.cluster.local:8080/mcp` (LAN: `https://bifrost.vanillax.me/mcp`)
- Health: `GET /health`
- Prometheus metrics: `GET /metrics`

## Configuration

`config.json` is mounted read-only at `/app/data/config.json` from a hash-suffixed ConfigMap so changes roll the Deployment automatically.

- `source_of_truth: "split"` seeds and updates file-backed providers (currently `llamacpp-nvidia`) from Git while preserving virtual keys, MCP servers, routing rules, and cloud providers added in the UI.
- `base_url` omits the trailing `/v1` because Bifrost's OpenAI provider appends `/v1/*` paths itself.
- `allow_private_network: true` is required to reach cluster-internal RFC 1918 service IPs.
- `is_key_less: true` allows keyless calls and `/v1/models` discovery against `llama-server`.
- `max_retries: 0` avoids double-queuing slow GPU slots on timeout.

If dashboard authentication is enabled later, add `basicAuth` (or `authorization`) to `servicemonitor.yaml`, because Bifrost's global auth middleware protects `/metrics` when auth is enabled.

## Storage and Backups

- PVC `bifrost-data`: `5Gi` on `longhorn` (two replicas on wired nodes; holds SQLite `config.db` and `logs.db`).
- Backup: daily kopiur snapshot at `03:41` (`keepDaily: 14`, `keepWeekly: 8`), mover UID/GID `1000:1000` matching the container.

## Post-Merge Verification

```bash
kubectl -n bifrost get deploy,pod,pvc,httproute,servicemonitor,vpa
kubectl -n bifrost get secret kopiur-rustfs
kubectl -n bifrost get snapshotpolicy,snapshotschedule,restore,snapshot
kubectl -n bifrost exec deploy/bifrost -- wget -qO- http://127.0.0.1:8080/health
kubectl -n bifrost exec deploy/bifrost -- wget -qO- http://127.0.0.1:8080/v1/models
```

Before repointing apps, verify against `llamacpp-nvidia`: SSE streaming, `timings` passthrough (needed by Open WebUI `tok/s`), `chat_template_kwargs`, vision, and `/anthropic/v1/messages`.

## Rollback

No existing apps point at Bifrost in this PR. To roll back, revert the PR (ArgoCD prunes the app) or scale `deploy/bifrost` to `0`.

## Related

- [Model catalog and wiring](../../../docs/domains/ai-gpu/model-catalog.md)
- [AI observability](../../../docs/domains/ai-gpu/ai-observability.md)
