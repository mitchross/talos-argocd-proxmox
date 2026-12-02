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
is free and stays private. Put one proxy in front of it. Every app and agent
calls the proxy, never the model. The proxy can also send work to a paid cloud
model (this lab currently keeps every route local), and it records every request
so you can see what ran and what it cost.

```mermaid
flowchart LR
    subgraph People and tools
        Chat[Chat UI]
        Pi[Desk agent: Pi]
        Hermes[Background agent: Hermes]
        Apps[Other apps]
    end
    Proxy[Proxy: LiteLLM]
    Router{{Router: pi-auto<br/>picks effort}}
    Local[Model server: vLLM<br/>Inkling 2 Mini on 2x RTX 3090<br/>free, private]
    Metrics[Metrics: Prometheus + Grafana]
    Traces[Traces: Langfuse]
    Chat --> Proxy
    Pi --> Proxy
    Hermes --> Proxy
    Apps --> Proxy
    Proxy --> Router
    Router --> Local
    Proxy -.-> Metrics
    Proxy -.-> Traces
    Local -.-> Metrics
```

## The parts

| Part | What it does | Here | Lives in |
|---|---|---|---|
| GPUs | Do the math that runs the model | 2x RTX 3090, 24 GB each, 200 W cap | GPU worker node |
| Model | The weights: a large file of numbers that produces answers | Inkling 2 Mini (Qwen3.8 27B INT4 is the rollback) | NAS, copied to local disk |
| Model server | Loads the model on the GPUs and answers over an OpenAI-style API | vLLM | [`my-apps/ai/vllm/`](https://github.com/mitchross/talos-argocd-proxmox/tree/main/my-apps/ai/vllm) |
| Proxy | One URL and key for every client; maps model names to backends; holds cloud keys; records requests | LiteLLM | [`my-apps/ai/litellm/`](https://github.com/mitchross/talos-argocd-proxmox/tree/main/my-apps/ai/litellm) |
| Cloud model | Defined but unused: nothing routes to it by default | DeepSeek Flash via OpenRouter | OpenRouter account, key in 1Password |
| Router | Grades each request; every tier runs on local Inkling | LiteLLM `pi-auto` route | [`litellm/config.yaml`](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/ai/litellm/config.yaml) |
| Chat UI | A ChatGPT-style web page for people | Open WebUI | [`my-apps/ai/open-webui/`](https://github.com/mitchross/talos-argocd-proxmox/tree/main/my-apps/ai/open-webui) |
| Desk agent | Codes with you in a terminal: reads files, runs commands, edits | Pi | `~/.pi/agent/` on each PC |
| Background agent | Runs without you: checks, daily digest, chat, opens PRs | Hermes | [`my-apps/development/hermes/`](https://github.com/mitchross/talos-argocd-proxmox/tree/main/my-apps/development/hermes) |
| Memory | Lets an agent remember across sessions | Hindsight | [`my-apps/knowledge/hindsight/`](https://github.com/mitchross/talos-argocd-proxmox/tree/main/my-apps/knowledge/hindsight) |
| Metrics | Counts and trends: requests, local vs paid, speed, GPU power | Prometheus + Grafana | [`dashboards/ai/`](https://github.com/mitchross/talos-argocd-proxmox/tree/main/monitoring/metrics/prometheus-stack/dashboards/ai) |
| Traces | One record per request: prompt, answer, tokens, cost, routing reason | Langfuse | [`my-apps/ai/langfuse/`](https://github.com/mitchross/talos-argocd-proxmox/tree/main/my-apps/ai/langfuse) |
| Secrets | Delivers keys to pods without putting them in Git | 1Password + External Secrets | `ExternalSecret` per namespace |

The proxy is the centre. The models sit behind it. People, apps and agents sit
in front of it. The proxy also sends its records to both measurement tools.

## Same parts on one PC or on Kubernetes

The design does not depend on Kubernetes. On one PC with a graphics card, run
the same parts as containers. This homelab runs them as Kubernetes apps.
The roles, the build order and the LiteLLM `config.yaml` stay the same. Only
hostnames, secrets and how you ship a change differ.

| Part | One PC (containers) | Kubernetes (this homelab) |
|---|---|---|
| GPUs | the PC's graphics card, passed to the container | a GPU node; the pod requests whole `nvidia.com/gpu` cards |
| Model server | a vLLM container | a vLLM Deployment with `Recreate` |
| Proxy | a LiteLLM container at `http://localhost:4000/v1` | a LiteLLM Deployment at `litellm-service.litellm:4000`, plus an HTTPRoute |
| Proxy config | `config.yaml` on disk | the same `config.yaml` in a ConfigMap |
| Secrets | an `.env` file, never committed | 1Password + `ExternalSecret` |
| Metrics, traces | Prometheus, Grafana and Langfuse containers | kube-prometheus-stack and the Langfuse app |
| Desk agent | Pi on the same PC, pointed at `localhost` | Pi on each PC, pointed at `litellm.vanillax.me` |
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
    S1[1. Model] --> S2[2. Proxy] --> S3[3. First users] --> S4[4. Measure]
    S4 --> S5[5. Cloud + router] --> S6[6. Agents] --> S7[7. Day to day]
    style S4 stroke-width:3px
```

Track your progress:

- [ ] 1. `curl …/v1/models` prints `inkling-2-mini`
- [ ] 2. The proxy answers an `inkling-2-mini` request
- [ ] 3. Open WebUI answers a chat message
- [ ] 4. That message shows in Grafana and Langfuse
- [ ] 5. One easy and one hard request go to different models
- [ ] 6. Pi answers, and Hermes's Status page shows the gateway running
- [ ] 7. You check `/d/ai-gateway-analytics` (Pi Auto-Routing row) once a week

### 1. Run the model

Put the model server on the GPUs and load the model.

| Choice | Why |
|---|---|
| 26B MoE model, 3.5B active | Fits two 24 GB cards with a 262,144-token context window |
| vLLM | Serves many requests at once; speaks the OpenAI API every tool expects |
| Two cards (TP=2) | One card works; two read long prompts faster ([one card or two](3090-llm-optimization.md#one-card-or-two)) |
| 200 W per card | Less heat and noise for a small speed loss |

The step is done when this command prints `inkling-2-mini`:

```bash
curl -s https://vllm.vanillax.me/v1/models | jq -r '.data[].id'
```

One app owns a card at a time. To give the cards to image generation, follow
the [GPU scale-swap runbook](gpu-scale-swap.md).

### 2. Put the proxy in front

Point LiteLLM at vLLM and give it a master key. After this step, no client
calls vLLM directly.

Apps in the cluster use the internal service URL. People's PCs use
`https://litellm.vanillax.me/v1`. For every URL and key, see [model catalog § Wiring](model-catalog.md#wiring).

The step is done when a request with `"model":"inkling-2-mini"` to the proxy URL
answers.

A client that calls vLLM directly still works, but it skips every record in
step 4. Give clients the proxy URL only.

### 3. Connect the first users

Point the chat UI and apps at the proxy. Each namespace gets the proxy key from
1Password through an `ExternalSecret`, never from a file in Git.

The step is done when Open WebUI answers a chat message.

### 4. Measure before you add the cloud

Turn on the proxy's `prometheus` and `langfuse_otel` callbacks, and load the
Grafana dashboards. Do this before step 5, so the first paid request is visible.

| Question | Tool |
|---|---|
| How many requests? How fast? Any errors? | Grafana `/d/ai-gateway-analytics` |
| Is the model server busy? | Grafana `/d/vllm-inference` |
| Are the cards hot or at full power? | Grafana `/d/gpu-overview` |
| What did one request say, and why did it go where it did? | Langfuse |

The step is done when the step 3 chat message appears in Grafana and as a trace
in Langfuse. For details, see [AI gateway and analytics](ai-observability.md).

### 5. Add the cloud model and the router

Add the cloud model to the proxy, then the `pi-auto` route. A short local
call, named the classifier, grades each request. Easy work stays local. Hard work,
stuck tool loops, oversized prompts and classifier failures go to the cloud.
Only clients that ask for `pi-auto` can reach the cloud. Every other client
stays local. For how it decides, see [model catalog § The router](model-catalog.md#the-router).

The step is done when the [two-request check](ai-observability.md#check-pi-auto-routing)
shows one local and one cloud answer, and the Pi Auto-Routing row on Grafana `/d/ai-gateway-analytics` shows the split.

!!! note "Current state: local only"
    This lab now points every `pi-auto` tier, its classifier-failure default and
    every fallback at local Inkling. The cloud model stays defined but unused,
    so the two-request check returns two local answers.

!!! warning "Cloud prompts leave the lab"
    One conversation can move between local and cloud message by message.
    Every prompt that goes to the cloud leaves this network.

### 6. Give people agents

An agent works in a loop. It asks the model, runs a tool, sends back the
result, and repeats. One task can make dozens of requests, so the router in
step 5 saves the most money here.

Use a desk agent (Pi) for coding with someone at the keyboard. Use a
background agent (Hermes) for checks, a daily digest, chat and PRs while
nobody watches. A person merges every PR. For a side-by-side comparison, see
[Pi and Hermes](pi-agent-local-dev.md).

The step is done when Pi answers "what does this repo do?" and Hermes's Status
page shows the gateway running.

Setup guides: [Pi](pi-agent-local-dev.md#pi-in-five-minutes), [Hermes in the cluster](hermes.md),
[Hermes on another cluster](hermes-other-clusters.md),
[Hermes on your PC](hermes-one-computer.md).

### 7. Run it day to day

| Task | Where |
|---|---|
| Check the local/paid split and spend weekly | Grafana `/d/ai-gateway-analytics` (Pi Auto-Routing row) |
| Find why a request went to the cloud | Langfuse, `routing_decision.cause` |
| Change models, router tiers or limits | PR to `litellm/config.yaml` |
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
| tier | The router's grade: `SIMPLE`, `MEDIUM`, `COMPLEX`, `REASONING` |
| reasoning effort | How long the model "thinks" first: off, low, medium, high, xhigh, max |
| agent | An LLM that can also run tools |
| Pi | A terminal coding agent from [pi.dev](https://pi.dev). Not Raspberry Pi |

## Rules that keep it safe

- Use one model server. Here that is vLLM. Do not add Ollama beside it.
- Give each graphics card to one app at a time.
- Make every client call the proxy, never the model server.
- Keep private work on the local model. Every default route is local; avoid `pi-flash` and `pi-direct-openrouter`.
- Change everything through Git and ArgoCD. Do not edit the cluster by hand.
