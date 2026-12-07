#!/usr/bin/env python3
"""hardbench: an engine-agnostic hard-task suite for OpenAI-compatible servers. Stdlib only.

  hardbench.py selftest [--task ID] [--allow-unsandboxed] offline: every grader against its reference and wrong answers
  hardbench.py list                                       tasks, rough prompt size, suite hash
  hardbench.py run --arm arms/stock-control.json --out runs/hardbench/stock-control.json [--seeds 1,2,3] ...
  hardbench.py grade RESULT.json | --task ID --response FILE
  hardbench.py compare BASE.json OTHER.json [MORE.json] [--allow-diff context,engine,quant] [--md OUT.md]

Exit codes: 0 done, 1 selftest or usage failure, 2 INCOMPLETE (identity, errors, missing rows, mismatched arms).
`run` executes model-written code locally unless --no-grade: run it somewhere disposable (see ROADMAP.md, risks).
"""
import argparse, json, math, os, statistics, subprocess, sys, time, uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hardbench_engines as eng  # noqa: E402
import hardbench_grade as hg  # noqa: E402
from looped_quality_gate import AMBIGUOUS, EXIT, LIVE, broken, pod_env, served  # noqa: E402
from openai_probe import stream_chat  # noqa: E402

SCHEMA = "hardbench/1"
INCOMPLETE = EXIT["INCOMPLETE"]
SHORT_TOKENS = 16  # decode medians skip rows with fewer output tokens
NOTE = ("12 tasks x 3 seeds. p < 0.05 needs at least 6 tasks to differ, all the same way (5-0 gives 0.0625). This suite "
        "can show\na large gain or loss. It cannot prove a small one. Inconclusive does not mean equal.")
DEFAULTS = {"endpoint": None, "model": None, "api_key_env": "OPENAI_API_KEY", "engine": None, "quant": None,
            "effort": None, "effort_via": "none", "max_tokens": 16384, "seeds": [1, 2, 3], "request": {},
            "expect": {}, "kube": None, "metrics": "none", "power": None}
MATCH = ("effort", "effort_via", "max_tokens", "request")


class Incomplete(SystemExit):
    def __init__(self, message):
        print(f"INCOMPLETE: {message}", file=sys.stderr)
        super().__init__(INCOMPLETE)


def utc(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def write_atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1))
    os.replace(tmp, path)


def git_head():
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=hg.HERE, capture_output=True, text=True,
                              timeout=10).stdout.strip() or None
    except (OSError, subprocess.TimeoutExpired):
        return None


def median(values):
    values = [v for v in values if v is not None]
    return round(statistics.median(values), 3) if values else None


def fmt(value, places):
    # Round a number for display only; None stays None.
    return None if value is None else round(value, places)


# ---------- run ----------

def merged_config(args):
    cfg = json.loads(json.dumps(DEFAULTS))
    if args.arm:
        cfg.update(json.loads(Path(args.arm).read_text()))
    for key in ("endpoint", "model", "max_tokens", "effort", "effort_via", "metrics"):
        if getattr(args, key) is not None:
            cfg[key] = getattr(args, key)
    if args.seeds:
        cfg["seeds"] = [int(s) for s in args.seeds.split(",")]
    if args.expect_context:
        cfg.setdefault("expect", {})["context"] = args.expect_context
    if args.power == "none":
        cfg["power"] = None
    elif args.power == "prometheus" and not (cfg.get("power") or {}).get("url"):
        raise SystemExit("--power prometheus needs power.url and power.query in the arm file")
    if not cfg.get("arm") or not cfg.get("endpoint") or not cfg.get("model"):
        raise SystemExit("arm, endpoint and model are required (arm file or flags)")
    if cfg["effort_via"] not in ("top", "kwargs", "none"):
        raise SystemExit("effort_via must be top, kwargs or none")
    if cfg["effort"] is not None and cfg["effort_via"] == "none":
        raise SystemExit(f"effort {cfg['effort']!r} with effort_via none would send no effort; set effort_via or drop effort")
    clash = sorted(set(cfg.get("request") or {}) & set(CORE_KEYS))
    if clash:
        raise SystemExit(f"request may not override {', '.join(clash)}; use the arm's own fields or flags")
    try:
        request_body(cfg, "", 0)
    except ValueError as e:
        raise SystemExit(str(e)) from None
    cfg["cold_tag"], cfg["tasks"] = bool(args.cold_tag), [t["id"] for t in hg.all_tasks(args.tasks)]
    return cfg


