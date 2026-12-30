# llama.cpp AMD (RX 6800 utility tier)

Runs **NVIDIA Cascade-3 30B-A3B** (`nemotron-cascade-3-30b-a3b`, released Dec 18, 2026) on the AMD Radeon RX 6800 (16 GB VRAM) using stock upstream `llama.cpp` with Vulkan (Mesa RADV).
It sits behind **Bifrost** as provider `llamacpp-amd` so agentic background jobs (starting with Hindsight) stay off the RTX 3090.

## Why this model

| Property | Value |
|---|---|
| Model | `PatriotOSS/Patriot-Nemotron-Cascade-3-30B-A3B-GGUF` (`Patriot-Nemotron-Cascade-3-30B-A3B-MXFP4_MOE.gguf`) |
| Architecture | 52-layer hybrid Mamba-2 (23) + MoE (23) + Sparse Attention (6), 31.6B total / 3B active, text-only |
| Disk footprint | 16.75 GiB on `/var/mnt/ai-model-cache/llamacpp-amd/` |
| Memory placement | `--n-cpu-moe 10` offloads the first 4 of 23 MoE layers (hybrid block indices `1, 3, 6, 8`, ~2.5 GiB) to host RAM and keeps 19/23 MoE layers + all 23 Mamba-2 + all 6 Attention + KV cache in RX 6800 VRAM, paired with `--load-mode none` (recommended for CPU tensor overrides) and `--threads 16` (avoids 30-vCPU SMT oversubscription). Avoids dynamic `--moe-cache` RDNA2 crash bug `#34225`. |
| Context and slots | 131,072 tokens shared across 4 parallel slots (`q8_0` KV cache) |
| Sampler | `--temp 0.6 --top-p 0.95 --top-k 0 --min-p 0.05 --repeat-penalty 1.05 --dry-multiplier 0.8 --dry-penalty-last-n 1024` (non-thinking defaults plus DRY penalty to stop 4-bit Mamba-2 JSON repetition loops when `enable_thinking: false`) |
| Backend | `ghcr.io/ggml-org/llama.cpp:server-vulkan-b13681` (pinned digest, Mesa RADV `NAVI21`) |
| Endpoint | `http://llamacpp-amd-service.llamacpp-amd.svc.cluster.local:8080` (via Bifrost as `llamacpp-amd/nemotron-cascade-3-30b-a3b`) |

Cascade-3 is built for multi-step tool calling, supports `"enable_thinking": false` cleanly with zero `<think>` leakage, and uses a tiny Mamba-2 hybrid KV cache so long Hindsight `reflect` prompts (24K to 38K tokens) fit with room to spare.

## Rollout note

By default Hindsight runs high-volume `retain` and `consolidation` on `llamacpp-amd/nemotron-cascade-3-30b-a3b` through Bifrost with thinking disabled, while `reflect` and mental-model refreshes use RTX 3090 Muse 1.5 (`max_concurrent: 1`, `reasoning_effort: low`).
[ChatGPT plan sign-in](../../../docs/domains/ai-gpu/model-catalog.md#opt-in-to-luna-for-hindsight-extraction) moves only extraction to Luna at startup.
Check structured output, consolidation failure rates, and prefill/decode speeds before moving more workloads or adjusting `--n-cpu-moe`.

## Rollback

Restore Hindsight's Muse configuration or revert this PR to return to `gemma-4-12b-qat`. The RTX 3090 (`llamacpp-nvidia`) is untouched.
