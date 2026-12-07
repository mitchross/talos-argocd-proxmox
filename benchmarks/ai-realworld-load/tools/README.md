# Comparing the two GPU models (`compare_models.py`)

`compare_models.py` sends the same fixed prompts to each LiteLLM model and
saves the timings and answers side by side. By default it compares
`qwen3.8-27b` (vLLM) with `qwen3.8-flash-next` (Strata). With `--baseline` it
puts a saved run next to a live one, for a model that is no longer served.

The prompts are in `../workloads/compare-prompts.json`:

| id | What it tests |
|---|---|
| `short-chat` | short answer, 256 output tokens |
| `prefill-8k` | ~8K-token prompt with a hidden code to recall (prefill speed) |
| `coding` | a Python function plus unit tests |
| `reverse-engineering` | explain a short x86-64 routine and write its inverse |

Every request gets a unique first line, so neither engine can answer from
its prefix cache. Both models get the same sampler and thinking setting.

## Run it

Needs Python 3 only (no packages). Run it when nothing else is using the
models: Strata serves one request at a time, so other traffic queues ahead of
yours and inflates TTFT.

```bash
export LITELLM_API_KEY=...            # the LiteLLM master key (1Password: litellm/master_key)
# In the cluster (Hermes, a pod): the Service URL. From the LAN: https://litellm.vanillax.me/v1
export LITELLM_BASE_URL=http://litellm-service.litellm.svc.cluster.local:4000/v1

python3 benchmarks/ai-realworld-load/tools/compare_models.py                       # all prompts, both models
python3 benchmarks/ai-realworld-load/tools/compare_models.py --repeats 3           # medians over 3 runs
python3 benchmarks/ai-realworld-load/tools/compare_models.py --only short-chat --models qwen3.8-27b
python3 benchmarks/ai-realworld-load/tools/compare_models.py --thinking medium     # default: thinking off
```

## Compare with a saved baseline (vLLM parked)

During the Strata two-card test vLLM runs at 0 replicas, and `qwen3.8-27b`
falls back to `deepseek-flash`, so a live `qwen3.8-27b` run would measure the
wrong model. Compare Strata with the FP8 TP=2 vLLM runs saved before the test
(2026-11-03, thinking off, all four prompts, nothing else running):

| Folder in `../baselines/` | Repeats |
|---|---:|
| `2026-11-03-qwen3.8-27b-fp8-tp2/` | 1 |
| `2026-11-03-qwen3.8-27b-fp8-tp2-r3/` | 3 (medians) |

The model vLLM serves today (int4 AutoRound on vLLM 0.34.0) has its own run,
`2026-11-25-qwen3.8-27b-int4-tp2-r3/`. Its `README.md` lists the settings.

```bash
cd benchmarks/ai-realworld-load
python3 tools/compare_models.py --models qwen3.8-flash-next --repeats 3 \
  --baseline baselines/2026-11-03-qwen3.8-27b-fp8-tp2-r3/results.json
```

The baseline's rows show as `qwen3.8-27b (baseline)` and are not re-run;
`results.json` keeps them under `baseline_results`. The script warns when the
baseline used other settings (repeats, seed, prompt file or prompt texts) and
stops on a different `--thinking`. `--baseline` can be given more than once.

## Output

Results go to `benchmarks/ai-realworld-load/runs/<UTC time>_compare/`
(git-ignored), or to `--out <dir>`:

- `results.md`: one table row per prompt and model, then the answers in a
  table with one column per model.
- `results.json`: run settings, the summary table, the answers keyed by
  prompt and model (`side_by_side`), and every raw run.

The script exits 1 when any request failed.

## What the numbers mean

| Column | How it is measured |
|---|---|
| TTFT s | request sent to the first streamed token (reasoning or answer), seen by this client |
| Prefill tok/s | prompt tokens / TTFT; includes the LiteLLM hop and any queueing |
| Decode tok/s | output tokens / time between the first and last streamed token |
| Total s | request sent to stream closed |
| Prompt / Output tok | the engine's own `usage` block |

These are client-side numbers through the gateway, so compare the two models
with each other, not with server-side figures from vLLM's `/metrics`. One run
per prompt is noisy; use `--repeats 3` before drawing conclusions. If you
change the prompt file, old results are no longer comparable.

## Several requests at once (`concurrency_probe.py`)