CORE_KEYS = ("model", "messages", "max_tokens", "stream", "stream_options", "seed")
# Every request field that sets reasoning effort, and every one that switches thinking on or off.
EFFORT_PATHS = (("reasoning_effort",), ("reasoning", "effort"), ("chat_template_kwargs", "reasoning_effort"))
TOGGLE_PATHS = (("enable_thinking",), ("thinking",), ("chat_template_kwargs", "enable_thinking"),
                ("chat_template_kwargs", "thinking"))


def effort_channels(body):
    # {"a.b": value} for every effort or thinking field present in a request body, including explicit nulls.
    out, missing = {}, object()
    for path in EFFORT_PATHS + TOGGLE_PATHS:
        node = body
        for p in path:
            node = node.get(p, missing) if isinstance(node, dict) else missing
        if node is not missing:
            out[".".join(path)] = node
    return out


def effort_problem(cfg, body):
    """Why the body's effort fields contradict the arm's effort or each other, or None."""
    ch = effort_channels(body)
    values = {".".join(p): ch[".".join(p)] for p in EFFORT_PATHS if ".".join(p) in ch}
    toggles = {".".join(p): ch[".".join(p)] for p in TOGGLE_PATHS if ".".join(p) in ch}
    # Each effort field must be absent or the arm's own effort string; null and other types contradict it.
    wrong = {k: v for k, v in values.items() if not (isinstance(v, str) and v == cfg["effort"])}
    if wrong:
        return (f"request sends reasoning effort {wrong} but the arm's effort is {cfg['effort']!r}; effort fields must "
                "be absent or that exact string, so set effort and effort_via instead")
    not_bool = {k: v for k, v in toggles.items() if type(v) is not bool}
    if not_bool:
        return f"request sends thinking switches {not_bool} that are not true/false; only JSON booleans are supported"
    if len(set(toggles.values())) > 1:
        return f"request sends conflicting thinking switches {toggles}"
    if cfg["effort"] is not None and False in toggles.values():
        return f"request turns thinking off {toggles} while the arm's effort is {cfg['effort']!r}"
    return None


def unsupported_effort_fields(body):
    """Effort or thinking controls the harness cannot check, as a list of dotted paths."""
    out = [k for k in ("thinking_budget",) if k in body]
    kwargs = body.get("chat_template_kwargs")
    if isinstance(kwargs, dict):
        out += [f"chat_template_kwargs.{k}" for k in ("thinking_budget",) if k in kwargs]
    if "reasoning" in body:
        r = body["reasoning"]
        out += ["reasoning"] if not isinstance(r, dict) else [f"reasoning.{k}" for k in r if k != "effort"]
    extra = body.get("extra_body")
    if extra is not None:
        out += ["extra_body"] if not isinstance(extra, dict) else [
            f"extra_body.{k}" for k in extra if k in EFFORT_LIKE or "reason" in k or "think" in k]
    return out


EFFORT_LIKE = ("reasoning_effort", "reasoning", "enable_thinking", "thinking", "thinking_budget", "chat_template_kwargs")


