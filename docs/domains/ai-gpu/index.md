# How local AI requests reach a GPU { #local-ai-starter-kit }

Bifrost sends each request to the server for the selected model.
[Follow an illustrated route](../../learn/model-routes/index.md) or [check which models the gateway lists](#quick-checks).

## The big picture

![Open WebUI sends a Muse request through Bifrost to llama-server on the RTX 3090.](../../assets/figures/chat.svg)
![By default Hindsight sends reflection through Bifrost to Muse on the RTX 3090 and extraction to Cascade-3 on the RX 6800.](../../assets/figures/memory.svg)

Hindsight can send extraction to [Luna after ChatGPT sign-in](model-catalog.md#opt-in-to-luna-for-hindsight-extraction).

[Pi Roam](pi-roam.md) has its own model picker. The desktop [Strata instance](../../ai-context.md#workspaces) uses a separate GPU.

If a local model cannot answer, requests wait or fail. Bifrost has no automatic cloud fallback for these routes.

[Check model names](model-catalog.md) · [Copy AI context](../../ai-context.md#local-ai) · [Inspect Hindsight settings](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/knowledge/hindsight/app/deployment.yaml).

<details markdown="1">
<summary>See the clients, model servers and telemetry</summary>

```mermaid
flowchart LR
    accTitle: Local AI architecture through Bifrost
    accDescr: Cluster apps and workstation agents call Bifrost, which routes requests to the RTX 3090 llama-server and the AMD RX 6800 Vulkan llama-server. Metrics flow to Prometheus and Grafana, and MLflow 3.19 runs as a separate tracing and evals workbench.

    subgraph Clients["1. People, agents, and apps"]
        UI["Open WebUI\nchat page"]:::input
        Agents["Pi CLI, Pi Roam and Hermes\nlocal model requests"]:::input
        Apps["More cluster apps\nHindsight, Karakeep,\nHome Assistant, more"]:::input
    end

    BF["2. Bifrost gateway\none front door\nbifrost.vanillax.me/v1\n/anthropic/v1/messages · /mcp"]:::runtime

    subgraph GPUs["3. Graphics cards on gpu-workers"]
        NV["RTX 3090 (24 GB)\nllama-server (CUDA)\nMuse Glimmer 1.5 30B · 262K ctx"]:::done
        AMD["AMD RX 6800 (16 GB)\nllama-server (Vulkan)\nCascade-3 30B-A3B · 131K ctx"]:::done
    end

    subgraph Obs["4. Metrics and learning"]
        Prom["Prometheus + Grafana\nGPU Overview, bifrost_*, llamacpp:*"]:::external
        MLF["MLflow 3.19 workbench\ntracing and evals\nmlflow.vanillax.me"]:::done
    end

    UI --> BF
    Agents --> BF
    Apps --> BF
    BF --> NV
    BF --> AMD
    BF -.->|"/metrics"| Prom
    NV -.->|"/metrics"| Prom
    Prom -.-> MLF

    classDef input fill:#f4a28533,stroke:#d96b43
    classDef runtime fill:#70bcc433,stroke:#087e8b
    classDef done fill:#7bc39733,stroke:#2e8b57
    classDef waiting fill:#99999933,stroke:#666666
    classDef external fill:#f0c67433,stroke:#c48b20
```

</details>

## The parts

| Part | Simple explanation | Here | Lives in |
|---|---|---|---|
| GPUs | Fast chips that run AI math | 1x RTX 3090 (24 GB, 200 W cap) and 1x AMD RX 6800 (16 GB, `amd-gpu-plugin` live) | `gpu-workers` node |
| Model | The weights the server uses to generate answers | Muse Glimmer 1.5 30B INT4 with AtomicChat LoRA and DFlash 2 (`muse-glimmer-1.5-30b-uncensored`) | NAS, copied to local NVMe |
| Model server | Loads model weights and answers requests | `llama-server` (`llamacpp-server` Deployment; vLLM is legacy rollback) | [`my-apps/ai/vllm/`](https://github.com/mitchross/talos-argocd-proxmox/tree/main/my-apps/ai/vllm) |
| AI gateway | Routes local model requests by name | Bifrost at `https://bifrost.vanillax.me` | [`my-apps/ai/bifrost/`](https://github.com/mitchross/talos-argocd-proxmox/tree/main/my-apps/ai/bifrost) |
| Chat UI | A ChatGPT-style web page | Open WebUI | [`my-apps/ai/open-webui/`](https://github.com/mitchross/talos-argocd-proxmox/tree/main/my-apps/ai/open-webui) |
| Desk agent | Codes with you in a terminal | Pi | `~/.pi/agent/` on each PC |
| Browser agent | Edits a checkout in a separate pod | [Pi Roam](pi-roam.md) | [`my-apps/ai/pi-roam/`](https://github.com/mitchross/talos-argocd-proxmox/tree/main/my-apps/ai/pi-roam) |
| Background agent | Checks health, digests, chat, and PRs while you sleep | Hermes | [`my-apps/ai/hermes/`](https://github.com/mitchross/talos-argocd-proxmox/tree/main/my-apps/ai/hermes) |
| Memory | Helps agents remember past work | Hindsight | [`my-apps/knowledge/hindsight/`](https://github.com/mitchross/talos-argocd-proxmox/tree/main/my-apps/knowledge/hindsight) |
| Metrics | Power, heat, speed, queue, and request counts | Prometheus and Grafana | [`dashboards/ai/`](https://github.com/mitchross/talos-argocd-proxmox/tree/main/monitoring/metrics/prometheus-stack/dashboards/ai) |

Cluster apps call `http://bifrost.bifrost.svc.cluster.local:8080/v1` with no key.
Workstations on the LAN call `https://bifrost.vanillax.me/v1` (OpenAI format) or `https://bifrost.vanillax.me/anthropic/v1/messages` (Claude Code format).
Direct backend addresses (`http://vllm-service.vllm.svc.cluster.local:8080/v1` and `https://vllm.vanillax.me/v1`) remain for debugging only.

## Same parts on one PC or on Kubernetes

Follow the [illustrated model routes](../../learn/model-routes/index.md) to see which requests stay on the PC and which go to the cluster.

| Part | One PC (containers) | Kubernetes (this homelab) |
|---|---|---|
| GPUs | One card passed to a container | Pods request `nvidia.com/gpu` or `amd.com/gpu` on the GPU worker |
| Model server | Use the address your local server reports | `llamacpp-server` (NVIDIA) or `llamacpp-amd` (AMD) |
| Gateway | Bifrost container on `:8080` | `my-apps/ai/bifrost/` with `https://bifrost.vanillax.me` |
| Secrets | `.env` file, never committed | 1Password and `ExternalSecret` |
| Metrics | Prometheus and Grafana | `kube-prometheus-stack` |
| Desk agent | Pi pointed at `localhost` | Pi pointed at `https://bifrost.vanillax.me/v1` |
| Background agent | Hermes in Docker Compose ([Option A](hermes-other-clusters.md#option-a-docker-compose)) | Hermes pod in cluster |
| Backups | Copy folders | kopiur snapshots with restore-before-bind |

## Quick checks

On the LAN, use `curl` and `jq` to check gateway health and the advertised model names.

```bash
curl -sf https://bifrost.vanillax.me/health
curl -sf https://bifrost.vanillax.me/v1/models | jq -r '.data[].id'
```

Expect `{"components":{"db_pings":"ok"},"status":"ok"}`, `llamacpp-nvidia/muse-glimmer-1.5-30b-uncensored`, and `llamacpp-amd/nemotron-cascade-3-30b-a3b`.

A listed model can still fail to answer. Send a short request through the intended app.
Check the [request and GPU dashboards](ai-observability.md) if it times out.

## Build order

1. Run the model server (`llamacpp-server` on the RTX 3090).
2. Run Bifrost (`my-apps/ai/bifrost/`) in front of it.
3. Configure Bifrost for Open WebUI, Hermes helpers and other clients that use cluster models.
4. Check Grafana `/d/gpu-overview` (both RTX 3090 and RX 6800 sensors) and `/d/vllm-inference`.
5. Run the AMD device plugin and `llamacpp-amd` Vulkan model server on the RX 6800, and route high-volume background jobs (such as Hindsight retain and consolidation) to it through Bifrost.

## Words you need

| Word | Plain meaning |
|---|---|
| LLM | A large language model: reads text (and sometimes images) and writes answers |
| token | A piece of a word, about 4 characters |
| context window | The largest conversation (prompt plus answer) the model can hold at once |
| gateway | One front door (`Bifrost`) that forwards requests to the right backend |
| inference | Running a trained model to get an answer |
| INT4 | Shrunk 4-bit weights so a big model fits on one 24 GB card |
| reasoning effort | How long the model thinks before answering (`low`, `medium`, `high`, or `xhigh` on Muse 1.5) |
| agent | An LLM that can call tools like file edits or terminal commands |
| MCP | Model Context Protocol: a standard way for agents to call external tools |
| Pi | A terminal coding agent from [pi.dev](https://pi.dev), not a Raspberry Pi |

## Rules that keep it safe

- Give each graphics card to one app at a time.
- Check the active provider before sending private work. Cloud providers receive your prompts.
- Change everything through Git and Argo CD. Do not edit the cluster by hand.
- LiteLLM is archived in `my-apps/ai/_archive/litellm`. Do not point apps at LiteLLM or Langfuse.
