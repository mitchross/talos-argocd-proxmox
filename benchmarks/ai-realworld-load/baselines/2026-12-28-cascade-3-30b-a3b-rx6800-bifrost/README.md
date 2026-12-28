# NVIDIA Cascade-3 30B-A3B MXFP4 on AMD RX 6800 (2026-12-28)

A `compare_models.py` run against the active RX 6800 Vulkan `llama-server` deployment routed through Bifrost (`https://bifrost.vanillax.me/v1`).

## What was running

Read from the live pod and Prometheus on 2026-12-28, after PR `#4596` (VRAM offload/load mode/threads tuning) and PR `#4600` (non-thinking sampler defaults).

| Setting | Value |
|---|---|
| Model | `PatriotOSS/Patriot-Nemotron-Cascade-3-30B-A3B-GGUF` (`Patriot-Nemotron-Cascade-3-30B-A3B-MXFP4_MOE.gguf`, 16.75 GiB), served as `llamacpp-amd/nemotron-cascade-3-30b-a3b` |
| Engine | `ghcr.io/ggml-org/llama.cpp:server-vulkan-b13681` (Mesa RADV `NAVI21`, pinned by digest) |
| GPU | AMD Radeon RX 6800 (16 GB VRAM), `15.10 / 15.98 GiB` VRAM used (`~900 MiB` free) |
| Memory placement | `--n-gpu-layers all --n-cpu-moe 10 --load-mode none --threads 16` (19/23 MoE + all 23 Mamba-2 + all 6 Attention + KV cache in VRAM; first 4/23 MoE layers in host DDR4 RAM) |
| Context | 131,072 tokens, `Q8_0` KV cache, Flash Attention on |
| Batching | `--parallel 4 --kv-unified`, `--fit off`, `--no-context-shift`, `--n-predict 8192` |
| Default server sampler | `--temp 0.6 --top-p 0.95 --top-k 0 --min-p 0.05 --repeat-penalty 1.05` (overridden by `compare_models.py` request body during this run) |
| Gateway | Bifrost `v2.9.2` (`https://bifrost.vanillax.me/v1`, LAN route sets `x-bf-passthrough-extra-params: true`) |
| Effort | `--thinking off` (`enable_thinking: false`) |

## `compare_models.py` medians (3 repeats, seed 1234)

| Prompt | TTFT s | Prefill tok/s | Decode tok/s | Total s | Prompt tok | Output tok | Finish | Errors |
|---|---:|---:|---:|---:|---:|---:|---|---:|
| short-chat | 0.88 | 104.7 | 24.18 | 6.70 | 92 | 119 | stop | 0 |
| prefill-8k | 8.75 | 730.5 | 29.08 | 9.05 | 6390 | 8 | stop (needle JADE-4471 3/3) | 0 |
| coding | 0.93 | 175.8 | 23.26 | 45.56 | 163 | 1070 | stop | 0 |
| reverse-engineering | 0.95 | 257.9 | 22.47 | 37.05 | 244 | 810 | stop | 0 |

## Notes

- Background Hindsight traffic was not paused during the run. The first `short-chat` repeat saw a `7.6 s` TTFT spike (queue wait); repeats 1 and 2 ran at `0.87–0.88 s` TTFT.
- `prefill-8k` recalled `JADE-4471` cleanly on all 3 repeats (`completion_tokens: 8`, zero `<think>` leakage).
- Under steady single-slot Hindsight traffic, `llamacpp-amd` averages ~`640 tok/s` prefill and ~`39 tok/s` decode (and `970 tok/s` prefill on an isolated 11.9K-token prompt).