def request_body(cfg, text, seed):
    """The exact request sent; ValueError when its effort fields contradict the arm's effort."""
    body = json.loads(json.dumps(cfg.get("request") or {}))
    if "chat_template_kwargs" in body and not isinstance(body["chat_template_kwargs"], dict):
        raise ValueError(f"request chat_template_kwargs must be a JSON object, not {type(body['chat_template_kwargs']).__name__}")
    unsupported = unsupported_effort_fields(body)
    if unsupported:
        raise ValueError(f"request sets {', '.join(unsupported)}, which hardbench cannot check against the arm's effort; "
                         "use effort, effort_via and boolean enable_thinking/thinking instead")
    body.update({"model": cfg["model"], "messages": [{"role": "user", "content": text}], "max_tokens": cfg["max_tokens"],
                 "stream": True, "stream_options": {"include_usage": True}, "seed": seed})
    if cfg["effort_via"] == "top" and cfg["effort"] is not None:
        body.setdefault("reasoning_effort", cfg["effort"])
    elif cfg["effort_via"] == "kwargs" and cfg["effort"] is not None:
        body["chat_template_kwargs"] = dict(body.get("chat_template_kwargs", {}))
        body["chat_template_kwargs"].setdefault("reasoning_effort", cfg["effort"])
    problem = effort_problem(cfg, body)
    if problem:
        raise ValueError(problem)
    return body


def check_identity(cfg, api_key, assert_env):
    """Identity dict; raises Incomplete when the server is not the arm the config describes."""
    expect, problems = cfg.get("expect") or {}, []
    models = served(cfg["endpoint"], api_key)
    ids = [m["id"] for m in models]
    if cfg["model"] not in ids:
        raise Incomplete(f"model {cfg['model']!r} is not served ({ids})")
    for want in expect.get("served_ids_include", []):
        if want not in ids:
            problems.append(f"served ids {ids} lack {want!r}")
    context, source = eng.reported_context(cfg["metrics"], cfg["endpoint"], api_key, cfg["model"], models)
    if expect.get("context") is not None:
        if context is None:
            context, source = expect["context"], "asserted"
        elif context != expect["context"]:
            problems.append(f"server context is {context}, expected {expect['context']}")
    kube = None
    if cfg.get("kube"):
        k = cfg["kube"]
        state, info, why = pod_env(k.get("namespace", "default"), k.get("selector", "app=vllm-server"))
        if state == AMBIGUOUS:
            raise Incomplete(f"{why}; pod state is ambiguous, refusing (--assert-env cannot override live state)")
        keep = set(k.get("record_env", [])) | set((expect.get("kube_env") or {}))
        if state == LIVE:
            env = {key: info["env"].get(key) for key in sorted(keep)}
            kube = {"state": state, "pod": info["pod"], "image": info["image"], "imageID": info["imageID"],
                    "env": env, "env_source": "kubectl"}
            for key, value in assert_env.items():
                if env.get(key) != value:
                    problems.append(f"--assert-env {key}={value} but the pod has {env.get(key)!r}")
        else:
            env = {key: assert_env.get(key) for key in sorted(keep) if key in assert_env}
            kube = {"state": state, "why": why, "pod": None, "image": None, "imageID": None, "env": env,
                    "env_source": "--assert-env"}
        for key, value in (expect.get("kube_env") or {}).items():
            if kube["env"].get(key) != value:
                problems.append(f"{key} is {kube['env'].get(key)!r} ({kube['env_source']}), expected {value!r}")
    elif expect.get("kube_env"):
        problems.append("expect.kube_env needs a kube section")
    if problems:
        raise Incomplete("; ".join(problems))
    return {"models": models, "context": context, "context_source": source, "expect_ok": True,
            "adapters": {"metrics": cfg["metrics"], "power": (cfg.get("power") or {}).get("adapter", "none")},
            "kube": kube, "git_head": git_head(), "grader_sha256": hg.grader_sha256()}


def same_identity(old, new):
    # What must not change between a run and its --resume.
    pick = lambda i: ([m["id"] for m in i["models"]], i["context"], (i.get("kube") or {}).get("env"),
                      (i.get("kube") or {}).get("imageID"))
    return pick(old) == pick(new)


