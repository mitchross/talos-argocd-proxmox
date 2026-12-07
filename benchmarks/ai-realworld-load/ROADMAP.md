# Benchmark roadmap (status checked 2026-12-06)

Production stays on vLLM: stock Qwen4-35B-A3B W4A16, TP2, MTP. Nothing in this directory switches engine or deploys.
Every quality comparison below uses `hardbench` (see [tools/README.md](tools/README.md#hard-task-suite-hardbenchpy)),
the same suite hash and seeds 1 to 3. Never tune a task on seeds 1 to 3.

## LoopedQwen v1.0: now

- Record `stock-control`, `looped-t2` and `looped-t3` (arm files in `workloads/hardbench/arms/`) as test windows allow.
  `looped-t1` is optional.
- The v1.0 adapter is under-trained: `jasontitus/loopedqwen#7` is open and the maintainer agreed. Expect no gain.
  Record the result either way.
- Then run `hardbench.py compare runs/hardbench/stock-control.json runs/hardbench/looped-t2.json runs/hardbench/looped-t3.json`.

## LoopedQwen v2 / v2.1: tracked

- Checked:
  - TP support is merged in `loopedqwen` as `1758272` (PR #9).
  - v2 preset `b81dced` and v2.1 recipe `e70db3b` exist.
  - The HF adapter repo is still at the pinned `7b08957d`, so there is no v2 checkpoint yet.
  - PR #10 was closed unmerged. It reported one third-party run (TP2 + MTP1 on SM80 cards) where T=1 and T=3 both scored 57/64.
- UNVERIFIED:
  - whether `1758272` is in `loopedqwen-next`, the repo this cluster pins (`@4345f541`);
  - recurrent MTP on SM86;
  - any v2 quality gain.
- Plan: when a v2 checkpoint ships, pin it by SHA and rerun the same suite hash and seeds as `looped-v2-t3`. Then run
  `compare stock-control looped-t3 looped-v2-t3`.

## GSQ-RCO GGUF on llama.cpp: future single-3090 candidates

- Candidates: `ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF`, IQ3_XXS first, then IQ3_S.
- Model card (checked):
  - IQ3_XXS is 3.25 bpw and takes 14.03 GB on the GPU; IQ3_S is 3.50 bpw and takes 15.11 GB.
  - The n-gram table is a separate GGUF that lives in host memory: BF16 is 40.96 GB, Q8_0 is 21.76 GB.
  - The MTP layer (Q4_K, 0.49 GB) loads only for speculative decoding.
  - llama.cpp Qwen4 support merged on 2026-12-03 (`ggml-org/llama.cpp#33626`).
- UNVERIFIED on our hardware:
  - the card's claimed 99.6% / 99.1% quality recovery;
  - its 1.1 to 1.3x MTP gain, which was measured on one H200 with three prompts;
  - whether 131072 context leaves enough KV room in 24 GB.
- Open questions, each UNVERIFIED:
  - concurrent serving with parallel slots, and MTP with slots;
  - prefix caching on the hybrid layers;
  - n-gram placement in host RAM (the vLLM pod's limit is 64 GiB);
  - compatibility with trained recurrent adapters (the plugin is vLLM-only today).
- Order when picked up:
  1. Boot one card at a fixed context.
  2. Run a hardbench arm (start from `arms/llamacpp.example.json`) and compare it against stock with
     `--allow-diff engine,quant`.
  3. Run `concurrency_probe.py` for slots.
  4. Test the cache, then MTP.
- Always run it as a parked or separate endpoint. Never replace prod with it.

## Risks

1. Model-written code runs wherever `run` grades it. A temp dir, timeout, rlimits and a write allow-list are not a security
   boundary; in the Hermes pod the service-account token is readable. Use `--no-grade`, then run `grade RESULT.json`
   somewhere disposable.
2. Hardness cannot be proven offline. The `--seeds 0` pilot and the ceiling/floor counts are the only checks.
3. Statistical power is low by design: 12 tasks × 3 seeds. The suite can show a large gain or loss, not a small one.
   Do not add stronger claims.
4. The server is shared. Timings, cache counters and power include other apps' load, and DCGM scrape spacing makes
   per-request energy coarse.
5. A run is 36 requests of up to 16,384 output tokens, so at T=3 it can take hours of a test window. Use `--resume`
   after an interruption.
6. Each task is a single turn, and a format slip counts as a failure (reported separately). Seeds are replicates,
   not determinism.
7. `reasoning_tokens`, `cached_tokens` and llama.cpp field names (`/props`, `/slots`, `timings`) vary by engine. The
   llama.cpp adapter is UNVERIFIED: it is tested against fixtures only, never a live server.
8. The tasks are public, so later models may have seen them. Compare only arms recorded on the same suite hash.
