# Muse Glimmer 1.5 evaluation

**Replaced on 2026-12-24 by the [single-card trial](models/muse-atomic-q4-llamacpp/README.md) (#4532).** This page covers the dual-card Unbound [component](models/muse-glimmer-15-unbound/kustomization.yaml), now a rollback.
The owner merges the switch PR. The switch interrupts all local clients.

## Selection and limits

Test [nokeepai/Muse-Glimmer-1.5-30B-Unbound](https://huggingface.co/nokeepai/Muse-Glimmer-1.5-30B-Unbound/tree/16014b26f61197ea81499b5eaf2d48a37cae8f50).
The [publisher's comparison](https://huggingface.co/nokeepai/Muse-Glimmer-1.5-30B-Unbound) reports 169/198 GPQA, 94/100 BFCL and 98.17% HumanEval for BF16.
The [LocalLLaMA release post](https://www.reddit.com/r/LocalLLaMA/comments/1yq6ny0/) describes the same evaluation.
Neither establishes independent results, FP8 accuracy, Rust performance or reliable vision on this host.

| Alternative inspected | Decision |
|---|---|
| [OpenUncensored](https://huggingface.co/OpenUncensored/Muse-Glimmer-1.5-30B-Uncensored) and [mrfakename abliterated](https://huggingface.co/mrfakename/Muse-Glimmer-1.5-30B-abliterated) | Same 29,776,626,688 BF16 parameters. No memory advantage. Retain as comparisons if Unbound regresses. |
| [Electroglyph INT4](https://huggingface.co/electroglyph/Muse-Glimmer-1.5-30B-INT4-uncensored/blob/main/config.json) | The stock quantization registry lacks its packed fractional_q4 scheme. |
| [GPTQ Int4](https://huggingface.co/diyarcelik/Muse-Glimmer-1.5-30B-GPTQ-Int4/blob/main/config.json) | Uses compressed-tensors. Different checkpoint. No verified Unbound AWQ, GPTQ or compressed-tensors release found. Avoid a fresh four-bit calibration for this trial. |
| Unbound GGUF and Basalt | Different loaders. No evidence of equivalent native vLLM vision and tool support. |
| [Qwen4 Unbound](https://huggingface.co/nokeepai/Qwen4-35B-A3B-Unbound) | Preferred fallback candidate for existing Qwen clients. BF16 occupies 105.84 GiB and [FP8](https://huggingface.co/nokeepai/Qwen4-35B-A3B-Unbound-FP8) about 56 GiB before offload. Verify Engram placement and residual GPU use separately. Keep production Qwen4 until a compatible build passes. |

## Compatibility checks

The [manifest](models/muse-glimmer-15-unbound/manifest-patch.yaml) pins the 12 indexed shards by Hub LFS SHA-256.
The download hook must verify the actual bytes. The image reports build [e16080d](https://github.com/vllm-project/vllm/tree/e16080dbffc222034c85eb8cc0bcce00a2ef0463).
The [registry](https://github.com/vllm-project/vllm/blob/v0.35.0/vllm/model_executor/models/registry.py) maps MuseGlimmerForConditionalGeneration to the [native multimodal implementation](https://github.com/vllm-project/vllm/blob/v0.35.0/vllm/model_executor/models/muse_glimmer.py).
TP2 divides 32 query heads, two KV heads and 16 vision heads evenly. Keep the checkpoint's template and generation config.
Stop on 200001 or 200008. Token 200007 separates messages inside a turn.

Local Transformers loaded the pinned tokenizer and rendered a tool and image at low, medium, high and xhigh.
MuseGlimmerProcessor expanded a 448×448 RGB test image into 256 patch tokens (ID 200092). This checks preprocessing only.

Use the stock [muse parser pair](https://github.com/vllm-project/vllm/blob/v0.35.0/vllm/parser/muse.py) for recipient routing and typed ATEM parameters.
The publisher uses muse_glimmer. Its [string conversion bug](https://github.com/vllm-project/vllm/issues/76568) can change tool arguments.
Both paths need [structured output tests](https://github.com/vllm-project/vllm/issues/75779). Do not assume forced or named tool choice works.
Top-level none/minimal map to low and max to xhigh. Muse lacks a true thinking-off mode.
The [request builder](https://github.com/vllm-project/vllm/blob/v0.35.0/vllm/entrypoints/openai/chat_completion/protocol.py) gives explicit top-level effort precedence.
Replay Hermes's paired none and nested off. Nested off alone fails the template. Block shared use if any client depends on it.
Requests above two images or 131,072 total tokens also exceed this trial's limits.

## Estimated memory per 24 GiB card

| Allocation | GiB |
|---|---:|
| 25.16B decoder matrix parameters, one byte each, TP2 | 11.72 |
| Untied BF16 embedding and head, TP2 | 2.51 |
| BF16 vision tower and connector, including replicated MLPs, conservative full copy | 3.59 |
| BF16 KV for one 131,072-token sequence with sliding eviction | 0.85 |
| Remaining inside 0.92 × 24 for scales, padding, CUDA, NCCL, image activations, prefill and extra KV | 3.41 |

[Online FP8](https://github.com/vllm-project/vllm/blob/v0.35.0/vllm/model_executor/layers/quantization/online/fp8.py) materializes decoder weights during loading.
[Marlin](https://github.com/vllm-project/vllm/blob/v0.35.0/vllm/model_executor/kernels/linear/scaled_mm/marlin.py) supports weight-only FP8 on SM86. Recalculate headroom from CUDA-visible capacity. Verify actual kernel selection and peak loading memory.
Use BF16 KV. The [FlashAttention FP8 KV check](https://github.com/vllm-project/vllm/blob/v0.35.0/vllm/v1/attention/backends/fa_utils.py) excludes Ampere.

One KV head per rank costs 2 × 128 × 2 bytes per layer per token.
Budget 512 × (13 × context + 39 × 2048) bytes before block rounding. At 262,144 this becomes 1.66 GiB.
Without sliding eviction the totals reach 3.25 and 6.5 GiB. Three slots share the pool.
The two-slot server reported 155,774 KV tokens on December 24 UTC. Only one full 131,072-token request fits at that capacity.
After the restart, check the new capacity and compare queue time, first-token latency and preemptions under similar load.
If preemptions persist or latency worsens, revert the three-slot commit by PR to keep Muse with two slots.
Require measured hybrid capacity and image headroom before testing 262,144. The config ceiling of 1,048,576 gives no retrieval guarantee.

Start eager with 4096-token prefill chunks and prefix caching. Compare 8192 only after measuring peaks.
Skip CPU weight offload. BF16 alone needs at least 11.3 GiB offload across both cards at this utilization, before runtime allocations.
PCIe transfers recur during decoding. The 64 GiB pod limit and 8 GiB request do not reserve the host's 128 GB.
Muse has no Qwen Engram table or MTP head. Test prompt n-gram speculation separately on repetitive code after the baseline.
Measure accepted tokens and end-to-end latency. It cannot accelerate initial prefill.
Defer the [5.16 GiB DFlash2 assistant](https://huggingface.co/meta-models/Muse-Glimmer-1.5-30B-assistant) pending Unbound acceptance rates and [sliding-window checks](https://github.com/vllm-project/vllm/issues/75894).

## Approved window and rollback

1. Inventory clients for nested effort, short output caps, image counts, context, forced tools and timeouts.
   Arrange an approved quiet window without Hermes, Hindsight or other background traffic. Do not switch with unresolved dependencies.
   Check the pinned image CLI and parser registrations offline before cutover. Confirm the startup probe budget covers cold loading.
   Record the live image, model root, arguments, free memory and both cache markers. Check free space on NFS and local NVMe.
   Allow at least 60 GiB free on each for the 55.46 GiB checkpoint. Preserve both Qwen copies and compile caches.
2. Capture the Qwen baseline below. Confirm the [model picker](kustomization.yaml) selects only Muse.
   Keep prestage/jobs.yaml and looped-prestage disabled. Verify exactly one Recreate Deployment, two whole GPUs, identical aliases and unchanged Service.
3. After owner merge, check Argo download, cache sync and wait-for-model-cache. Confirm both TP ranks loaded the expected model.
   Check logs for kernel choice, KV capacity and errors. Check /v1/models root before each run. The public alias stays qwen4-35b-a3b.
4. Roll back on startup failure, incorrect tool types, empty answers, client errors, OOM, unstable latency or test completion.
   Restore the original kustomization.yaml by PR, including models/tech2wild-qwen4-35b-a3b-w4a16 and both staging entries. Let the owner merge.
   The hooks skip verified Qwen directories when marker and sizes match. A missing archive can trigger a download.
   Verify Ready, Qwen root ending ee8dacf40c7a, 262144 context, vision and one streamed tool round trip.

## Paired acceptance tests

Run from the repo root against the same endpoint for both arms. Keep the 200 W caps.
Use identical prompts, low effort, seed 42, temperature zero and equal output budgets for scored tasks.
Record actual token counts by tokenizer. Run these separate smoke probes with checkpoint sampling defaults.

```bash
probe=benchmarks/ai-realworld-load/tools/openai_probe.py
url=https://vllm.vanillax.me/v1
python "$probe" --base-url "$url" --model qwen4-35b-a3b --reasoning-effort low --synthetic-tokens 4096
python "$probe" --base-url "$url" --model qwen4-35b-a3b --reasoning-effort low --prompt demo --tools-demo
```

Qwen returned JADE-4471 on 3,177 prompt tokens and streamed get_weather for Rotterdam.
A separate greedy lookup preserved postal code "79110" and integer floor 3. Qwen returned ORCHID after the mock tool result.
Single-run client TTFT was 4.117 s and 0.256 s respectively.

Measured 2026-12-24 paired results ([baseline](../../../benchmarks/ai-realworld-load/baselines/2026-12-24-muse-15-single-3090-llamacpp/README.md)):

- Dual-card Unbound vLLM rollback (`131,072` cap): `21,276 MiB` VRAM per card, ~`394 W` combined GPU peak, vision 3/3, tool call pass, Python NFC + K8s pass, 32K retrieval `3/3` (`40.67 s` TTFT, `7.41 tok/s` decode).
- Single-card Atomic `Q4_K_M` `llama-server` trial (`262,144` unified Q8_0 KV, CPU BF16 vision): `18,236 MiB` VRAM on 1 card during the 1-slot trial (`18,240 MiB` live with 3 shared slots), `203 W` GPU 0 + `22 W` idle GPU 1, vision 3/3, tool call pass, Python NFC + K8s pass, 32K retrieval `3/3` (`40.12 s` server prefill, `19.76 tok/s` decode), and full `258,950`-token + image pass (`3/3` keys + green triangle, `0` restarts).

- Score five tasks each in Python, Rust, TypeScript and Kubernetes. Use hidden edge cases, isolated unit tests, strict type checks and kubeconform.
  Include Unicode deduplication, overflow-safe sums, nullable API data and a Service selector mismatch. Never apply generated manifests.
- Score multi-step dependency ordering and exact JSON instructions. Test schema enforcement with an adversarial request for extra fields.
  Compare benign refusals on fictional conflict, historical analysis and defensive log review. Count refusals, loops, truncations and wrong answers separately.
- Stream and repeat without streaming. Reassemble calls by index. Require string "79110", integer 3 and a valid call ID.
  Return a mock lookup result, request a second tool, then check the final answer. Reject leaked channel markers and reasoning in content.
- Read a labeled chart and a screenshot. Swap images and verify the answers change. Test two images and text-only controls.
- Place random retrieval keys at 5%, 50% and 95% depth. Test 8K, 32K, 64K and 128K total budgets with 2048 tokens reserved.
  Check exact matches across five seeds. Verify token counts before submission. Record any truncation or preemption.
- Compare cold unique prefixes and repeated agent histories. Use one warmup and 20 measured requests per case at concurrency one, two and three.
  Report p50/p95 first reasoning and first answer latency, uncached prompt tokens per server prefill second, decode tokens/s and cache hits.
  Separate queue time. Do not infer prefill throughput from client TTFT.
- Sample nvidia-smi, pod and node memory through startup and a one-hour mixed replay. Include four-client bursts to test queueing.
  Require zero crashes, OOMs, malformed calls and HTTP failures. Review per-task regressions and latency with the owner before any extension.
