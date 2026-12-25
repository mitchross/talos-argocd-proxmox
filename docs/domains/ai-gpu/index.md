# Local AI starter kit

This page explains the parts of a self-hosted AI setup, what each part does,
and the order to build them. Read it first if you are new to the AI stack in
this lab. Every part below runs here, so each step ends with a check you can run.

!!! tip "Do this first"
    1. Read [The parts](#the-parts) table. About 2 minutes.
    2. Run the step 1 check below. It proves the model is up.
    3. Work down the [build order](#build-order) and tick each step.

## The idea in one paragraph

Run a large language model (LLM) on your own graphics cards, so everyday work
is free and stays private. Every app and agent calls the model server directly.
LiteLLM is archived in `my-apps/ai/_archive/litellm`.
Bifrost (`my-apps/ai/bifrost/`) runs alongside the model server at `https://bifrost.vanillax.me` as an opt-in AI and MCP gateway trial before clients repoint.
Nothing falls back to a cloud model. When the model server is busy or down, requests wait or fail.

```mermaid
flowchart LR
    subgraph People and tools
        Chat[Chat UI]
        Pi[Desk agent: Pi]
        Hermes[Background agent: Hermes]
        Apps[Other apps]
    end
    Local[Model server: llama-server<br/>Muse Glimmer 1.5 30B on 1x RTX 3090<br/>free, private]
    Metrics[Metrics: Prometheus + Grafana]
    Chat --> Local
    Pi --> Local
    Hermes --> Local
    Apps --> Local
    Local -.-> Metrics
```

!!! note "A trial is running"
    Since 2026-12-24 one card runs Muse Glimmer 1.5 30B on `llama-server`. This guide teaches the vLLM and Qwen4 setup, which is the rollback.
    The address and the model name `muse-glimmer-1.5-30b-uncensored` are the same for both. See the [model catalog](model-catalog.md).

## The parts

| Part | What it does | Here | Lives in |
|---|---|---|---|
| GPUs | Do the math that runs the model | 2x RTX 3090, 24 GB each, 200 W cap. The model uses one | GPU worker node |
| Model | The weights: a large file of numbers that produces answers | Muse Glimmer 1.5 30B INT4 with AtomicChat LoRA and DFlash 2, served as `muse-glimmer-1.5-30b-uncensored` | NAS, copied to local disk |
| Model server | Loads the model on the GPUs and answers over an OpenAI-style API | llama.cpp (vLLM is the rollback) | [`my-apps/ai/vllm/`](https://github.com/mitchross/talos-argocd-proxmox/tree/main/my-apps/ai/vllm) |
| AI gateway (trial) | Unified OpenAI, Anthropic Messages, and MCP front door | Bifrost at `https://bifrost.vanillax.me` (opt-in; apps still call the model server directly) | [`my-apps/ai/bifrost/`](https://github.com/mitchross/talos-argocd-proxmox/tree/main/my-apps/ai/bifrost) |
| Chat UI | A ChatGPT-style web page for people | Open WebUI | [`my-apps/ai/open-webui/`](https://github.com/mitchross/talos-argocd-proxmox/tree/main/my-apps/ai/open-webui) |
| Desk agent | Codes with you in a terminal: reads files, runs commands, edits | Pi | `~/.pi/agent/` on each PC |
| Background agent | Runs without you: checks, daily digest, chat, opens PRs | Hermes | [`my-apps/ai/hermes/`](https://github.com/mitchross/talos-argocd-proxmox/tree/main/my-apps/ai/hermes) |
| Memory | Lets an agent remember across sessions | Hindsight | [`my-apps/knowledge/hindsight/`](https://github.com/mitchross/talos-argocd-proxmox/tree/main/my-apps/knowledge/hindsight) |
| Metrics | Requests, speed, queue, GPU power | Prometheus + Grafana | [`dashboards/ai/`](https://github.com/mitchross/talos-argocd-proxmox/tree/main/monitoring/metrics/prometheus-stack/dashboards/ai) |

All clients use one URL. Apps in the cluster use `http://vllm-service.vllm.svc.cluster.local:8080/v1`.
PCs use `https://vllm.vanillax.me/v1`. `https://llama.vanillax.me/v1` reaches the same server. It takes no key.

## Same parts on one PC or on Kubernetes

The design does not depend on Kubernetes. On one PC with a graphics card, run
the same parts as containers. This homelab runs them as Kubernetes apps.

| Part | One PC (containers) | Kubernetes (this homelab) |
|---|---|---|
| GPUs | the PC's graphics card, passed to the container | a GPU node; the pod requests whole `nvidia.com/gpu` cards |
| Model server | a vLLM container at `http://localhost:8000/v1` | a vLLM Deployment with `Recreate`, plus an HTTPRoute |
| Secrets | an `.env` file, never committed | 1Password + `ExternalSecret` |
| Metrics | Prometheus and Grafana containers | kube-prometheus-stack |
| Desk agent | Pi on the same PC, pointed at `localhost` | Pi on each PC, pointed at `vllm.vanillax.me` |
| Background agent | Hermes in Docker Compose ([Option A](hermes-other-clusters.md#option-a-docker-compose)) | the Hermes pod |
| Ship a change | edit a file, restart the container | open a PR; ArgoCD applies it |
| Backups | copy the volumes | kopiur backups with restore-before-bind |

Start on one PC to learn the parts. Move to Kubernetes when several people or
apps share the GPUs and you want Git to record every change.

In the Kubernetes column, an HTTPRoute is the rule that gives an app a hostname.
An `ExternalSecret` copies a key from 1Password into the cluster. ArgoCD applies
what Git declares. Restore-before-bind means a recreated disk fills from its
backup before the app starts.

## Build order

Build in this order. Each step needs the one before it, and each ends with a
check that proves it works.

```mermaid
flowchart LR
    S1[1. Model] --> S2[2. First users] --> S3[3. Measure] --> S4[4. Agents] --> S5[5. Day to day]
```

Track your progress:

- [ ] 1. `curl …/v1/models` prints `muse-glimmer-1.5-30b-uncensored`
- [ ] 2. Open WebUI answers a chat message
- [ ] 3. That message shows in Grafana
- [ ] 4. Pi answers, and Hermes's Status page shows the gateway running
- [ ] 5. You check `/d/vllm-inference` once a week

### 1. Run the model

Put the model server on the GPUs and load the model.

| Choice | Why |
|---|---|
| 35B MoE model, 3B active | Fits two 24 GB cards with a 262,144-token context window |
| vLLM | Serves many requests at once; speaks the OpenAI API every tool expects |
| Two cards (TP=2) | One card works; two read long prompts faster ([one card or two](3090-llm-optimization.md#one-card-or-two)) |
| 200 W per card | Less heat and noise for a small speed loss |

The step is done when this command prints `muse-glimmer-1.5-30b-uncensored`:

```bash
curl -s https://vllm.vanillax.me/v1/models | jq -r '.data[].id'
```

One app owns a card at a time. To give the cards to image generation, follow
the [GPU scale-swap runbook](gpu-scale-swap.md).

### 2. Connect the first users

Point the chat UI and apps at the vLLM service URL with the model `muse-glimmer-1.5-30b-uncensored`.
`scripts/validate-llm-direct.py` rejects a gateway URL in app config.
For every URL, see [model catalog § Wiring](model-catalog.md#wiring).

The step is done when Open WebUI answers a chat message.

### 3. Measure

Load the Grafana dashboards. vLLM's own `vllm:*` metrics are the only request records.

| Question | Tool |
|---|---|
| How many requests? How fast? Any queue? | Grafana `/d/vllm-inference` |
| Are the cards hot or at full power? | Grafana `/d/gpu-overview` |
| What does Hermes use, by provider and model? | Grafana `/d/hermes-ai-split` |

There is no per-request trace and no per-app label. [AI observability](ai-observability.md) lists what is not measured.

The step is done when the step 2 chat message appears in Grafana.

### 4. Give people agents

An agent works in a loop. It asks the model, runs a tool, sends back the
result, and repeats. One task can make dozens of requests.

Use a desk agent (Pi) for coding with someone at the keyboard. Use a
background agent (Hermes) for checks, a daily digest, chat and PRs while
nobody watches. A person merges every PR. For a side-by-side comparison, see
[Pi and Hermes](pi-agent-local-dev.md).

The step is done when Pi answers "what does this repo do?" and Hermes's Status
page shows the gateway running.

Setup guides: [Pi](pi-agent-local-dev.md#pi-in-five-minutes), [Hermes in the cluster](hermes.md),
[Hermes on another cluster](hermes-other-clusters.md),
[Hermes on your PC](hermes-one-computer.md).

### 5. Run it day to day

| Task | Where |
|---|---|
| Check traffic, speed and queue weekly | Grafana `/d/vllm-inference` |
| Change the model or its flags | PR to `my-apps/ai/vllm/` ([switch models](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/ai/vllm/README.md#switch-models)) |
| Tune context and speed | [Context and speed on RTX 3090s](3090-llm-optimization.md) |
| Swap the cards to another app | [GPU scale-swap runbook](gpu-scale-swap.md) |

## Words you need

| Word | Means here |
|---|---|
| LLM | A large language model: reads a prompt, writes an answer |
| token | A piece of a word, about 4 characters. Limits and prices count tokens |
| context window | The most tokens one request can hold, prompt plus answer |
| inference | Running the model to get an answer, not training it |
| INT4 | Weights stored at 4 bits each, so a bigger model fits the cards |
| TP=2 | Tensor parallelism across two cards: vLLM splits the model over both |
| reasoning effort | How long the model "thinks" first: off, low, medium, high, xhigh, max |
| agent | An LLM that can also run tools |
| Pi | A terminal coding agent from [pi.dev](https://pi.dev). Not Raspberry Pi |

## Rules that keep it safe

- Use one model server. Here that is vLLM. Do not add Ollama beside it.
- Give each graphics card to one app at a time.
- Keep private work on the local model. Only `pi-direct-openrouter` leaves the LAN.
- Change everything through Git and ArgoCD. Do not edit the cluster by hand.
