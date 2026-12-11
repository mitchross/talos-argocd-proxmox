# AI model catalog

This page lists each model name a client can ask for, where that model runs,
and what it costs. It also explains how the `pi-auto` router grades requests
for the local model.

!!! warning "Apps no longer use the gateway"
    Every client in this repo calls vLLM directly at `http://vllm-service.vllm.svc.cluster.local:8080/v1` with model `qwen4-35b-a3b` and no key.
    LiteLLM is archived and Langfuse is parked with its data retained. The route tables and the `pi-auto`
    sections below describe the archived gateway for historical reference.

New to the stack? Read [Local AI starter kit](index.md) first.

The gateway is LiteLLM, the proxy that every client calls. It serves one local
chat model under these names, and keeps one paid model defined but unused:

| Model name | Where it runs | Cost | Paid fallback |
|---|---|---|---|
| `qwen4-35b-a3b` | the two RTX 3090s | free | no, the request waits or fails |
| `qwen4-35b-a3b-local` | the same vLLM engine | free | no, the request waits or fails |
| `deepseek-flash` | OpenRouter, outside the lab | paid | n/a; only a client that names it explicitly |
| `pi-auto` | local Qwen4, graded per request | free | no |

!!! tip "In 10 seconds"
    - Qwen4-35B-A3B runs locally. No route overflows to the cloud: when vLLM is busy or down, requests wait or fail.
    - Hermes helpers, Hindsight, Pi and Open WebUI all share vLLM's 8 slots.
    - DeepSeek Flash stays defined so overflow can be restored with a small PR. Nothing uses it by default.
    - `pi-auto` is not a separate model. It is a LiteLLM router whose tiers all run on local Qwen4.

Strata, a second local engine, is parked at 0 replicas, and LiteLLM has no
Flash-Next route. A client that still selects Flash-Next must select another
model.

The old names `inkling-2-mini*` and `qwen3.8-27b*` (plain, `-local` and `-auto`)
are LiteLLM aliases. They answer from Qwen4 with the same fallback rules, so a
client outside this repo that was not renamed keeps working.

Speech-to-text is the OpenVINO Model Server in `my-apps/ai/whisper`, not a chat
model. Clients call it directly at
`http://whisper.whisper.svc.cluster.local:8000/v3/audio/transcriptions` with model
`whisper-large-v3-turbo` (mp3 or wav only). LiteLLM's `whisper` route has no
callers and goes away when LiteLLM is retired.

## Who owns the GPUs

| Backend | Replicas | Cards | Model | Status |
|---|---:|---:|---|---|
| vLLM (Qwen4 component) | `1` | 2 | `qwen4-35b-a3b` | active |
| vLLM (Huihui Qwen3.8 abliterated component) | n/a | 2 | `qwen4-35b-a3b` and the old aliases | off; component stays in Git |
| Strata | `0` | 2 | `qwen3.8-flash-next` | parked |
| ComfyUI | `0` | 1 | image generation | parked |

Both cards belong to vLLM. Other GPU workloads stay parked. To give the cards
to another app, follow the [GPU scale-swap runbook](gpu-scale-swap.md).

## Local: Qwen4-35B-A3B

