# Bifrost AI and MCP gateway

Bifrost is the front door for the local AI apps and coding agent in this homelab (`maximhq/bifrost:v2.9.2`). Most apps point at Bifrost; the [model catalog](../../../docs/domains/ai-gpu/model-catalog.md#wiring) lists the ones that do not. Bifrost forwards requests to the right graphics card, logs usage, and exposes Prometheus metrics.

```mermaid
flowchart LR
    accTitle: Bifrost request routing overview
    accDescr: Apps and workstations send OpenAI, Anthropic Messages, and MCP traffic to Bifrost, which routes requests to the RTX 3090 CUDA and RX 6800 Vulkan llama-server backends and reports metrics to Prometheus.

    Apps["Cluster apps and agents"]:::input --> BF["Bifrost gateway\nbifrost.bifrost.svc:8080\n/v1 · /anthropic/v1/messages · /mcp"]:::runtime
    PC["Workstations: Pi, Hermes spokes, Claude Code"]:::input --> BF
    BF --> NV["llamacpp-nvidia\nvllm-service (RTX 3090, 24 GB)"]:::done
    BF --> AMD["llamacpp-amd\nllamacpp-amd-service (RX 6800, 16 GB)"]:::done
    BF -.->|"/metrics"| Prom["Prometheus and Grafana"]:::external

    classDef input fill:#f4a28533,stroke:#d96b43
    classDef runtime fill:#70bcc433,stroke:#087e8b
    classDef done fill:#7bc39733,stroke:#2e8b57
    classDef external fill:#f0c67433,stroke:#c48b20
```

## Endpoints

- Web UI: `https://bifrost.vanillax.me` (`/`). Dashboard login uses the `bifrost` 1Password item (`ExternalSecret` `bifrost-auth`) via `governance.auth_config`; inference `/v1/*` stays keyless (`enforce_auth_on_inference: false`).
- OpenAI API: `http://bifrost.bifrost.svc.cluster.local:8080/v1` (LAN: `https://bifrost.vanillax.me/v1`)
- Anthropic Messages API: `http://bifrost.bifrost.svc.cluster.local:8080/anthropic/v1/messages` (LAN: `https://bifrost.vanillax.me/anthropic/v1/messages`)
- MCP gateway: `http://bifrost.bifrost.svc.cluster.local:8080/mcp` (LAN: `https://bifrost.vanillax.me/mcp`)
- Health: `GET /health`
- Prometheus metrics: `GET /metrics`

## Configuration

`config.json` mounts read-only at `/app/data/config.json` from a hash-suffixed ConfigMap. Editing `config.json` rolls the Deployment automatically.

- `source_of_truth: "split"` keeps Git-owned providers (`llamacpp-nvidia`, `llamacpp-amd`) in sync while preserving virtual keys, MCP servers, routing rules, and cloud keys added in the UI.
- `whitelisted_routes: ["/metrics"]` lets Prometheus scrape `/metrics` on this LAN-only cluster without dashboard credentials.
- Each provider has a placeholder key (`no-key`) whose `models` list names the one model it serves. Keep the list: without it, a backend that is down when Bifrost starts takes requests for the other card's model. Update the list when you change a model name.
- `base_url` omits the trailing `/v1`, because Bifrost appends `/v1/*` paths itself.
- `allow_private_network: true` permits connections to cluster-internal RFC 1918 service IPs.
- `disable_content_logging: true` keeps prompts and answers out of `logs.db` and its backups. Tokens, latency and errors are still logged.
- Database paths are absolute. A relative path resolves against `/app`, so the data is lost on restart.
- Bifrost drops fields it does not know, such as `chat_template_kwargs`, unless the request has `x-bf-passthrough-extra-params: true`. The HTTPRoute adds it for LAN clients. In-cluster clients send it themselves.
- `max_retries: 0` avoids double-queuing slow GPU slots on timeout.

## Storage and backups

- PVC `bifrost-data`: `5Gi` on `longhorn` (two replicas on wired nodes; holds SQLite `config.db` and `logs.db`).
- Backup: daily kopiur snapshot at `03:41` (`keepDaily: 14`, `keepWeekly: 8`), mover UID/GID `1000:1000` matching the container.

## Verify

```bash
kubectl -n bifrost get deploy,pod,pvc,httproute,servicemonitor,vpa
curl -sf https://bifrost.vanillax.me/health
curl -sf https://bifrost.vanillax.me/v1/models | jq '.data[].id'
```

## Rollback

To bypass Bifrost for one app, point that app back at `http://vllm-service.vllm.svc.cluster.local:8080/v1` (or `https://vllm.vanillax.me/v1` from a workstation).

## Related

- [Local AI starter kit](../../../docs/domains/ai-gpu/index.md)
- [Model catalog and wiring](../../../docs/domains/ai-gpu/model-catalog.md)
- [AI observability](../../../docs/domains/ai-gpu/ai-observability.md)