def row_metrics(r):
    usage = r.get("usage") or {}
    prompt_t, comp = usage.get("prompt_tokens"), usage.get("completion_tokens")
    # Full-precision TTFT so a sub-millisecond first token still gives a prefill rate; null only if missing or <= 0.
    ttft, cached = r.get("ttft_raw_s", r.get("ttft_s")), r.get("cached_tokens")
    ttft = ttft if isinstance(ttft, (int, float)) and ttft > 0 else None
    truncated = r.get("finish_reason") == "length"
    return {"ttft_s": ttft, "ttfa_s": r.get("ttfa_s"), "total_s": r.get("e2e_s"), "decode_tps": r.get("decode_tps"),
            "prefill_tps": round(prompt_t / ttft, 1) if prompt_t and ttft else None,
            "prefill_uncached_tps": round((prompt_t - cached) / ttft, 1) if prompt_t and ttft and cached is not None else None,
            "prompt_tokens": prompt_t, "completion_tokens": comp, "cached_tokens": cached,
            "reasoning_tokens": r.get("reasoning_tokens"),
            "reasoning_chars": r.get("reasoning_chars") if r.get("reasoning_tokens") is None else None,
            "truncated": truncated, "reasoning_exhausted": truncated and not (r.get("content") or "").strip(),
            "finish_reason": r.get("finish_reason"), "timings": r.get("timings")}


def add_energy(result):
    # One query_range after the run, integrated over each row's UTC window.
    power = result["config"].get("power")
    rows = [r for r in result["rows"] if r.get("t_start") and r.get("t_end")]
    if not power or not rows:
        return
    start, end = min(r["t_start"] for r in rows), max(r["t_end"] for r in rows)
    points = eng.power_series(power, start, end)
    step = power.get("step_s", 15)
    for r in rows:
        joules = eng.integrate(points, r["t_start"], r["t_end"]) if points else None
        r["energy"] = {"energy_j": round(joules, 1) if joules is not None else None,
                       "coarse": (r["t_end"] - r["t_start"]) < 2 * step, "shared": True}
    counter = eng.energy_counter(power, start, end)
    result["energy_crosscheck_j"] = round(counter, 1) if counter is not None else None


def total(values):
    # Sum of the values that were measured; None when none were (unavailable is not zero).
    values = [v for v in values if v is not None]
    return sum(values) if values else None


def summarise(result):
    rows = result["rows"]
    graded = [r for r in rows if r.get("grade")]
    passed = [r for r in graded if r["grade"]["pass"]]
    m = [r["metrics"] for r in rows if r.get("metrics")]
    quiet = [r["metrics"] for r in rows if r.get("metrics") and (r.get("engine") or {}).get("running_at_send") == 0]
    pool = quiet or m
    # Energy ratios use only rows with an energy figure, so a partial power series cannot inflate them.
    covered = [r for r in rows if (r.get("energy") or {}).get("energy_j") is not None]
    seconds = sum(r["t_end"] - r["t_start"] for r in covered)
    out_tokens = sum((r.get("metrics") or {}).get("completion_tokens") or 0 for r in covered)
    covered_passes = sum(1 for r in covered if (r.get("grade") or {}).get("pass"))
    total_j = round(sum(r["energy"]["energy_j"] for r in covered), 1) if covered else None
    return {"rows": len(rows), "errors": sum(1 for r in rows if r.get("error")), "graded": len(graded),
            "passed": len(passed), "pass_rate": round(len(passed) / len(graded), 3) if graded else None,
            "why": {w: sum(1 for r in graded if r["grade"]["why"] == w) for w in hg.WHY},
            "truncated": sum(1 for x in m if x["truncated"]), "reasoning_exhausted": sum(1 for x in m if x["reasoning_exhausted"]),
            "timing_rows": "idle server" if quiet else "all rows (server load unknown or never idle)",
            "ttft_s": median(x["ttft_s"] for x in pool), "ttfa_s": median(x["ttfa_s"] for x in pool),
            "total_s": median(x["total_s"] for x in pool), "prefill_tps": median(x["prefill_tps"] for x in pool),
            "decode_tps": median(x["decode_tps"] for x in pool if (x.get("completion_tokens") or 0) >= SHORT_TOKENS),
            "cached_tokens": total(x.get("cached_tokens") for x in m),
            "prefix_cache_hits": total((r.get("engine") or {}).get("prefix_cache_hits") for r in rows),
            "prefix_cache_queries": total((r.get("engine") or {}).get("prefix_cache_queries") for r in rows),
            "energy_j": total_j, "energy_coverage": f"{len(covered)}/{len(rows)}",
            "energy_crosscheck_j": result.get("energy_crosscheck_j"),
            "j_per_pass": round(total_j / covered_passes, 1) if total_j and covered_passes else None,
            "j_per_1k_out": round(total_j / out_tokens * 1000, 1) if total_j and out_tokens else None,
            "mean_w": round(total_j / seconds, 1) if total_j and seconds else None,
            "power_note": "gross GPU power, shared with every other request on the cards" if total_j else None}