| Property | Value |
|---|---|
| Engine | stock `vllm/vllm-openai:qwen4` image, pinned by digest in the `tech2wild-qwen4-35b-a3b-w4a16` component |
| Weights | `Tech2wild/Qwen4-35B-A3B-W4A16-FP8PLE`, pinned revision: INT4 experts, Qwen's FP8 n-gram table, BF16 for the rest |
| Placement | TP=2, two RTX 3090s, no NVLink. The n-gram table stays on local NVMe (Engram `disk_offload`) |
| KV | BF16 |
| Context ceiling | 262,144 tokens |
| Concurrency | up to 8 sequences sharing the KV pool |
| Vision | up to 32 images per prompt, no video |
| Reasoning | `xhigh` / `high` / `low` / `off`. The server default is the checkpoint's `high` |
| Sampler | from the checkpoint: temperature 1.0, top_p 0.95, top_k 20 |
| Speculation | MTP, 1 token, with index sharing |
| Prefix caching | on |
| Output cap | 16,384 tokens, default and ceiling |
| Power | 200 W per card |
| Measured | 126 tok/s single stream, 489 at 8 concurrent, on a quiet run ([#4329](https://github.com/mitchross/talos-argocd-proxmox/pull/4329), [#4333](https://github.com/mitchross/talos-argocd-proxmox/pull/4333)) |

The KV pool is the GPU memory that holds the tokens of requests in progress.
All running requests share it. The 262,144-token ceiling is therefore a limit
for one request. It does not promise several full-length sessions at once.

Reasoning effort sets how long the model thinks before it answers. vLLM maps
top-level `reasoning_effort`: `minimal` becomes `none` (no thinking), `medium`
becomes `high`, and `max` becomes `xhigh`. Effort in `chat_template_kwargs` is
not mapped. Send only `low`, `high`, `xhigh` or `off` there; `minimal` or
`medium` returns an error. A request with no `max_tokens` gets 16,384 tokens.
A request that asks for more still gets 16,384.

Huihui Qwen3.8-27B abliterated stays in Git as an off component
(commented out in the vLLM kustomization). The Inkling and Qwen3.8 rollbacks were removed on 2026-12-11.
The `-mtp1207` component is an opt-in test component with Qwen's December 7
MTP weights. It ran 114 tok/s single stream under live load, slower than production ([#4329](https://github.com/mitchross/talos-argocd-proxmox/pull/4329), [#4333](https://github.com/mitchross/talos-argocd-proxmox/pull/4333)).

The exact flags, rollout checks and rollback are in the
[vLLM runbook](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/ai/vllm/README.md).

## Paid: DeepSeek Flash (defined, unused)

No route, fallback, Hermes helper or Hindsight call uses this model. It stays
in `litellm/config.yaml` so a fallback can be pointed back at it quickly.
Only a client that asks for `deepseek-flash` by name reaches it.

| Property | Value |
|---|---|
| Gateway model | `deepseek-flash` |
| LiteLLM upstream | `openrouter/~deepseek/deepseek-flash-latest` |
| Context | 1,048,576 tokens |
| Output | 943,718 upstream; Pi deliberately caps 32,768 |
| Input | text and images |
| Reasoning | low / high / max |
| Planning estimate | $0.30/M in, $1.20/M out, $0.03/M cached |

!!! warning "Prompts leave the lab"
    Every `deepseek-flash` request goes to a provider that OpenRouter selects,
    and it costs money.

The `latest` alias can change its target, limits and price with no Git edit.
Treat the price above as an estimate. The usage that OpenRouter bills is the
authoritative number.

## The router

`pi-auto` sends each request to one backend. It selects a model. It does not
split one answer across two models.

| Property | Value |
|---|---|
| Gateway model | `pi-auto` |
| Implementation | **beta** LiteLLM `auto_router/complexity_router` |
| Tiers | all four → `qwen4-35b-a3b-auto` |
| Hard tiers | `COMPLEX` and `REASONING` pin `chat_template_kwargs.reasoning_effort: high` |
| Classifier | local Qwen4, low effort, greedy, 1,024 tokens |
| Classified | every request |
| Classifier failure | `qwen4-35b-a3b-auto` |
| Stuck-task rescue | `stall_escalation_enabled`, 3 repeats in 6 tool calls |
| Manual override | `LITELLM ESCALATE` in a message bumps one tier |
| Session pin | off |
| Context escalation | off; every tier has the same 262K window |
| Advertised limits | 229,376 input plus 32,768 output |

```mermaid
sequenceDiagram
    participant C as Client (Pi)
    participant L as LiteLLM pi-auto
    participant K as Classifier (local Qwen4)
    participant Q as Qwen4 (free)
    C->>L: request, model = pi-auto
    L->>K: last 4 turns
    K-->>L: SIMPLE / MEDIUM / COMPLEX / REASONING
    alt SIMPLE or MEDIUM
        L->>Q: forward, server default effort
    else COMPLEX, REASONING, stuck, or classifier failed
        L->>Q: forward, effort pinned high
    end
    Q-->>L: answer
    L-->>C: answer (Pi still shows pi-auto)
```

### What goes where

| Tier | Model | Effort | Runs on |
|---|---|---|---|
| `SIMPLE`, `MEDIUM` | `qwen4-35b-a3b-auto` | server default: high | the two RTX 3090s, free |
| `COMPLEX` | `qwen4-35b-a3b-auto` | `high` (pinned) | the two RTX 3090s, free |
| `REASONING` | `qwen4-35b-a3b-auto` | `high` (pinned) | the two RTX 3090s, free |
| classifier failed | `qwen4-35b-a3b-auto` | server default: high | the two RTX 3090s, free |

Every tier stays on local Qwen4. `COMPLEX` and `REASONING` work, such as
debugging, root-cause hunts and architecture, pins `high` in
`chat_template_kwargs`. Qwen4's top effort there is `xhigh`. Before the local-only switch these tiers and classifier failures went to
paid DeepSeek. To restore that, point the two tiers and
`complexity_router_default_model` back at `deepseek-flash`.

### How it decides

Local Qwen4 grades each request through the `pi-classifier` route, with `low`
effort in `chat_template_kwargs`, greedy decoding and a 1,024-token budget.
Reasoning shares that budget. Low effort fits a verdict in it.

!!! note "Historical (Inkling)"
    These measurements come from the Inkling classifier, not Qwen4.
    Inkling could not turn reasoning off: Qwen's 64-token setting returned an
    empty reply for 20 of 20 test prompts. With low effort it gave a verdict for
    20 of 20, matched the expected tier for 18, repeated its answer on every
    rerun, and took 0.97 s at the median and 3.6 s at worst. Minimal effort with
    sampling flipped 2 of 10 answers between runs and once took 9.5 s, so keep it greedy.

`classification_mode: every_request` grades every request. It does not hold one
grade through a tool loop. LiteLLM rejects `stall_escalation_enabled` together
with `classification_mode: user_turn` or `session_affinity`, because a held
grade hides the tool calls that stall detection watches.

`stall_escalation_enabled` moves a task up one tier when its newest tool call
repeats, or fails, three times in the last six. With every tier on Qwen4 this
only raises the effort pin; it no longer hands the task to another model.

Include `LITELLM ESCALATE` in a message to force a one-tier bump. It picks a
stronger tier, not a specific model.

### Safety rails

| Rail | What it does |
|---|---|
| `max_tokens_from_tier_model: false` | keeps the client's 32K output cap |
| `enable_context_window_escalation: false` | every tier has the same window, so there is nothing larger to move to |
| `router_settings.fallbacks: []` | a busy or unavailable vLLM makes requests wait or fail; nothing goes to the cloud |

`qwen4-35b-a3b-auto` is the same vLLM backend as `qwen4-35b-a3b` under a second
name. No local name has paid overflow, so Open WebUI, bare `pi` and Hermes
helpers fail during a GPU outage instead of reaching OpenRouter.

Each route name has its own cap of 8 requests per LiteLLM pod. vLLM shares one
8-sequence scheduler across all of them.

The source of truth is [`_archive/litellm/config.yaml`](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/ai/_archive/litellm/config.yaml).
To see traffic live, read [AI observability](ai-observability.md).

## Wiring

| Caller | Endpoint | Auth |
|---|---|---|
| Apps → vLLM | `http://vllm-service.vllm.svc.cluster.local:8080/v1` | none |
| Workstation → gateway | `https://litellm.vanillax.me/v1` | LiteLLM key in `~/.pi/agent/litellm-api-key` |
| Gateway → Qwen4 | `http://vllm-service.vllm.svc.cluster.local:8080/v1` | local placeholder |
| Gateway → DeepSeek (unused) | OpenRouter | `litellm-secrets` `ExternalSecret` |
| Gateway → Langfuse | `http://langfuse-web.langfuse.svc.cluster.local:3000` | project keys |
| LAN hostnames | `llama.vanillax.me`, `vllm.vanillax.me` | none; both route to vLLM |

Every declared LLM consumer calls vLLM directly: Open WebUI, Perplexica/Vane,
Presenton, Hindsight, Hermes, Home Assistant, Karakeep, ComfyUI's vision
bridge, WorldMonitor, Deal Scout, News Reader and Radar-ng. Each one asks for
`qwen4-35b-a3b` unless you change its model explicitly. vLLM needs no key, so
an app that requires a key field sends a placeholder such as `no-key`.
Hindsight extracts facts at low effort, at most 2 requests at a time, so
memory saves queue or fail while vLLM is down.

A direct vLLM call does not appear in Langfuse. `scripts/validate-llm-direct.py`
rejects a LiteLLM or Langfuse URL in app configuration.

## Storage

A manifest in Git, the active model component's `manifest-patch.yaml` under `my-apps/ai/vllm/models/`, pins the
revision, size and SHA-256 of every checkpoint artifact. A download hook
writes the TrueNAS archive. A cache-sync hook verifies the archive and copies
it to local NVMe.

The serving init container requires the readiness marker and a complete file
inventory, so vLLM never starts against a partial copy. An interrupted download
resumes. A corrupt copy fails verification.

## Rollback

vLLM is the only GPU inference backend. To roll back a model or flag change,
revert the commit. The staging hooks run again against the retained cache.
