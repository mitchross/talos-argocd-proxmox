# Context and speed on the RTX 3090 { #context-and-speed-on-rtx-3090s }

How much room does a long prompt leave for the next request?
Muse shares 262,144 tokens across three slots on the cluster RTX 3090.
A slot holds one active request. A long conversation leaves less space for the others.

![One long request can occupy most of the shared context on llama-server.](../../assets/figures/context-one.svg)
![Three concurrent requests share the same 262,144-token context. Request sizes can differ.](../../assets/figures/context-shared.svg)

[Check the active configuration](model-catalog.md) · [Trace a request](index.md) · [Check the dashboards](ai-observability.md)

## Single-card Muse 1.5 trial (active)

The active INT4 profile uses the AtomicChat LoRA and DFlash 2.
The [2026-12-28 measurements through Bifrost](https://github.com/mitchross/talos-argocd-proxmox/blob/main/benchmarks/ai-realworld-load/baselines/2026-12-28-muse-15-int4-dflash-3090-bifrost/README.md)
record 19,398 MiB used and 102.34 generated tokens per second on the short coding prompt.
Those tests did not exercise images at the context limit.
Use the [local inference field guide](local-inference-field-guide.md) to check images, tool calls and shared capacity.

### Q4_K_M reference measurements

On 2026-12-24, `llama-server` (`server-cuda-b13681`) ran `AtomicChat/Muse-Glimmer-1.5-30B-Uncensored-GGUF` (`Q4_K_M`) on one RTX 3090 at the 200 W cap. The second card in that test stayed idle at `1 MiB` (~`22 W`). The BF16 vision projector ran on CPU.

| Measurement | Value |
|---|---|
| VRAM used (baseline, 3 shared slots) | `18,240 MiB` (`17.8 GiB`) of `24,576 MiB` on GPU 0 |
| KV pool | 262,144 tokens (`Q8_0`, `--parallel 3 --kv-unified`) |
| `compare_models.py` (`--thinking low`, 3 repeats) | `18.64 tok/s` `short-chat` decode, `6.96 s` (`839.8 tok/s`) `prefill-8k`, `18.15 tok/s` coding, `14.04 tok/s` reverse engineering |
| Prefix cache (8K warm, 1-slot trial) | `8,386` cached (`94.1%`), `0.67 s` server prefill (`14.6×` faster than `9.77 s` cold) |
| 32K cold (1-slot trial) | `3/3` keys, `40.12 s` server prefill (`875.3 tok/s`), `19.76 tok/s` decode |
| Full multimodal window (1-slot trial) | `258,950` prompt tokens + image, `3/3` keys + green triangle, `439.9 s` (`588.6 tok/s`) prefill, `11.74 tok/s` decode, `0` restarts |

Full numbers and the paired dual-card vLLM Muse Unbound comparison are in the [2026-12-24 baseline](https://github.com/mitchross/talos-argocd-proxmox/blob/main/benchmarks/ai-realworld-load/baselines/2026-12-24-muse-15-single-3090-llamacpp/README.md).

## How the memory works

The [GPU inventory](../../inventory/2026-12-25-gpu-and-versions.md#graphics-cards) places one RTX 3090 in the cluster and the other in a desktop.
The vLLM benchmarks below include older two-card profiles. The cluster can no longer run those profiles.

The key and value (KV) cache holds calculations the model can reuse for earlier tokens.
Check the [active model settings](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/ai/vllm/models/muse-int4-dflash-llamacpp/kustomization.yaml) before comparing benchmarks.

The following capacity figures describe the two-card vLLM benchmark. They do not apply to the active Muse server.

In that test, one request could use at most 262,144 tokens. vLLM allowed up to eight requests
at once (`--max-num-seqs 8`). They share the pool. Each one does not get its
own 262K.

Two words describe speed. Prefill is the model reading the prompt. Decode is
the model writing the answer. Long prompts cost prefill time.

## vLLM reference capacity { #current-capacity }

In the two-card benchmark, vLLM served Qwen4-35B-A3B (Tech2wild W4A16-FP8PLE) on the stock `vllm/vllm-openai:qwen4` image.
It ran TP=2 on two cards with `--gpu-memory-utilization 0.94` and 8 slots.
The recipe gave a 386K-token BF16 KV pool, with a peak of 22.4 of 24 GiB per card at 250K.
Its settings are in the [vLLM runbook](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/ai/vllm/README.md).
The values below are for the Qwen3.8-27B INT4 AutoRound rollback with 16 slots, from the vLLM startup on 2026-11-08.

| Measurement | Value |
|---|---|
| KV pool | 612,192 tokens |
| Full-length requests that fit | 2.3 × 262,144, so two |
| Aggregate speed, thinking off | 56 / 185 / 326 / 512 tok/s at 1 / 4 / 8 / 16 concurrent requests |

On the Qwen3.8 rollback, keep `--gpu-memory-utilization` at 0.90 unless startup reports fewer than
262,144 KV tokens. In that case raise it to 0.92 through Git. Do not reduce the
context ceiling to make the model fit.

The exact flags and the rollback are in the
[vLLM runbook](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/ai/vllm/README.md).

## Why 262K is the ceiling

Three limits exist: the model's native window, the configured per-request
ceiling, and the memory that vLLM allocated. **Raising a flag moves only the
second one.**

262,144 tokens is the model's native window. Going past it needs position
extrapolation (RoPE or YaRN) and a separate quality evaluation.

Raising `--max-model-len` adds no capacity. The pool is one shared token
budget, and the flag only raises the ceiling for one request. Each
`--max-num-seqs` slot also reserves a fixed recurrent-state set from that pool.

This arithmetic is for the Qwen3.8 rollback with FP8 KV only. It does not
apply to Qwen4, which uses BF16 KV.

The KV cost per token explains the pool size. Only 16 full-attention layers
build KV that grows with tokens. With four KV heads, head dimension 256 and one
byte per element:

```
16 layers × 2 (K,V) × 4 heads × 256 × 1 byte = 32 KiB/token
```

| Window | Aggregate KV needed |
|---|---|
| 262,144 | ~8 GiB (~4 GiB/card) |
| 524,288 | ~16 GiB |

Trust the pool that the engine reports at start, not this arithmetic.

Two cards give 48 GiB in total through tensor parallelism, as two separate
per-card allocations. Host RAM helps loading and transport. It does **not**
enlarge the KV pool, which lives on the GPUs.

## Capacity rules

| Rule | Why |
|---|---|
| Read the pool from the boot log line `GPU KV cache size: N tokens` | It is the only trustworthy number; predictions drift |
| On a new quantization or card layout, boot at `--max-model-len 150000` first | Read the pool, then set the real ceiling. Too high a ceiling fails start with a `ValueError` |
| Keep `--max-num-batched-tokens` at 2048 on a single card | Larger prefill chunks shrink the pool; 8192 measurably costs capacity |
| Set `PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True` above ~0.975 utilisation | DeltaNet prefill fragments the allocator without it. Do not add `max_split_size_mb` |
| Never drop `--enable-auto-tool-choice` or `--tool-call-parser` (`qwen4` on Qwen4) | Perplexica sends `tool_choice=auto` and fails silently without them |
| Watch prefix-cache hit rate, not only peak context | A collapsed hit rate shows up as multi-minute stalls on 100K+ prompts |

## Qwen4 operation on two cards { #everyday-operation }

| Do | Why |
|---|---|
| Use high reasoning by default | Qwen4's server default; `chat_template_kwargs` takes only low/high/xhigh/off |
| Keep few images in submitted history | Qwen4 takes up to 32 per prompt, but each image costs prefill |
| Keep tool outputs bounded | dumping unrelated files burns context and triggers expensive prefill |
| Run one full-length session at a time | the recipe's 386K-token pool holds one 262,144-token request; a second waits or causes preemption |
| Leave image generation parked | The two-card profile needs both GPUs. See [GPU scale-swap](gpu-scale-swap.md). |

Prefer browser DOM or text output over screenshots. Keep preserved reasoning on
for agents. A stateless chat can turn it off. Qwen4 turns reasoning off with
`off` in `chat_template_kwargs`, or with top-level `minimal`.
Sampling comes from the checkpoint: temperature 1.0, top_p 0.95, top_k 20.

Pi uses the 262K window, a 32K output budget, and automatic compaction that
reserves 49,152 tokens. The server caps output at 16,384 tokens, so Pi gets at
most 16,384 per answer. High effort can use more of that output allowance. It does
not expand context or guarantee better answers. See the
[Pi and Hermes guide](pi-agent-local-dev.md).

## Re-check capacity

For the active Muse deployment, use the [inference dashboard checks](ai-observability.md#check-the-live-queries).

**Run these commands only if the cluster returns to the two-card Qwen4 configuration.**
They read the cluster and open a local diagnostic tunnel. They do not
change the deployment, so they need no rollback.

```bash
kubectl -n vllm get deploy llamacpp-server
kubectl -n vllm exec deploy/llamacpp-server -- nvidia-smi
kubectl -n vllm logs deploy/llamacpp-server --tail=-1 | \
  rg 'Available KV|GPU KV cache size|Maximum concurrency|model loading took|MarlinFP8'
kubectl -n vllm port-forward svc/vllm-service 18000:8080
```

Then, in a second terminal:

```bash
curl -fsS http://127.0.0.1:18000/v1/models
curl -fsS http://127.0.0.1:18000/metrics | \
  rg 'cache_config_info|num_requests_running|num_requests_waiting|num_preemptions|kv_cache_usage'
```

Expect two cards, a Ready deployment, the model id `qwen4-35b-a3b`, and a pool
that admits at least one maximum-length request.

**Stop** on an out-of-memory error, a CUDA or Xid error, broken output, or
repeated preemption. Read the logs before you change a memory setting. A config
change needs a PR.

## Reference: FP8 baseline measurements

This section records an earlier configuration: official Qwen3.8-27B FP8, stock
vLLM, TP=2, FP8 E4M3 KV, native vision, speculation off. It is **not** the
active Qwen4 configuration or the Qwen3.8 INT4/W4A8 rollback. Do not use these numbers as current capacity.

### Capacity audit, 2026-09-06

The audit ran with medium reasoning requested explicitly.

| Observation | Value |
|---|---|
| GPUs | two RTX 3090s, 24,576 MiB each |
| Interconnect | PHB, no NVLink; NCCL P2P disabled |
| Power cap | 220 W per card |
| Weight kernel | `MarlinFP8ScaledMMLinearKernel` |
| Model memory | 14.46 GiB per GPU |
| Available KV | 5.07 GiB per GPU |
| Engine KV pool | 325,717 tokens |
| Concurrency at 262,144 tokens | 1.24× |

```mermaid
pie showData
    accTitle: GPU memory use in the September audit
    accDescr: Model weights took 14.46 GiB of the 24 GiB card. The cache used 5.07 GiB, workspace used 2.55 GiB and 1.92 GiB stayed free.
    title One 24 GiB card (September audit)
    "Model weights" : 14.46
    "KV cache pool" : 5.07
    "Activations and workspace" : 2.55
    "Kept free (0.92 budget)" : 1.92
```

The 3090 stores FP8 weights compactly with an Ampere-compatible weight-only
kernel. It gets no native FP8 tensor arithmetic.

A 524,288-token window exceeds this allocation. With 14.46 GiB of weights per
card, it also leaves too little workspace at the 0.92 memory budget.

### One card or two

This test compared one card with two. The single card took longer to process the prompt.

| | 2× RTX 3090 (TP=2) | 1× RTX 3090 (TP=1) |
|---|---:|---:|
| KV cache pool | 313,367 tok | 200,826 tok |
| Peak context reached | 160,468 (51%) | 152,867 (76%) |
| Preemptions | 0 | 0 |
| Prefix-cache hits | 97.5% | 96.3% |
| TTFT mean | 3.81 s | 4.56 s |
| Prefill mean | 3.01 s | 4.24 s |
| Decode mean | 0.036 s | 0.038 s |
| Power | ~236 W | 196 W |

Dropping a card removes 36% of the KV pool. The workload still fits because
the pool reached only ~76% at peak. Decode barely changes.

This test used a text-only profile at `--max-num-seqs 3`. It does not cover
vision, because the single-card run dropped the ~2.7 GB vision tower. It also
does not cover sustained load above ~76% of the pool, or more than three slots.
The harness is in `benchmarks/ai-realworld-load/`.

To change the card count, use the [scale-swap runbook](gpu-scale-swap.md).
Changing GPU passthrough alone changes nothing.