def cmd_run(args):
    cfg = merged_config(args)
    tasks = {t["id"]: t for t in hg.all_tasks(cfg["tasks"])}
    if not args.no_grade and not hg.ALLOW_UNSANDBOXED and not hg.sandbox_prefix() \
            and any(t["kind"] == "files" for t in tasks.values()):
        raise SystemExit("`unshare -rn` is unavailable here, so model code cannot be graded without network access: "
                         "use --no-grade and `grade` in a throwaway container, or pass --allow-unsandboxed")
    api_key = os.environ.get(cfg.get("api_key_env") or "", "") or "none"
    assert_env = dict(kv.split("=", 1) for kv in args.assert_env)
    identity = check_identity(cfg, api_key, assert_env)
    suite = {"sha256": hg.suite_sha256(), "tasks": {i: t["version"] for i, t in tasks.items()}}
    rows, start = {}, time.time()
    if args.resume and Path(args.out).exists():
        old = json.loads(Path(args.out).read_text())
        if old["suite"] != suite or old["arm"] != cfg["arm"] or not same_identity(old["identity"], identity) \
                or any(old["config"].get(k) != cfg.get(k) for k in MATCH + ("seeds", "model", "tasks", "cold_tag")):
            raise Incomplete(f"--resume: {args.out} was recorded with a different suite, config or server identity")
        rows = {(r["task"], r["seed"]): r for r in old["rows"] if not r.get("error")}
        start = time.time() if not rows else min(r["t_start"] for r in rows.values())
    identity["start_utc"] = utc(start)
    result = {"schema": SCHEMA, "suite": suite, "arm": cfg["arm"], "config": cfg, "identity": identity, "rows": []}

    def flush():
        result["rows"] = [rows[k] for k in sorted(rows, key=lambda k: (cfg["seeds"].index(k[1]), k[0]))]
        write_atomic(args.out, result)

    for seed in cfg["seeds"]:
        for tid, task in tasks.items():
            if (tid, seed) in rows:
                continue
            text = hg.prompt(task)
            nonce = uuid.uuid4().hex[:12] if cfg["cold_tag"] else None
            if nonce:
                text = f"[run-id {nonce} - ignore this line]\n" + text
            before = eng.snapshot(cfg["metrics"], cfg["endpoint"], api_key)
            t_start = time.time()
            r = stream_chat(cfg["endpoint"], request_body(cfg, text, seed), api_key, args.timeout)
            t_end = time.time()
            after = eng.snapshot(cfg["metrics"], cfg["endpoint"], api_key)
            row = {"task": tid, "seed": seed, "version": task["version"], "category": task["category"],
                   "nonce": nonce, "t_start": t_start, "t_end": t_end, "start_utc": utc(t_start), "end_utc": utc(t_end),
                   "error": broken({"error": r["error"], "finish_reason": r["finish_reason"]}, False),
                   "metrics": row_metrics(r), "engine": eng.engine_fields(cfg["metrics"], before, after, r.get("timings")),
                   "usage": r["usage"], "content": r.get("content"), "reasoning": r.get("reasoning"), "grade": None}
            if not row["error"] and not args.no_grade:
                row["grade"] = hg.grade(task, row["content"])
            rows[(tid, seed)] = row
            g = row["grade"]
            print(f"seed {seed} {tid:<28} {('ERROR ' + row['error']) if row['error'] else (g['why'] if g else 'ungraded'):<10} "
                  f"ttft {fmt(row['metrics']['ttft_s'], 3)} decode {row['metrics']['decode_tps']} tok/s "
                  f"out {row['metrics']['completion_tokens']} finish {row['metrics']['finish_reason']}", flush=True)
            flush()
    result["rows"] = [rows[k] for k in sorted(rows, key=lambda k: (cfg["seeds"].index(k[1]), k[0]))]
    identity["end_utc"] = utc(time.time())
    add_energy(result)
    result["summary"] = summarise(result)
    result["status"] = "INCOMPLETE" if result["summary"]["errors"] else "complete"
    write_atomic(args.out, result)
    print(json.dumps(result["summary"], indent=1))
    if result["status"] != "complete":
        print(f"INCOMPLETE: {result['summary']['errors']} errored row(s); rerun with --resume", file=sys.stderr)
        return INCOMPLETE
    return 0


