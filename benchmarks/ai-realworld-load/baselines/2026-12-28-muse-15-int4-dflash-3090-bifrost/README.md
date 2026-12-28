# Muse Glimmer 1.5 30B INT4 + DFlash 2 on 1x RTX 3090 (2026-12-28)

A `compare_models.py` run against the active single-card `llama-server` deployment routed through Bifrost (`https://bifrost.vanillax.me/v1`).

## What was running

Read from the live pod, `nvidia-smi`, and Prometheus on 2026-12-28.

| Setting | Value |
|---|---|
| Model | `Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf` + `Muse-Glimmer-1.5-30B-Uncensored-LoRA.gguf` + `dflash-Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf` (`--spec-type draft-dflash2 --spec-draft-n-max 7`) + `mmproj-Muse-Glimmer-1.5-30B-INT4.gguf` on CPU, served as `llamacpp-nvidia/muse-glimmer-1.5-30b-uncensored` |
| Engine | `ghcr.io/ggml-org/llama.cpp:server-cuda-b13681` (pinned by digest) |
| GPU | 1x RTX 3090 (direct motherboard slot, no riser), 200 W cap, driver `595.112.13`, `19,398 MiB` (`18.94 GiB`) / `24,576 MiB` VRAM used |
| Context | 262,144 tokens, `Q8_0` KV cache, Flash Attention on |
| Batching | `--parallel 3 --kv-unified` (3 slots sharing the full 262,144-token pool), `--fit off`, `--no-context-shift`, `--n-predict 16384` |
| Gateway | Bifrost `v2.9.2` (`https://bifrost.vanillax.me/v1`, LAN route sets `x-bf-passthrough-extra-params: true`) |
| Effort | `--thinking low` (Muse 1.5 cannot turn thinking off; `off`/`none` returns HTTP 500) |

## `compare_models.py` medians (3 repeats, seed 1234)

| Prompt | TTFT s | Prefill tok/s | Decode tok/s | Total s | Prompt tok | Output tok | Finish | Errors |
|---|---:|---:|---:|---:|---:|---:|---|---:|
| short-chat | 0.26 | 838.5 | 68.75 | 3.61 | 218 | 232 | length,stop | 0 |
| prefill-8k | 6.38 | 917.8 | 98.80 | 7.04 | 5854 | 57 | stop (needle JADE-4471 3/3) | 0 |
| coding | 0.42 | 681.6 | 102.34 | 11.98 | 289 | 1222 | stop | 0 |
| reverse-engineering | 0.41 | 874.7 | 83.56 | 12.68 | 363 | 1088 | stop | 0 |

## Comparison vs 2026-12-24 Q4_K_M baseline

Same 4 prompts, same `--thinking low`, same seed (`1234`), same single RTX 3090 at 200 W:

| Prompt | Q4_K_M decode tok/s | INT4 + DFlash 2 decode tok/s | Speedup | Total s (old -> new) |
|---|---:|---:|---:|---:|
| short-chat | 18.64 | **68.75** | **3.7x** | 14.09 -> 3.61 |
| prefill-8k | 19.32 | **98.80** | **5.1x** | 10.12 -> 7.04 |
| coding | 18.15 | **102.34** | **5.6x** | 69.73 -> 11.98 |
| reverse-engineering | 14.04 | **83.56** | **6.0x** | 73.64 -> 12.68 |
