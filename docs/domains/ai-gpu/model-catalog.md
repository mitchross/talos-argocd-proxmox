# AI model catalog

This page lists each model name a client can ask for, where that model runs,
and what it costs.

New to the stack? Read [Local AI starter kit](index.md) first.

Every client calls vLLM directly at `http://vllm-service.vllm.svc.cluster.local:8080/v1` with no key.
There is no gateway: LiteLLM is archived and Langfuse is parked with its data retained.
vLLM serves one local chat model under these names:

| Model name | Where it runs | Cost | Paid fallback |
|---|---|---|---|
| `qwen4-35b-a3b` | the two RTX 3090s | free | no, the request waits or fails |
| `qwen4-35b-a3b-local`, `qwen4-35b-a3b-auto` | the same vLLM engine | free | no, the request waits or fails |

!!! tip "In 10 seconds"
    - Qwen4-35B-A3B runs locally. Nothing overflows to the cloud: when vLLM is busy or down, requests wait or fail.
    - Hermes helpers, Hindsight, Pi and Open WebUI all share vLLM's 8 slots.
    - Only Pi's `pi-direct-openrouter` launcher reaches a paid model, by explicit choice.

Strata, a second local engine, is parked at 0 replicas.

The old names `inkling-2-mini*` and `qwen3.8-27b*` (plain, `-local` and `-auto`)
are vLLM served-name aliases for Qwen4, so a client outside this repo that was not renamed keeps working.

Speech-to-text is the OpenVINO Model Server in `my-apps/ai/whisper`, not a chat
model. Clients call it directly at
`http://whisper.whisper.svc.cluster.local:8000/v3/audio/transcriptions` with model
`whisper-large-v3-turbo` (mp3 or wav only).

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

## Paid: DeepSeek Flash (Pi opt-in only)

No cluster app, Hermes helper or Hindsight call uses a cloud model.
Only the Pi launcher `pi-direct-openrouter` reaches DeepSeek Flash, with a workstation key.
See [Pi and Hermes](pi-agent-local-dev.md#direct-openrouter).

| Property | Value |
|---|---|
| OpenRouter model | `~deepseek/deepseek-flash-latest` |
| Context | 1,048,576 tokens |
| Output | Pi deliberately caps 32,768 |
| Input | text and images |
| Reasoning | low / high / max |
| Planning estimate | $0.30/M in, $1.20/M out, $0.03/M cached |

!!! warning "Prompts leave the lab"
    Every request goes to a provider that OpenRouter selects, and it costs money.

The `latest` alias can change its target, limits and price with no Git edit.
Treat the price above as an estimate. The usage that OpenRouter bills is the
authoritative number.

The LiteLLM gateway and its `pi-auto` router are archived in `my-apps/ai/_archive/litellm`.

## Wiring

| Caller | Endpoint | Auth |
|---|---|---|
| Apps → vLLM | `http://vllm-service.vllm.svc.cluster.local:8080/v1` | none |
| Workstations → vLLM | `https://vllm.vanillax.me/v1` | none |
| Pi → DeepSeek (opt-in) | OpenRouter | `~/.pi/agent/openrouter-api-key` |
| LAN hostnames | `llama.vanillax.me`, `vllm.vanillax.me` | none; both route to vLLM |

Every declared LLM consumer calls vLLM directly: Open WebUI, Perplexica/Vane,
Presenton, Hindsight, Hermes, Home Assistant, Karakeep, ComfyUI's vision
bridge, WorldMonitor, Deal Scout, News Reader and Radar-ng. Each one asks for
`qwen4-35b-a3b` unless you change its model explicitly. vLLM needs no key, so
an app that requires a key field sends a placeholder such as `no-key`.
Hindsight extracts facts at low effort, at most 2 requests at a time, so
memory saves queue or fail while vLLM is down.

`scripts/validate-llm-direct.py` rejects a LiteLLM or Langfuse URL in app configuration.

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
