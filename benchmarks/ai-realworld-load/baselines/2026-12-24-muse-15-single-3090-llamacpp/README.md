# Muse Glimmer 1.5 30B Q4_K_M on 1x RTX 3090 (2026-12-24)

A `compare_models.py` run against the active single-card `llama-server` trial, paired with the 7-gate evaluation from earlier the same day.

## What was running

Read from the live pod, `GET /v1/models`, `GET /props`, and `nvidia-smi` on 2026-12-24.

| Setting | Value |
|---|---|
| Model | `AtomicChat/Muse-Glimmer-1.5-30B-Uncensored-GGUF` (`Q4_K_M`, 16.9 GB) + `mmproj-Muse-Glimmer-1.5-30B-Uncensored-BF16.gguf` (3.85 GB on CPU), served as `qwen4-35b-a3b` |
| Engine | `ghcr.io/ggml-org/llama.cpp:server-cuda-b13681` (pinned by digest) |
| GPUs | 1× RTX 3090 (GPU 0), 200 W cap, driver `595.112.13`, `18,240 MiB` (`17.8 GiB`) VRAM used. GPU 1 is idle at `1 MiB` |
| Context | 262,144 tokens, `Q8_0` KV cache, Flash Attention on |
| Batching | `--parallel 3 --kv-unified` (3 slots sharing the full 262,144-token pool), `--fit off`, `--no-context-shift` |
| Effort | `--thinking low` (Muse 1.5 cannot turn thinking off; `off`/`none` in `chat_template_kwargs.reasoning_effort` returns HTTP 500) |

## How it differs from the Qwen3.8 runs

- Single RTX 3090 on `llama-server` instead of TP=2 vLLM across both cards.
- Requests went straight to `https://vllm.vanillax.me/v1` (no LiteLLM hop; the November 25 Qwen run also bypassed LiteLLM, while the November 3 Qwen runs went through it). The header line in `results.md` was edited by hand to say so.
- Muse Glimmer 1.5 always thinks; this run used `--thinking low` instead of `--thinking off`. On `short-chat` (fixed `max_tokens: 256`), thinking used part of the cap, producing `finish: length,stop`.
- `prefill-8k` recalled `JADE-4471` (`stop ✓needle`) on all 3 repeats within the fixed 64-token cap.
- Other traffic was not blocked during the run: `GET /slots` showed 1 of 3 slots busy right before start.

## `compare_models.py` medians (3 repeats)

| Prompt | TTFT s | Prefill tok/s | Decode tok/s | Total s | Prompt tok | Output tok | Finish | Errors |
|---|---:|---:|---:|---:|---:|---:|---|---:|
| short-chat | 0.43 | 473.4 | 18.64 | 14.09 | 205 | 256 | length,stop | 0 |
| prefill-8k | 6.96 | 839.8 | 19.32 | 10.12 | 5841 | 60 | stop ✓needle | 0 |
| coding | 0.53 | 525.7 | 18.15 | 69.73 | 276 | 1270 | stop | 0 |
| reverse-engineering | 0.63 | 559.1 | 14.04 | 73.64 | 350 | 1025 | stop | 0 |

For reference, the historical 2× RTX 3090 `Qwen3.8-27B int4` vLLM run (`--thinking off`, `2026-11-25`) measured `63.21 tok/s` decode on `short-chat` and `1,477.3 tok/s` prefill on `prefill-8k`.

## Paired 7-gate single-card trial (2026-12-24, before `#4539` 3-slot switch)

Ran earlier the same day against the same weights and engine with `--parallel 1` (verdict: **single card feasible**, 7/7 gates passed). `#4539` later switched to `--parallel 3 --kv-unified`, keeping VRAM nearly identical (`18,236 MiB` → `18,240 MiB`).

Note: live client TTFT during the 1-slot trial included `88–245 s` queue wait behind background Hermes/Hindsight traffic. The table reports server-side prefill and decode timings where llama.cpp returned them.

| Gate / metric | Baseline: 2× 3090 vLLM Muse Unbound (131K, 3 slots) | Candidate: 1× 3090 `llama-server` Atomic `Q4_K_M` (262K, 1 slot) |
|---|---|---|
| Vision (red circle, blue square, reversed `[B, A]`) | PASS (`2.65–2.84 s` TTFT) | PASS (`5.80–5.98 s` 1-img, `11.68 s` 2-img CPU mmproj + prefill) |
| API (stream + `lookup_rack` tool call) | PASS (no leakage) | PASS (no leakage; initial 120 s 1-slot queue timeout cleared on retry) |
| Quality (Python NFC `dedupe_preserve_order` + K8s selector) | PASS (`py=3/3`, `nfc=True`, `k8s=True`) | PASS (`py=3/3`, `nfc=True`, `k8s=True`) |
| 8K cold (`8,903` tok) | `10.24 s` vLLM prefill / `7.87 tok/s` decode | `9.77 s` server prefill (`911.1 tok/s`) / `21.38 tok/s` decode |
| 8K warm (`8,914` tok) | `128` cached / `7.82 tok/s` decode | `8,386` cached (`94.1%`), `0.67 s` server prefill (`14.6×` faster) / `21.45 tok/s` decode |
| 32K cold (`35,117` tok) | `3/3` keys, `40.67 s` TTFT / `7.41 tok/s` decode | `3/3` keys, `40.12 s` server prefill (`875.3 tok/s`) / `19.76 tok/s` decode |
| Full multimodal window | SKIPPED (131,072 cap) | PASS at `258,950` prompt tok + green triangle PNG (`3/3` keys, `img=True`, `trunc=False`, `439.9 s` / `588.6 tok/s` prefill, `11.74 tok/s` decode, `0` restarts) |
| Queue (2 concurrent) | `ok=True`, TTFT spread `1.43 s` | `ok=True`, TTFT spread `11.42 s` (serial `--parallel 1`) |
| Peak VRAM | `21,276 MiB` × 2 | `18,236 MiB` GPU 0, `1 MiB` GPU 1 (`18,240 MiB` live with 3 slots) |
| Peak GPU power | `196.5 W` + `197.1 W` (~`394 W`) | `203.3 W` GPU 0 + `22.0 W` idle GPU 1 (~`225 W`) |
| Peak pod RAM | `11,399 MiB` | `12,964 MiB` |