# ---------- selftest / list / grade ----------

def cmd_selftest(args):
    failed = 0
    for task in hg.all_tasks([args.task] if args.task else None):
        t0 = time.time()
        problems = hg.selftest(task)
        failed += bool(problems)
        print(f"{'ok  ' if not problems else 'FAIL'} {task['id']:<28} {task['kind']:<6} {time.time() - t0:5.1f}s")
        for p in problems:
            print(f"     - {p}")
    print(f"selftest: {'all green' if not failed else f'{failed} task(s) failed'}; suite sha256 {hg.suite_sha256()}")
    return 1 if failed else 0


def cmd_list(args):
    for t in hg.all_tasks():
        print(f"{t['id']:<28} {t['category']:<5} {t['kind']:<6} v{t['version']}  ~{len(hg.prompt(t)) // 4:>5} tokens")
    print(f"suite sha256 {hg.suite_sha256()}")
    return 0


def cmd_grade(args):
    if args.task:
        if not args.response:
            raise SystemExit("--task needs --response FILE")
        task = hg.all_tasks([args.task])[0]
        print(json.dumps(hg.grade(task, Path(args.response).read_text()), indent=1))
        return 0
    if not args.result:
        raise SystemExit("grade RESULT.json, or --task ID --response FILE")
    result = json.loads(Path(args.result).read_text())
    if result["suite"]["sha256"] != hg.suite_sha256():
        raise Incomplete("the result was recorded against a different suite hash")
    tasks = {t["id"]: t for t in hg.all_tasks()}
    for r in result["rows"]:
        r["grade"] = None if r.get("error") else hg.grade(tasks[r["task"]], r.get("content"))
        print(f"seed {r['seed']} {r['task']:<28} {r['grade']['why'] if r['grade'] else 'ERROR'}")
    result["identity"]["grader_sha256"] = hg.grader_sha256()
    result["summary"] = summarise(result)
    write_atomic(args.result, result)
    print(json.dumps({k: result["summary"][k] for k in ("graded", "passed", "pass_rate", "why")}))
    return INCOMPLETE if result["summary"]["errors"] else 0


# ---------- compare ----------

