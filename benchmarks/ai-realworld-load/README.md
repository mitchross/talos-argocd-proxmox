# Real-world AI load baseline (dual vs single RTX 3090)

This benchmark answered one question: **can one RTX 3090 serve the real workload without
materially losing usable context?** The criterion was context capacity, not
tokens/sec. **It can.** See Results below.

Both baselines exclude the Deal Scout digest. It returns a 500 because of an
application bug, so it added no load and would have made the comparison
uneven.

ArgoCD does not manage this directory, because `benchmarks/` sits outside every AppSet glob. Nothing here
deploys, and the collector only reads. Runs land in `runs/` (git-ignored).

## Committed baselines

| Date | Directory | Hardware & engine | Model | Notes |
|---|---|---|---|---|
| 2026-12-28 | [`baselines/2026-12-28-muse-15-int4-dflash-3090-bifrost/`](baselines/2026-12-28-muse-15-int4-dflash-3090-bifrost/README.md) | 1× RTX 3090, `llama-server b13681` via Bifrost, 262K Q8_0 unified KV (3 slots) | Muse Glimmer 1.5 30B INT4 + AtomicChat LoRA + DFlash 2 (active) | `--thinking low`, 3 repeats, `68.75–102.34 tok/s` decode |
| 2026-12-28 | [`baselines/2026-12-28-cascade-3-30b-a3b-rx6800-bifrost/`](baselines/2026-12-28-cascade-3-30b-a3b-rx6800-bifrost/README.md) | AMD RX 6800, `llama-server b13681` Vulkan via Bifrost, 131K Q8_0 unified KV (4 slots) | NVIDIA Cascade-3 30B-A3B MXFP4_MOE (active) | `--thinking off`, 3 repeats, `--n-cpu-moe 10 --load-mode none --threads 16` |
| 2026-12-24 | [`baselines/2026-12-24-muse-15-single-3090-llamacpp/`](baselines/2026-12-24-muse-15-single-3090-llamacpp/README.md) | 1× RTX 3090, `llama-server b13681`, 262K Q8_0 unified KV (3 slots) | Muse Glimmer 1.5 30B `Q4_K_M` (baseline) | `--thinking low`, `compare_models.py` + paired 7-gate single-card trial |
| 2026-11-25 | [`baselines/2026-11-25-qwen3.8-27b-int4-tp2-r3/`](baselines/2026-11-25-qwen3.8-27b-int4-tp2-r3/README.md) | 2× RTX 3090, vLLM 0.34.0, TP=2 | Qwen3.8-27B int4 AutoRound (historical) | `--thinking off`, 3 repeats |
| 2026-11-03 | `baselines/2026-11-03-qwen3.8-27b-fp8-tp2-r3/` | 2× RTX 3090, vLLM 0.32, TP=2 | Qwen3.8-27B FP8 (historical) | `--thinking off`, 3 repeats, through LiteLLM |
| 2026-11-03 | `baselines/2026-11-03-qwen3.8-27b-fp8-tp2/` | 2× RTX 3090, vLLM 0.32, TP=2 | Qwen3.8-27B FP8 (historical) | `--thinking off`, initial run through LiteLLM |
| 2026-11-03 | `baselines/2026-11-03-strata-concurrency-parallel1/` | 2× RTX 3090, Strata | Qwen3.8-Flash-Next `IQ3_S` (parked) | Concurrency sweep |

## Baselines

| | Hardware | Model | Status |
|---|---|---|---|
| **A** | 2x RTX 3090, TP=2, PCIe/no NVLink | Qwen3.8-27B-**FP8** (Marlin weight-only) | measured |
| **B** | 1x RTX 3090, TP=1 | Qwen3.8-27B W4A16 AutoRound, INT8 `lm_head`, BF16 `embed_tokens` | measured |

Both used the **verbatim prompts in this file**. Any re-run must use them too, or the
comparison is void.

