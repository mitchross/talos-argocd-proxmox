# AI observability

This page shows where to see what the local model is doing. Read it when a
dashboard looks wrong or an app's LLM calls seem slow.

New to the stack? Read [Local AI starter kit](index.md) first.

Every client calls vLLM directly at
`http://vllm-service.vllm.svc.cluster.local:8080/v1`. There is no gateway, so
the only request metrics are vLLM's own `vllm:*` series, scraped by Prometheus.

```mermaid
flowchart LR
    Clients[Pi, Open WebUI, Hermes, apps] --> vLLM[vLLM on 2x RTX 3090]
    vLLM -->|/metrics| Prom[Prometheus → Grafana]
    DCGM[dcgm-exporter] --> Prom
    Hermes[Hermes usage-exporter] --> Prom
```

## Who measures what

| Tool | Answers |
|---|---|
| Grafana `/d/vllm-inference`, vLLM Inference | engine state, requests, queue depth, decode/prefill speed, latency, KV cache, finish reasons, its GPUs |
| Grafana `/d/gpu-overview`, GPU Overview | GPU power, memory, temperature, utilisation |
| Grafana `/d/hermes-ai-split`, Hermes AI split | Hermes calls and tokens by provider, model and surface |

## What is not measured

- **Which app sent a request.** vLLM has no per-client label. Check the app's
  own logs, or Hermes AI split for Hermes.
- **HTTP errors and refused connections.** vLLM counts finished requests only.
  A 400 or a timeout shows in the calling app's logs.
- **Per-request traces.** There is no trace store.
- **Model aliases.** vLLM reports every request under its first served name,
  whichever alias the client asked for.

## Where the dashboards are stored

Grafana dashboards are stored in Git under
[`monitoring/metrics/prometheus-stack/dashboards/ai/`](https://github.com/mitchross/talos-argocd-proxmox/tree/main/monitoring/metrics/prometheus-stack/dashboards/ai).
`vllm-inference.json` is generated: edit `scripts/generate-inference-dashboards.py`
and run it, then check with `--check`. Edit the others through a PR. ArgoCD then
reloads the dashboards.

## Check the live queries

```bash
python3 scripts/validate-inference-dashboard-queries.py --report /tmp/inference-queries.json
```

Run it where the in-cluster Prometheus URL resolves, or pass `--prometheus`.
It runs every vLLM Inference query and reports empty, failing or mixed-engine results.

## Routes

Every URL and model name is listed once, in
[model catalog § Wiring](model-catalog.md#wiring).
