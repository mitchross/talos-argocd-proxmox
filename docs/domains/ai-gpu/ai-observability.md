# AI observability

Where did the time go on a slow model call? For a request through Bifrost, note the model, time and latency.
Compare the queue and GPU measurements for that interval.

![Use Bifrost to check the model, latency and errors for a single request.](../../assets/figures/ai-latency.svg)
![Compare active and waiting requests with GPU measurements over the same time window in Grafana.](../../assets/figures/ai-load.svg)

[Choose a dashboard](#who-measures-what) · [Check the queries](#check-the-live-queries) · [Trace a request](index.md)

Most clients call **Bifrost** at `http://bifrost.bifrost.svc.cluster.local:8080/v1`.
Prometheus scrapes four sources: Bifrost (`bifrost_*`), `llama-server` (`llamacpp:*`),
`dcgm-exporter` (RTX 3090), and `gpu-thermals` (RTX 3090 VRAM/hotspot plus AMD RX 6800 `amdgpu_*`).

<details markdown="1">
<summary>See the full metrics path to Prometheus and Grafana</summary>

```mermaid
flowchart LR
    accTitle: AI observability data flow
    accDescr: Bifrost selects the NVIDIA or AMD model server. Bifrost, llama-server, DCGM, gpu-thermals, and Hermes all send metrics to Prometheus and Grafana.

    Clients["Pi, Open WebUI,\nHermes, and apps"]:::input --> BF["Bifrost gateway"]:::runtime
    BF --> LLM["llama-server\nRTX 3090 or RX 6800"]:::done
    BF -.->|"/metrics (bifrost_*)"| Prom["Prometheus and Grafana"]:::external
    LLM -.->|"/metrics (llamacpp:*)"| Prom
    DCGM["dcgm-exporter\nRTX 3090"]:::done -.-> Prom
    Therm["gpu-thermals\n3090 VRAM + RX 6800"]:::done -.-> Prom
    Hermes["Hermes usage-exporter"]:::input -.-> Prom

    classDef input fill:#f4a28533,stroke:#d96b43
    classDef runtime fill:#70bcc433,stroke:#087e8b
    classDef done fill:#7bc39733,stroke:#2e8b57
    classDef external fill:#f0c67433,stroke:#c48b20
```

</details>

## Who measures what

If the queue grows while all slots are busy, check the length and number of active requests.
If the charts are empty, verify the scrape target and time range before restarting a server.

| Tool | What it tells you |
|---|---|
| Bifrost Web UI (`https://bifrost.vanillax.me`) | Per-request tokens, upstream latency, model routing, and errors, without message text. Locked until an admin login is set up |
| Grafana `/d/vllm-inference`, vLLM Inference | Engine state, busy slots, waiting requests, decode and prefill speed |
| Grafana `/d/gpu-overview`, GPU Overview | Power, VRAM, temperature, clocks, and PCIe retries for both the RTX 3090 and AMD RX 6800 |
| Grafana `/d/hermes-ai-split`, Hermes AI split | Hermes calls and tokens by provider, model, and surface |

## What is not measured yet

- **Per-app virtual keys.** Apps currently share keyless access to Bifrost. Create virtual keys in the Bifrost UI later if you want strict per-app rate limits and budgets.
- **Deep agent trace trees and prompt evals.** Use MLflow for optional tracing and evaluation.

## Where the dashboards are stored

Grafana dashboards live in Git under
[`monitoring/metrics/prometheus-stack/dashboards/ai/`](https://github.com/mitchross/talos-argocd-proxmox/tree/main/monitoring/metrics/prometheus-stack/dashboards/ai).
`vllm-inference.json` is generated: edit `scripts/generate-inference-dashboards.py`,
run it, and verify with `--check`. Edit the other dashboards through a PR. Argo CD reloads them.

## Check the live queries

```bash
python3 scripts/validate-inference-dashboard-queries.py --report /tmp/inference-queries.json
```

Run it where the in-cluster Prometheus URL resolves, or pass `--prometheus`.
It runs every vLLM Inference query and reports empty, failing, or mixed-engine results.

## Routes

Every URL and model name is listed once in [model catalog](model-catalog.md#wiring).