## Results

| | A: 2x3090 | **B: 1x3090** |
|---|---:|---:|
| KV pool | 313,367 | **200,826** |
| Peak resident context | 160,468 (51.2%) | **152,867 (76.1%)** |
| Preemptions | 0 | **0** |
| Prefix-cache hit rate | 97.5% | **96.3%** |
| Truncation / abort / error | 0 / 0 / 0 | **0 / 0 / 0** |
| TTFT mean | 3.808s | 4.564s |
| Prefill mean | 3.012s | 4.242s |
| TPOT mean | 0.036s | 0.038s |
| Completed requests | 122 | 141 |

**One 3090 is sufficient for this workload.** The penalty is prefill and TTFT
latency, not usable context. Full analysis and the rules that follow:
[`docs/domains/ai-gpu/3090-llm-optimization.md`](../../docs/domains/ai-gpu/3090-llm-optimization.md#one-card-or-two).

Caveat: the agent workload converged near 146K tokens of
context in B, so the run measured the pool to ~76% utilisation. Behaviour nearer the
ceiling is extrapolated.

### Baseline B configuration

```
vLLM 0.27.1 (STOCK image) · Qwen3.8-27B W4A16 + INT8 g128 lm_head · TP=1 · 1 card
--max-model-len 180000        --gpu-memory-utilization 0.972
--max-num-seqs 3              --max-num-batched-tokens 2048
--kv-cache-dtype fp8_e4m3     --language-model-only  (text-only, no vision)
--async-scheduling            max_cudagraph_capture_size 4
PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
200W/card power limit

KV capacity ceiling : 200,826 tokens   <- read from the boot log, never predicted
Max concurrency     : 1.12x @ 180,000
Weights             : 15.43 GiB   activation: 0.75  CUDA graphs: 0.45  KV: 6.50 GiB
```

### Baseline A configuration (measured at boot, not assumed)

```
vLLM 0.27.1 · Qwen3.8-27B-FP8 · TP=2 · mp · no custom all-reduce
--max-model-len 262144      (native, NO YaRN)
--max-num-seqs 3
--gpu-memory-utilization 0.92
--kv-cache-dtype fp8_e4m3   (uncalibrated, scale 1.0)
--enable-prefix-caching --enable-chunked-prefill --max-num-batched-tokens 8192
--limit-mm-per-prompt {"image": 16}
200W/card power limit

KV capacity ceiling : 313,367 tokens   <- Baseline A ceiling. Not the earlier ~291K estimate.
Max concurrency     : 1.20x @ 262,144
Weights             : 14.46 GiB/GPU   KV: 4.99 GiB/GPU   CUDA graphs: 0.46 GiB/GPU
```

**Do not change** gpu-memory-utilization, KV precision/scales, quantization, or
any other vLLM tuning during Baseline A.

### FP8 KV cache, stated accurately

> Uncalibrated FP8 KV. vLLM defaults to scale 1.0 when checkpoint scales are
> unavailable. Published vLLM accuracy work suggests this is often good,
> including strong Qwen3.5-27B long-context results, but our exact RTX
> 3090/SM86 Qwen3.8 path is not independently validated.

The retrieval sanity check in step 6 covers this. `--calculate-kv-scales` stays **off**.

### Preemption is recompute, verified in the running engine

I confirmed this by reading `vllm/v1/core/sched/scheduler.py` inside the live pod, not
from docs. `_preempt_request()` calls `_free_request_blocks()` and sets
`request.num_computed_tokens = 0`. There is no `PreemptionMode` and no
`swap_out` anywhere under `vllm/v1/`. V1 removed swap.

A preempted 262K request therefore **re-prefills from token 0** (32 chunks at
`max-num-batched-tokens 8192`). Prefix caching can recover part of the work, but
the blocks it needs are the ones evicted by the memory pressure that caused the
preemption. At 1.20x concurrency this is the most likely source of a severe
user-visible stall with no request technically failing. That is why
`report.py` prints per-event forensics, including KV% immediately before.

## Long-context prompts (Qwen vs Inkling)

`workloads/long-context-prompts.json` holds five prefill tests (about 32K,
64K, 128K, 200K and 250K tokens, 1,024 output tokens each) with a hidden code to
recall. Run it against one engine at a time, with nothing else using the cards:

```bash
cd benchmarks/ai-realworld-load
python3 tools/compare_models.py --base-url http://vllm-service.vllm.svc:8080/v1 --api-key none \
  --models qwen3.8-27b --prompts workloads/long-context-prompts.json --repeats 2 --timeout 3600
# after the Inkling swap (my-apps/ai/vllm/README.md), same Service:
python3 tools/compare_models.py --base-url http://vllm-service.vllm.svc:8080/v1 --api-key none \
  --models inkling-2-mini --prompts workloads/long-context-prompts.json --repeats 2 --timeout 3600
```

A model name containing `inkling` gets its own request profile: temperature 1.0,
top-p 1.0, top-k 0, and thinking sent as `chat_template_kwargs.reasoning_effort`.
Inkling always reasons, so `--thinking off` sends `minimal`. The text is the
same for every model and is scaled for Qwen's tokenizer; read `prompt_tokens`
per row. A prompt larger than the server's context comes back as an error row.

## What gets measured, and how honestly

| Number | Source | Tag |
|---|---|---|
| Peak simultaneous resident context | `kv_cache_usage_perc` x 313,367 | **DERIVED** (upper bound: includes prefix-cache blocks) |
| Pi peak context | `usage.input` in Pi's session JSONL | **MEASURED** |
| Perplexica peak context | histogram bucket, Pi excluded by elimination | **DERIVED** (range) |
| Deal Scout digest prompt | smallest histogram bucket; exact via `/tokenize` after | **DERIVED** |
| running / waiting / preemptions / KV% | vLLM gauges + counters | **MEASURED** |
| TTFT / TPOT / queue / prefill | histogram `_sum`/`_count` deltas | **DERIVED** (means) |
| VRAM / util / power / temp per card | `nvidia-smi` in the powerlimit DaemonSet | **MEASURED** |

vLLM's `request_prompt_tokens` buckets are coarse (…20k, 50k, 100k, 200k, Inf),
so server-side per-request sizes are **ranges**. Exact values would need
`--enable-log-requests` (a restart) or a logging proxy (changes production app
behaviour). Both are out of scope. The report never invents per-request counts from
aggregate counters.

## Run sequence

Two traps that invalidate a run, both hit in practice:

- **Restart vLLM first and verify the prefix cache is cold**
  (`prefix_cache_queries_total` and `hits` both 0). A warm cache contaminates
  the metric under test.
- **Drive long HTTP workloads from inside the cluster.** The external gateway
  terminates connections at 300s, which kills a research query mid-flight.
  `kubectl port-forward` does not work for Perplexica. It binds the pod IP, so
  forwarding to localhost is refused. A detached Job calling the service DNS avoids both.

```bash
cd benchmarks/ai-realworld-load

# 1. start collection (verifies /health first, refuses on an unhealthy server)
./tools/collect.sh start baseline-a

# 2. watch it, in a second terminal — reads only the collector's files
./tools/live.sh
```

Then launch the three workloads **close together**. All three must
overlap or the run does not test concurrency. `report.py` fails with an error if they
never do.

3. **Workload A, Perplexica.** Open <https://perplexica.vanillax.me>, select
   `Qwen 3.8 27B (vLLM, TP=2)`, and paste the Workload A prompt below.
4. **Within ~30s, Workload B, Pi.** In a clone of `mitchross/deal-scout`:
   `pi --model qwen3.8-27b` then paste the Workload B prompt.
5. **Workload C, Deal Scout digest**, once A and B are both generating:
   ```bash
   curl -sS -X POST https://deals.vanillax.me/api/digest/generate | jq '.model, .note'
   ```
   This summarises existing rows and writes one `digests` row. It does
   not mutate listings.
6. **Retrieval sanity check**, while long contexts are resident. This asks the model
   to recall something findable only deep in Perplexica's own returned context.
   In the same Perplexica thread, ask
   `Quote the exact sentence from your sources that gives the VRAM figure for the Ryzen AI Max+ 395, and name the source.`
   A confident answer citing nothing, or a number absent from the sources, is
   the FP8-KV/long-context failure mode this check looks for.
7. Tell me when all three are active. Leave the collector running until
   everything finishes.

```bash
# 8. finalise
./tools/collect.sh stop
./tools/report.py runs/<dir> --pi-session ~/.pi/agent/sessions/<deal-scout-dir>/<newest>.jsonl
```

---

## Workload A: Perplexica (verbatim; reuse for Baseline B)

```
Research Qwen3.8-27B local inference as of August 2026. Determine the practical
hardware requirements for running it as a long-context local research and coding
model. Compare 1x RTX 3090, 2x RTX 3090 over PCIe without NVLink, Ryzen AI Max+
395, Ryzen AI Max+ PRO 495, and NVIDIA DGX Spark.

Investigate Qwen3.8 itself, not merely Qwen3.6.

For every result distinguish:
- directly measured Qwen3.8 data
- same-architecture Qwen3.6 proxy data
- vendor claims
- calculated estimates
- community anecdotes

Research:
- model and quantization formats
- inference runtime
- VRAM/memory usage
- usable context length
- KV-cache format
- long-context retrieval quality
- prefill performance at large context
- decode performance
- speculative decoding/MTP
- power draw where measured
- Qwen3.8-specific bugs
- Claude Code/Codex/Pi compatibility
- whether one 24GB RTX 3090 can provide roughly 200-256K useful context without
  unacceptable quality or prefill loss
- whether dual 3090s materially improve useful context/concurrency
- current KVarN/TurboQuant/low-bit-KV developments

Use primary sources where possible, plus high-quality GitHub issues and
community measurements.

Reconcile conflicting measurements rather than picking whichever number looks
best.

Produce a detailed cited report.
```

## Workload B: Pi in `mitchross/deal-scout` (verbatim; reuse for Baseline B)

Let Pi read files on its own. Do **not** paste files into the prompt. The point
is to watch context grow naturally.

```
Perform a deep READ-ONLY architecture and correctness investigation of this
repository.

Trace the real system from scraper ingestion through normalization,
price/quantity extraction, classification, persistence, ranking/filtering,
Temporal/background processing, dashboard/API output, and local-LLM
digest/analysis.

Inspect implementation, tests, configuration, docs, git history where useful,
and representative data handling.

Pay special attention to:
- product/model numbers incorrectly interpreted as quantities
- lot/bundle/quantity inference
- false-positive deal classification
- duplicate/normalization behavior
- stale or conflicting business rules
- where deterministic logic stops and LLM judgment begins
- guards against hallucinated LLM facts/numbers
- failure/retry behavior
- places where a prior debugging fix may have created a new edge case

Run existing tests as appropriate.

Do NOT modify files.

Return the five most important correctness/architecture findings with exact
files/functions, evidence, and recommended follow-up tests.
```

## Workload C: Deal Scout digest

Real supported path, confirmed in source: `dashboard/app.py:834`
`POST /api/digest/generate` -> `generate_digest(conn)`, driven in production by
`worker/activities.js:82 generateDigest()`.

`build_digest_facts()` is pure SQL and always renders. `narrate_digest()` is the
optional LLM leg. It is **best-effort by design**, which is why the dead
`qwen3.6-27b` id produced no error for months, only silently factual digests. If
`.model` in the response is null, the LLM leg did not run and Workload C
contributed no load.
