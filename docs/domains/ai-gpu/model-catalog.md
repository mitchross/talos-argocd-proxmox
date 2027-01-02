# AI model catalog

Check the model name, GPU and cost before you configure a client.
Use the [illustrated model routes](../../learn/model-routes/index.md) to compare desktop subscriptions, Strata, Pi Roam and Hermes.
See the [local AI guide](index.md) for the cluster setup.

![Open WebUI sends a Muse request through Bifrost to llama-server on the RTX 3090.](../../assets/figures/chat.svg)
![By default Hindsight sends reflection through Bifrost to Muse on the RTX 3090 and extraction to Cascade-3 on the RX 6800.](../../assets/figures/memory.svg)

Most clients call **Bifrost** at `http://bifrost.bifrost.svc.cluster.local:8080/v1` (LAN: `https://bifrost.vanillax.me/v1`) with no key.
LiteLLM is archived.
Bifrost routes Muse requests to `vllm-service` (`llamacpp-nvidia` on the RTX 3090), where `llama-server` answers during the [Muse trial](#local-muse-glimmer-15-30b-trial).
Both `llamacpp-nvidia/muse-glimmer-1.5-30b-uncensored` and bare `muse-glimmer-1.5-30b-uncensored` route to the RTX 3090.

<details markdown="1">
<summary>See provider names and request formats</summary>

```mermaid
flowchart LR
    accTitle: Model routing through Bifrost
    accDescr: Clients call Bifrost using OpenAI or Anthropic Messages formats. Bifrost routes to the RTX 3090 primary model and the RX 6800 Vulkan utility model.

    Clients["Open WebUI, Pi, Hermes,\nClaude Code, and other apps"]:::input --> BF["Bifrost\nbifrost.bifrost.svc:8080"]:::runtime
    BF -->|"llamacpp-nvidia/*"| NV["RTX 3090 · llama-server\nmuse-glimmer-1.5-30b-uncensored"]:::done
    BF -->|"llamacpp-amd/*"| AMD["RX 6800 · llama-server (Vulkan)\nnemotron-cascade-3-30b-a3b"]:::done

    classDef input fill:#f4a28533,stroke:#d96b43
    classDef runtime fill:#70bcc433,stroke:#087e8b
    classDef done fill:#7bc39733,stroke:#2e8b57
    classDef waiting fill:#99999933,stroke:#666666
```

</details>

Use one of the two model IDs in the [gateway configuration](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/ai/bifrost/config.json).
The [model list check](index.md#quick-checks) shows what the gateway advertises.

| Bifrost model ID | Cluster GPU | Typical work |
|---|---|---|
| `llamacpp-nvidia/muse-glimmer-1.5-30b-uncensored` | RTX 3090 | Chat, Hermes helpers and Hindsight reflection |
| `llamacpp-amd/nemotron-cascade-3-30b-a3b` | RX 6800 | Hindsight consolidation, local extraction and optional Pi Roam chats |

Neither route automatically falls back to a paid provider. Requests can queue or fail.
A subscription sign-in in [Pi Roam](pi-roam.md#use-a-subscription) or [Hermes](hermes.md#pick-the-brain) uses a separate provider.

Cluster Strata has zero replicas. The [desktop Strata instance](../../ai-context.md#workspaces) uses the separate RTX 3090 in the PC.

Speech-to-text is the OpenVINO Model Server in `my-apps/ai/whisper`, not a chat
model. Clients call it directly at
`http://whisper.whisper.svc.cluster.local:8000/v3/audio/transcriptions` with model
`whisper-large-v3-turbo` (mp3 or wav only).

## Who owns the GPUs

| Backend | Replicas | Cards | Model | Status |
|---|---:|---:|---|---|
| `llamacpp-server` (Muse component, `llama-server`) | `1` | 1 | `muse-glimmer-1.5-30b-uncensored` | active, trial |
| `llamacpp-amd` (`llama-server`, Vulkan) | `1` | 1 (RX 6800) | `nemotron-cascade-3-30b-a3b` | active |
| `llamacpp-server` (Qwen4 or Muse Unbound component, vLLM) | off | 2 | `qwen4-35b-a3b` | rollback |
| Strata | `0` | 2 | `qwen3.8-flash-next` | parked |
| ComfyUI | `0` | 1 | image generation | parked |

The GPU node has one RTX 3090. The entries that need two cards cannot run on it; the
one-card rollback is the `muse-atomic-q4-llamacpp` component. To give the card
to another app, follow the [GPU scale-swap runbook](gpu-scale-swap.md).

## Local: Muse Glimmer 1.5 30B (trial)

| Property | Value |
|---|---|
| Engine | llama.cpp `server-cuda-b13810`, in the `muse-int4-dflash-llamacpp` component |
| Weights | Meta Muse Glimmer 1.5 30B INT4 with AtomicChat LoRA and DFlash 2 |
| Placement | one RTX 3090. The vision projector runs on CPU |
| Context | 262,144 tokens, shared by 3 slots |
| Reasoning | `low` / `medium` / `high` / `xhigh`. It cannot turn thinking off |
| Output | 16,384 tokens by default. An explicit `max_tokens` overrides it |
| Power | 200 W |
| Previous Q4_K_M baseline | `17.8 GiB` (`18,240 MiB`) VRAM on one card, `18.64 tok/s` `short-chat` decode (`--thinking low`, 1/3 slots busy before start), `94.1%` warm 8K prefix-cache hit (`0.67 s` prefill), `258,950`-token + image retrieval pass ([baseline](https://github.com/mitchross/talos-argocd-proxmox/blob/main/benchmarks/ai-realworld-load/baselines/2026-12-24-muse-15-single-3090-llamacpp/README.md)) |

One long request can use most of the shared pool. When the pool is full, the server pauses a request and recomputes it later, so it gets slower.
`off` and `none` in `chat_template_kwargs.reasoning_effort` return HTTP 500. Send `low` instead.
The [vLLM runbook](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/ai/vllm/README.md) lists every effort value that fails.

## Two-card Qwen4 reference { #rollback-qwen4-35b-a3b }

This profile needs two NVIDIA cards. The current cluster has one. Do not select this profile for a single-card rollback.

This section describes the two-card vLLM setup. It needs a second RTX 3090 in the GPU node.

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

The Huihui Qwen3.8-27B abliterated component and its custom dualfast image were removed on 2026-12-16.
The Inkling and Qwen3.8 rollbacks were removed on 2026-12-11. Git history keeps all of them.
The `-mtp1207` component is an opt-in test component with Qwen's December 7
MTP weights. It ran 114 tok/s single stream under live load, slower than production ([#4329](https://github.com/mitchross/talos-argocd-proxmox/pull/4329), [#4333](https://github.com/mitchross/talos-argocd-proxmox/pull/4333)).

The exact flags, rollout checks and rollback are in the
[vLLM runbook](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/ai/vllm/README.md).

## Paid: DeepSeek Flash (Pi opt-in only)

The Pi CLI launcher `pi-direct-openrouter` sends prompts directly to OpenRouter using a workstation key.
This route is independent of the two Bifrost models.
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
| Cluster apps | `http://bifrost.bifrost.svc.cluster.local:8080/v1` | none (LAN-only cluster) |
| Workstations (Pi, Hermes spokes, OpenAI clients) | `https://bifrost.vanillax.me/v1` | none |
| Workstations (Claude Code / Anthropic Messages) | `https://bifrost.vanillax.me/anthropic/v1/messages` | none |
| MCP gateway | `https://bifrost.vanillax.me/mcp` | none |
| Direct 3090 bypass (debug only) | `http://vllm-service.vllm.svc.cluster.local:8080/v1` or `https://vllm.vanillax.me/v1` / `https://llama.vanillax.me/v1` | none |
| Pi to DeepSeek (opt-in) | OpenRouter | `~/.pi/agent/openrouter-api-key` |

These LLM consumers call Bifrost: Open WebUI, Perplexica/Vane,
Presenton, Hindsight, Hermes, Home Assistant, Karakeep, ComfyUI's vision
bridge, Artex, Rustpit, and WorldMonitor.

Three call `vllm-service` directly. Deal Scout sends an old model name that Bifrost rejects. News Reader and
Radar-ng set the reasoning effort in `chat_template_kwargs` and cannot send the header below.

Bifrost drops `chat_template_kwargs` and other llama.cpp fields unless the request has the header
`x-bf-passthrough-extra-params: true`. The LAN route adds it. In-cluster clients send it themselves.

Most apps ask for
`muse-glimmer-1.5-30b-uncensored` unless you change its model explicitly. Bifrost needs no key in this setup, so
an app that requires a key field sends a placeholder such as `no-key`.
Hindsight uses `HINDSIGHT_API_LLM_MAX_CONCURRENT=4` with independent per-operation caps so the two GPUs do not block each other.
By default it sends `retain` (`RETAIN=1`) and `consolidation` (`CONSOLIDATION=1`) to RX 6800 `llamacpp-amd/nemotron-cascade-3-30b-a3b` with `enable_thinking: false`.
It sends `reflect` (`REFLECT=1`) and mental-model refreshes (`MENTAL_MODEL_REFRESH=1`) to RTX 3090 `llamacpp-nvidia/muse-glimmer-1.5-30b-uncensored` with `reasoning_effort: low`, `dry_multiplier: 0.8`, `dry_penalty_last_n: 1024`, and `HINDSIGHT_API_REFLECT_MAX_COMPLETION_TOKENS=16384`.
`HINDSIGHT_API_RERANKER_MAX_CANDIDATES_LOW=32` keeps low-budget recalls fast while medium and high recalls score 300 candidates.
AMD outages delay consolidation and local extraction.

### Opt in to Luna for Hindsight extraction

Hindsight checks its own [ChatGPT plan login](https://hindsight.ai/oss/developer/models) at startup.
With plan consent, `retain` sends saved content from **all banks** to OpenAI for extraction with `gpt-6-luna`.
This consumes ChatGPT plan usage. Check [usage and limits](https://chatgpt.com/settings/usage) before sign-in.
The pod uses no OpenAI API key or Hermes credentials. By default, consolidation and reflection stay local. Embeddings and reranking always stay local.

1. Wait for Argo CD to deploy the login volume. Forward the callback on a computer with a browser.

    ```sh
    kubectl -n hindsight port-forward deploy/hindsight 1455:1455
    ```

2. In a second terminal, start the login. Open the printed URL on the same computer and approve plan usage.

    ```sh
    kubectl -n hindsight exec -it deploy/hindsight -- hindsight-admin chatgpt login --no-browser --enable-plan-usage
    kubectl -n hindsight exec deploy/hindsight -- hindsight-admin chatgpt status
    ```

3. Check for `Signed in: yes` and `Plan usage enabled: yes`. Stop forwarding. Restart the Hindsight Deployment through Argo CD.
4. Check the `Hindsight retain:` startup line and verify a new test save completes.

#### Optional Luna trial for all memory operations

Keep `HINDSIGHT_LUNA_SCOPE: retain` in the Hindsight Deployment unless you can verify a small per-app allowance in [ChatGPT Usage](https://chatgpt.com/settings/usage).
Record baseline usage and check the consolidation backlog first. One concurrent request per operation still allows continuous use.
If you cannot isolate or limit Hindsight usage, keep the default.

1. Review the privacy impact. Consolidation, reflection and mental-model refresh can send stored memories and queries from all banks to OpenAI.
2. Change the value of `HINDSIGHT_LUNA_SCOPE` to `all` through Git. Argo CD rolls the Deployment.
3. Verify the `Hindsight all LLM operations` startup line. Check one save, consolidation, reflection and refresh against the test bank.
4. Compare app usage, queue growth and errors with the baseline. A provider failure after startup does not switch requests back to local inference.
5. Revert the value to `retain` through Git to end the trial. Verify local consolidation and reflection resume. Keep both GPU backends available throughout.

The 64 MiB Longhorn volume holds rotating credentials. Sign in again after volume loss. Only the database has backups.
An unusable login at startup keeps extraction local. A rejected request or exhausted allowance during operation can stall saves.
To return to AMD, run the following command and restart the Deployment through Argo CD.

```sh
kubectl -n hindsight exec deploy/hindsight -- hindsight-admin chatgpt logout
```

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

For an NVIDIA model change, revert to a known single-card configuration through a pull request.
Check the staging hooks, model list and a sample response. The AMD service uses its own deployment.
