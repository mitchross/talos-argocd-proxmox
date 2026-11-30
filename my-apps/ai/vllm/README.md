# vLLM: Inkling 2 Mini on two RTX 3090s

vLLM runs one model on both 3090s: Thinking Machines Inkling 2 Mini. Every app reaches it as `inkling-2-mini`
through LiteLLM. LiteLLM also answers the old names `qwen3.8-27b`, `-local` and `-auto` from Inkling for now.

Qwen3.8-27B is the rollback: its components stay in `models/`, and the section [Qwen (rollback)](#qwen-rollback) keeps its settings.

## Switch models

1. Open `kustomization.yaml`.
2. Under `components:`, comment out the `ON` line and uncomment the model you want.
3. Open a PR and merge it.

ArgoCD then downloads and verifies the new model, copies it to the GPU node, and restarts vLLM.
Two active lines fail the build on purpose. A model with a different served name also needs its LiteLLM routes changed.

| Folder in `models/` | Model | Notes |
|---|---|---|
| `frozenlock-qwen3.8-27b-int4-autoround` | [INT4 AutoRound](https://huggingface.co/Frozenlock/Qwen3.8-27B-int4-AutoRound) | Qwen rollback. 19 GB. Serves `qwen3.8-27b`. |
| `qwen-qwen3.8-27b-fp8` | [Official FP8](https://huggingface.co/Qwen/Qwen3.8-27B-FP8) | Rollback. 29 GB. |
| `huihui-qwen3.8-27b-abliterated-fp8` | [Abliterated FP8](https://huggingface.co/munekazu/Huihui-Qwen3.8-27B-abliterated-FP8) | Uncensored. 31 GB. Not booted on this image yet. |
| `thinkingmachines-inkling-2-mini` | [Inkling 2 Mini](https://huggingface.co/thinkingmachines/Inkling-2-Mini) | ON. 20 GB. Serves `inkling-2-mini`. See below. |

To add a model, copy a folder. Then pin the new repo revision and file checksums in its `manifest-patch.yaml`.

## Inkling 2 Mini (active)

The `thinkingmachines-inkling-2-mini` component runs club-3090's `vllm/inkling-2-mini-dual-fast` recipe
([compose](https://github.com/noonghunna/club-3090/blob/master/models/inkling-2-mini/vllm-inkling/compose/dual/nvfp4-mxfp8/dspark.yml)).
It swaps the image to `ghcr.io/noonghunna/vllm-inkling-club3090:r2`, a community sm_86 build of an unreleased vLLM commit,
and replaces every flag and env var. Changes from the compose: TP=2 with `--disable-custom-all-reduce` always on (no NVLink),
our offline env, and its own compile-cache folders so Qwen's stay for a rollback.

Three extra Sync hooks in `prestage-inkling-jobs.yaml` staged it before the swap without touching the GPUs:

| Job | Wave | Does |
|---|---|---|
| `vllm-prestage-inkling-download` | -1 | Downloads the 20 GB checkpoint to the NAS and verifies it. |
| `vllm-prestage-inkling-sync` | 0 | Copies it to the GPU node's NVMe and writes `.verified-manifest`. |
| `vllm-inkling-preflight` | 0 | Pulls the 10 GB image to the GPU node. With no GPU, it parses our flags with the image's own `vllm serve` parser and renders a chat with one tool from the staged tokenizer. |

They read `vllm-prestage`, not `vllm-scripts`, so the serving pod keeps its spec and does not restart.
The download and copy hooks run `scripts/prestage_cache.py`, which runs `model_cache.py` but fsyncs and drops the page cache every 256 MiB:
a single 19.5 GB file streamed to NFS otherwise fills a 1 GiB hook's memory limit with dirty page cache and gets OOMKilled.
The component's manifest and the `vllm-prestage` copy are the same file, so at the swap the marker already matches and nothing is copied again.
`tiktoken/tokenizer.model` is left out because `model_cache.py` takes flat names only; the preflight shows whether `tokenizer.json` is enough.

### Inkling settings for clients

| Setting | Value | Why |
|---|---|---|
| Effort | `chat_template_kwargs.reasoning_effort`: minimal, low, medium or high | The only effort field Inkling reads. The server default is high. `none` is not off. |
| Reasoning | always on | `enable_thinking` and `preserve_thinking` do nothing. |
| Sampler | `temperature` 1.0, `top_p` 1.0, `top_k` 0, `min_p` 0 | Thinking Machines' values. No Qwen samplers. |
| `max_tokens` | 1,024 or more | Reasoning shares the budget; at 64-160 tokens the answer came back empty. |
| Slots | 8 | `--max-num-seqs 8`; each LiteLLM route caps at the same 8. |

Measured live on 2026-11-30: decode about 128-157 tok/s, first token 47 s at 128K and 107 s at 250K,
needle recall correct to 250K, one and two images answered.
Inkling always reasons and can loop, so cap `max_tokens` on agent traffic.

Rollback to Qwen: flip the picker back to the INT4 line, point the LiteLLM `inkling-2-mini*` routes back at
`openai/qwen3.8-27b` (or revert the PRs that moved clients), and restore Qwen's classifier settings.
Qwen's image, weights and compile cache stay on the node.
To remove the parked hooks, revert the PR that added them; the files on the NAS and NVMe stay until deleted by hand.

## How to reach it

- Apps: LiteLLM at `http://litellm-service.litellm.svc.cluster.local:4000/v1`. Telemetry needs this path.
- Diagnostics only: `http://vllm-service.vllm.svc.cluster.local:8080/v1`, `https://vllm.vanillax.me/v1` or `https://llama.vanillax.me/v1`.

Gateway wiring: [model catalog](../../../docs/domains/ai-gpu/model-catalog.md).

## Qwen (rollback)

These settings apply only when a Qwen component is ON. The base `deployment.yaml` holds them; the Inkling component replaces every arg.

### Settings that bite

| Setting | Value | Why |
|---|---|---|
| GPU memory | `0.90` | At startup, the log must show at least 262,144 KV tokens. Otherwise, raise it to `0.92` in Git. Never cut context. |
| Context | 262,144 tokens | This is the native limit. Going past it needs YaRN; do not enable it. |
| Slots | 16 | The KV pool, not the slot count, limits real load. |
| Attention | FlashInfer | Triton rejects FP8 KV cache on 3090s. |
| Speculation / MTP | off | Long sessions crash it (vLLM #50021). Turn it on only after a long-session test passes. |
| INT4 activations | `VLLM_HUMMING_INPUT_QUANT_CONFIG={"dtype":"int8"}` | The boot log must show `[humming-w4a8] effective activations a_dtype=int8`. |
| `VLLM_MARLIN_INPUT_DTYPE` | never set | vLLM v0.34 refuses to start with it. |
| Power | 200 W per card | Do not raise it. |

The image is `ghcr.io/mitchross/vllm-qwen38-dualfast`, built in homelab-images.
Its fixes and the reasoning template are baked in, and nothing patches at boot.

### Thinking

The Qwen server thinks by default at `xhigh` effort, with a 16,384-token cap. The cap stops Qwen from overthinking.

| Client sends in `chat_template_kwargs` | Result |
|---|---|
| nothing | thinking, `xhigh` |
| `{"enable_thinking":true,"reasoning_effort":"low"}` | short thinking (4,096 cap) |
| `{"enable_thinking":true,"reasoning_effort":"medium"}` | thinking (16,384 cap) |
| `{"enable_thinking":false,"preserve_thinking":false}` | no thinking. Also send the off sampler below. |

| Sampler | Thinking | Off |
|---|---:|---:|
| `temperature` | 1.0 | 0.7 |
| `top_p` | 0.95 | 0.8 |
| `top_k` | 20 | 20 |
| `min_p` | 0.0 | 0.0 |
| `presence_penalty` | 0.0 | 1.5 |
| `repetition_penalty` | 1.05 | 1.0 |

The thinking switch alone does not change the sampler, so send all six "off" values.
When you change `repetition_penalty`, change the server, Open WebUI and Pi together.
The Pi setup lives in the [Pi guide](../../../docs/domains/ai-gpu/pi-agent-local-dev.md).

## How the model reaches the GPU

1. A download Job saves the pinned files to the NAS (`192.168.10.133:/mnt/ai-pool/vllm`). It checks each file's size and SHA-256.
2. A cache-sync Job copies them to the GPU node's NVMe. It then writes `.verified-manifest`.
3. vLLM waits for that marker, then loads the model from local disk, offline.

Later syncs skip the re-check while the marker matches. To force a full re-check, delete `.verified-manifest` and sync.
Nothing is ever pruned, so old models stay on the NAS and NVMe.

## Check it works

```bash
kubectl -n vllm get jobs,pods
kubectl -n vllm logs deploy/vllm-server --tail=200   # look for the KV token count and DSpark
kubectl -n vllm port-forward svc/vllm-service 18000:8080
curl -fsS http://127.0.0.1:18000/v1/models
curl -fsS http://127.0.0.1:18000/v1/chat/completions -H 'Content-Type: application/json' \
  -d '{"model":"inkling-2-mini","messages":[{"role":"user","content":"What is 19 + 23?"}],"max_tokens":2048,"chat_template_kwargs":{"reasoning_effort":"minimal"}}'
```

Expect `42`. Then try one image, one tool call and each reasoning effort.
Stop if you see a hash failure, too few KV tokens, OOM or Xid errors, or broken tool or image output.
Do not turn on MTP to fix a failing setup.

Capacity history: [3090 LLM optimization](../../../docs/domains/ai-gpu/3090-llm-optimization.md).