def binom_p(a, b):
    # Exact two-sided sign test on a vs b (ties already dropped).
    n = a + b
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(min(a, b) + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def effective_effort(cfg):
    # (effort and thinking switch the request really carries, the fields carrying them), read from request_body.
    try:
        body = request_body({**DEFAULTS, "model": "", **cfg}, "", 0)
    except (ValueError, KeyError) as e:
        return f"invalid ({e})", "invalid"
    ch = effort_channels(body)
    names = {"reasoning_effort": "top", "chat_template_kwargs.reasoning_effort": "kwargs"}
    effort = next((ch[".".join(p)] for p in EFFORT_PATHS if ".".join(p) in ch), None)
    toggle = [ch[".".join(p)] for p in TOGGLE_PATHS if ".".join(p) in ch]
    if toggle:
        effort = f"{effort}, thinking {'on' if toggle[0] else 'off'}"
    return effort, "+".join(sorted(names.get(k, k) for k in ch)) or "none"


def problems_between(base, other, allow):
    """(blocking problems, unmatched-but-allowed fields)."""
    problems, unmatched = [], []
    if base["suite"]["sha256"] != other["suite"]["sha256"]:
        problems.append("different suite hash")
    if sorted(base["config"]["seeds"]) != sorted(other["config"]["seeds"]):
        problems.append("different seeds")
    for key in ("max_tokens", "request"):
        if base["config"].get(key) != other["config"].get(key):
            problems.append(f"different {key}")
    (e_a, via_a), (e_b, via_b) = effective_effort(base["config"]), effective_effort(other["config"])
    if e_a != e_b:
        problems.append(f"different effective effort ({e_a} via {via_a} vs {e_b} via {via_b})")
    if base["arm"] == other["arm"]:
        problems.append(f"same arm label {base['arm']!r}")
    for field, a, b in (("context", base["identity"].get("context"), other["identity"].get("context")),
                        ("engine", base["config"].get("engine"), other["config"].get("engine")),
                        ("quant", base["config"].get("quant"), other["config"].get("quant")),
                        *((("effort_via", via_a, via_b),) if e_a == e_b else ())):
        if a != b:
            (unmatched if field in allow else problems).append(field if field in allow else f"different {field} ({a} vs {b})")
    return problems, unmatched


def file_problems(f, task_ids, seeds):
    out, seen = [], {}
    if not f["identity"].get("expect_ok"):
        out.append(f"{f['arm']}: expect not met")
    for r in f["rows"]:
        key = (r["task"], r["seed"])
        if key in seen:
            out.append(f"{f['arm']} {key}: duplicate row")
        seen[key] = r
        if r.get("error"):
            out.append(f"{f['arm']} {key}: error {r['error']}")
        elif not r.get("grade"):
            out.append(f"{f['arm']} {key}: ungraded")
        elif r["grade"].get("why") == "sandbox":
            out.append(f"{f['arm']} {key}: not graded (no sandbox)")
    for t in task_ids:
        for s in seeds:
            if (t, s) not in seen:
                out.append(f"{f['arm']} ({t!r}, {s}): missing")
    return out


def compare(files, allow):
    """(exit code, report text)."""
    base, lines, problems = files[0], [], []
    task_ids = sorted(set().union(*(set(f["suite"]["tasks"]) for f in files)))
    seeds = sorted(base["config"]["seeds"])
    for other in files[1:]:
        p, unmatched = problems_between(base, other, allow)
        problems += [f"{base['arm']} vs {other['arm']}: {x}" for x in p]
        if unmatched:
            lines.append(f"UNMATCHED: {', '.join(unmatched)} ({base['arm']} vs {other['arm']})")
    if len({f["arm"] for f in files}) != len(files):
        problems.append("two files share an arm label")
    for f in files:
        problems += file_problems(f, task_ids, seeds)
    if problems:
        lines += [f"INCOMPLETE {p}" for p in dict.fromkeys(problems)]
        lines.append(f"INCOMPLETE: {len(set(problems))} problem(s); fix or rerun before judging")
        return INCOMPLETE, "\n".join(lines)
    k = len(seeds)
    passes = [{(r["task"], r["seed"]): r["grade"]["pass"] for r in f["rows"]} for f in files]
    count = [{t: sum(p[(t, s)] for s in seeds) for t in task_ids} for p in passes]
    cat = {r["task"]: r["category"] for r in base["rows"]}
    arms = [f["arm"] for f in files]
    lines.append(f"{'task':<28} {'cat':<5} " + " ".join(f"{a[:14]:>14}" for a in arms))
    for t in task_ids:
        lines.append(f"{t:<28} {cat[t]:<5} " + " ".join(f"{c[t]:>12}/{k}" for c in count))
    for c_name in sorted(set(cat.values())):
        lines.append(f"{'total ' + c_name:<34} " + " ".join(
            f"{sum(c[t] for t in task_ids if cat[t] == c_name):>12}/{k * sum(1 for t in task_ids if cat[t] == c_name)}"
            for c in count))
    lines.append(f"{'all':<34} " + " ".join(f"{sum(c.values()):>12}/{k * len(task_ids)}" for c in count))
    ceiling = sum(1 for t in task_ids if all(c[t] == k for c in count))
    floor = sum(1 for t in task_ids if all(c[t] == 0 for c in count))
    lines.append(f"ceiling ({k}/{k} everywhere): {ceiling} task(s); floor (0/{k} everywhere): {floor} task(s)")
    for f in files:
        s = summarise(f)
        lines.append(f"{f['arm']}: truncated {s['truncated']}, reasoning-exhausted {s['reasoning_exhausted']}, "
                     f"format {s['why']['format']}, path {s['why']['path']}, timeout {s['why']['timeout']}; "
                     f"median ttft {s['ttft_s']}s ttfa {s['ttfa_s']}s decode {s['decode_tps']} tok/s total {s['total_s']}s; "
                     f"energy {s['energy_j']} J over {s['energy_coverage']} rows ({s['j_per_pass']} J/pass, {s['mean_w']} W mean, gross and shared)")
    for i in range(1, len(files)):
        wins = sum(1 for t in task_ids if count[i][t] > count[0][t])
        losses = sum(1 for t in task_ids if count[i][t] < count[0][t])
        b = sum(1 for key in passes[0] if passes[i][key] and not passes[0][key])
        c = sum(1 for key in passes[0] if passes[0][key] and not passes[i][key])
        p_sign, p_mc = binom_p(wins, losses), binom_p(b, c)
        verdict = "inconclusive" if p_sign >= 0.05 else ("better" if wins > losses else "worse")
        lines.append(f"{arms[i]} vs {arms[0]}: tasks +{wins} -{losses} (ties dropped), pairs +{b} -{c}")
        lines.append(f"OUTCOME {arms[i]} vs {arms[0]}: {verdict} (sign test p={p_sign:.4f}; "
                     f"McNemar p={p_mc:.4f}, optimistic: seeds within a task are correlated)")
    lines.append(NOTE)
    return 0, "\n".join(lines)


def cmd_compare(args):
    files = [json.loads(Path(p).read_text()) for p in args.files]
    allow = {x for x in (args.allow_diff or "").split(",") if x}
    code, report = compare(files, allow)
    print(report)
    if args.md:
        Path(args.md).write_text("```text\n" + report + "\n```\n")
    return code


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sand = argparse.ArgumentParser(add_help=False)
    sand.add_argument("--allow-unsandboxed", action="store_true",
                      help="grade model code even where `unshare -rn` (no network) is unavailable")
    s = sub.add_parser("selftest", parents=[sand])
    s.add_argument("--task")
    sub.add_parser("list")
    r = sub.add_parser("run", parents=[sand])
    r.add_argument("--arm", required=True, help="arm JSON; flags override it")
    r.add_argument("--out", required=True)
    r.add_argument("--seeds")
    r.add_argument("--tasks", type=lambda v: [x for x in v.split(",") if x])
    r.add_argument("--endpoint")
    r.add_argument("--model")
    r.add_argument("--max-tokens", type=int)
    r.add_argument("--expect-context", type=int)
    r.add_argument("--effort")
    r.add_argument("--effort-via", choices=["top", "kwargs", "none"])
    r.add_argument("--metrics", choices=["none", "vllm", "llamacpp"])
    r.add_argument("--power", choices=["none", "prometheus"])
    r.add_argument("--assert-env", action="append", default=[], metavar="K=V",
                   help="stands in for the pod env only when kubectl cannot ask")
    r.add_argument("--cold-tag", action="store_true", help="unique first line per request: no prefix-cache reuse")
    r.add_argument("--no-grade", action="store_true")
    r.add_argument("--resume", action="store_true")
    r.add_argument("--timeout", type=int, default=1800)
    g = sub.add_parser("grade", parents=[sand])
    g.add_argument("result", nargs="?")
    g.add_argument("--task")
    g.add_argument("--response")
    c = sub.add_parser("compare")
    c.add_argument("files", nargs="+")
    c.add_argument("--allow-diff")
    c.add_argument("--md")
    args = ap.parse_args(argv)
    if args.cmd == "compare" and len(args.files) < 2:
        ap.error("compare needs at least two result files")
    if hasattr(args, "allow_unsandboxed"):
        hg.ALLOW_UNSANDBOXED = args.allow_unsandboxed
    return {"selftest": cmd_selftest, "list": cmd_list, "run": cmd_run, "grade": cmd_grade, "compare": cmd_compare}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