`concurrency_probe.py` sends C different requests at the same moment and
reports total tok/s, per-request decode tok/s and TTFT (which includes the time
a request waits in the server's queue). Use it to size an engine's parallel
slots. Strata with one slot:
[`baselines/2026-11-03-strata-concurrency-parallel1`](../baselines/2026-11-03-strata-concurrency-parallel1/results.md).

```bash
kubectl -n strata port-forward deploy/strata-server 18080:8080
python3 benchmarks/ai-realworld-load/tools/concurrency_probe.py --base-url http://127.0.0.1:18080/v1 \
    --model qwen3.8-flash-next-iq3_s --levels 1,2,4,8 --rounds 2 --max-tokens 256
```

## Hard-task suite (`hardbench.py`)

`hardbench.py` runs the same 12 hard tasks against any OpenAI-compatible server (vLLM, llama.cpp, LiteLLM). It grades
the replies offline and compares arms. There are two task kinds:

- 7 `files` tasks (repo, race, code): the model rewrites files, and hidden `unittest` tests run in a temp dir with a
  timeout.
- 5 `answer` tasks (logs, k8s): the model gives one exact `ANSWER:` line.

Tasks live in `../workloads/hardbench/tasks/` and arm files in `../workloads/hardbench/arms/`. The plan and the risks
are in [ROADMAP.md](../ROADMAP.md).

```bash
cd benchmarks/ai-realworld-load
python3 tools/hardbench.py selftest                 # offline: every grader against its reference and wrong answers
python3 tools/hardbench.py list                     # tasks, prompt size, suite hash
python3 tools/hardbench.py run --arm workloads/hardbench/arms/looped-t3.json --out runs/hardbench/looped-t3.json
python3 tools/hardbench.py run --arm ARM --out OUT --no-grade && python3 tools/hardbench.py grade OUT  # grade elsewhere
python3 tools/hardbench.py compare runs/hardbench/stock-control.json runs/hardbench/looped-t3.json
```

How a run behaves:

- **Identity first.** `run` refuses (exit 2) when the server's model list, its reported context or the pod env do not
  match the arm's `expect`.
- **Recording.** It sends one request at a time, seed-major, and rewrites the result file after each one. `--resume`
  retries errored rows.
- **Errors.** A request error never counts as a task failure; it leaves the arm INCOMPLETE.
- **Effort.** Set it only with `effort` and `effort_via`. `request` extras may not touch model, budget or seed. Any
  effort or thinking field they carry (`reasoning_effort`, `reasoning.effort`, `chat_template_kwargs.*`,
  `enable_thinking`, `thinking`) must agree with the arm's effort and with each other, or `run` refuses. An effort
  field must be absent or exactly the arm's effort string; null counts as a contradiction. Thinking switches must be
  JSON booleans. `reasoning` keys other than `effort`, `thinking_budget` (top level or in `chat_template_kwargs`), and
  effort or thinking keys under `extra_body` are refused because hardbench can't check them. `chat_template_kwargs`
  must be a JSON object.

What each row records:

- client timings: `ttft_s`, `ttfa_s`, `decode_tps`, `prefill_tps`;
- `cached_tokens` and `reasoning_tokens`;
- vLLM prefix-cache counter deltas, or llama.cpp `timings`;
- DCGM energy per row.

Server data is shared with other traffic and labelled `shared`.

How `compare` reports:

- **Blocking.** It exits 2 on any mismatch. That covers suite hash, seeds, the effective effort read from the real
  request body, `max_tokens`, `request`, missing
  or errored rows, and same labels. Different context, engine or quant also block unless named in `--allow-diff`.
- **Statistics.** It prints a sign test over tasks and an optimistic McNemar test over the 36 pairs.
- **Verdict.** The outcome is only `better`, `worse` or `inconclusive`.

Grading runs model-written code. Each task runs under `unshare -rn`, so it has no network, and inside a temp dir with
a timeout and a process-group kill. Pass or fail comes from a result file written by `hardbench_runner.py`, never from
the code's own output. If `unshare` cannot create a user namespace (the Hermes pod cannot), grading refuses to run.
Pass `--allow-unsandboxed` to grade anyway, with network access. None of this stops code that sets out to escape:
it can still write outside its temp dir. Grade untrusted models with `run --no-grade`, then run `grade` in a
throwaway container.
