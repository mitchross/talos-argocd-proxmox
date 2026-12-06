#!/usr/bin/env python3
"""T=1 vs T=3 quality gate for the looped Qwen4 test (#4219 B′). Stdlib only.

One pod serves at a time, so each arm is a separate run saved to its own file, then compared offline:

  parity   greedy answers (temperature 0) for every task prompt, thinking off and on; stock control vs T=1 must match
  run      each coding task x each seed, graded by the task's own Python check; records cap truncation
  compare  two saved files; prints PASS, FAIL or INCOMPLETE and exits 0, 1 or 2

Every arm must serve at the same --max-model-len, 131072 (#4219). So the stock arm is the
tech2wild-qwen4-35b-a3b-w4a16-control component, not prod (262144, MTP on). `parity` and `run` refuse
any other server length unless --expect-max-model-len says otherwise; `compare` marks unequal lengths INCOMPLETE.

Each arm label fixes which build must answer, checked against the server before recording and again in compare:
  stock  the -control component, so /v1/models must list qwen4-35b-a3b-control
  tN     the -looped component (qwen4-35b-a3b-looped) at N passes, read from VLLM_LOOPED_NUM_PASSES of the
         vllm-server pod (read-only `kubectl get pods`). It must be the only vllm-server pod, Ready and not
         terminating, with an integer value; anything else refuses the run. Only when kubectl itself can't
         ask (missing, auth, API down) may --expect-passes N stand in; if both exist they must agree.
A file with a missing or wrong identity makes compare INCOMPLETE.

Examples (from a pod or a port-forward to vllm-service; no LiteLLM, no fallback):
  looped_quality_gate.py parity --arm stock --out runs/looped/parity-stock.json   # control component on
  looped_quality_gate.py parity --arm t1 --out runs/looped/parity-t1.json         # looped component, T=1
  looped_quality_gate.py compare runs/looped/parity-stock.json runs/looped/parity-t1.json
  looped_quality_gate.py run --arm t1 --seeds 1,2,3 --out runs/looped/t1.json     # still T=1
  # only now set VLLM_LOOPED_NUM_PASSES "3" and wait for the new pod
  looped_quality_gate.py run --arm t3 --seeds 1,2,3 --out runs/looped/t3.json
  looped_quality_gate.py compare runs/looped/t1.json runs/looped/t3.json

The task check runs model-written code locally in a temp folder with a timeout: run it somewhere disposable.
"""
import argparse, json, os, re, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from openai_probe import stream_chat  # noqa: E402

HERE = Path(__file__).resolve().parent
DEFAULT_TASKS = HERE.parent / "workloads" / "looped-pi-tasks.json"
TEST_LENGTH = 131072  # #4219: one context length for the control, T=1 and T=3
MARKERS = {"qwen4-35b-a3b-looped": "looped", "qwen4-35b-a3b-control": "control"}  # extra served name per test build
DONE = {"stop", "length"}
CODE = re.compile(r"```(?:python|py)?\s*\n(.*?)```", re.S)
PASS, FAIL, INCOMPLETE = "PASS", "FAIL", "INCOMPLETE"
EXIT = {PASS: 0, FAIL: 1, INCOMPLETE: 2}
ARM = re.compile(r"^(stock|t([1-9][0-9]*))$")


def served(base_url, api_key):
    req = urllib.request.Request(base_url.rstrip("/") + "/models", headers={"Authorization": f"Bearer {api_key}"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return [{"id": m["id"], "root": m.get("root"), "max_model_len": m.get("max_model_len")} for m in json.load(resp)["data"]]


def build(identity):
    names = {m["id"] for m in identity}
    return next((label for name, label in MARKERS.items() if name in names), "prod")


def max_len(identity):
    lengths = {m["max_model_len"] for m in identity}
    return lengths.pop() if len(lengths) == 1 else None


def expected(arm):
    # (build, passes) the arm label requires; ValueError for a label that names no build.
    m = ARM.match(arm or "")
    if not m:
        raise ValueError(f"arm {arm!r} must be 'stock' or 'tN' (looped at N passes)")
    return ("control", None) if m.group(1) == "stock" else ("looped", int(m.group(2)))


UNAVAILABLE, AMBIGUOUS, LIVE = "unavailable", "ambiguous", "live"


def pod_passes(namespace, selector="app=vllm-server"):
    """(state, passes, why) for the vllm-server pods. Only UNAVAILABLE (kubectl can't ask) lets --expect-passes stand in."""
    state, info, why = pod_env(namespace, selector)
    if state != LIVE:
        return state, None, why
    name, value = info["pod"], info["env"].get("VLLM_LOOPED_NUM_PASSES")
    if value is None:
        return AMBIGUOUS, None, f"pod {name} has no VLLM_LOOPED_NUM_PASSES"
    if not re.fullmatch(r"[1-9][0-9]*", value.strip()):
        return AMBIGUOUS, None, f"pod {name} has VLLM_LOOPED_NUM_PASSES={value!r}, not a positive integer"
    return LIVE, int(value), None


def pod_env(namespace, selector="app=vllm-server"):
    """(state, info, why); info is {pod, image, imageID, env} of the only Ready, non-terminating pod."""
    try:
        out = subprocess.run(["kubectl", "-n", namespace, "get", "pods", "-l", selector, "-o", "json"],
                             capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        return UNAVAILABLE, None, f"kubectl: {e}"
    if out.returncode != 0:
        return UNAVAILABLE, None, f"kubectl: {(out.stderr or out.stdout).strip()[-200:]}"
    try:
        pods = json.loads(out.stdout)["items"]
    except (ValueError, KeyError, TypeError) as e:
        return AMBIGUOUS, None, f"unreadable kubectl output: {e}"
    # Any second pod, terminating or not, could be the one behind the port-forward.
    if len(pods) != 1:
        return AMBIGUOUS, None, f"{len(pods)} vllm-server pods, need exactly one"
    pod = pods[0]
    name = pod.get("metadata", {}).get("name", "?")
    if pod.get("metadata", {}).get("deletionTimestamp"):
        return AMBIGUOUS, None, f"pod {name} is terminating"
    if not any(c.get("type") == "Ready" and c.get("status") == "True" for c in pod.get("status", {}).get("conditions", [])):
        return AMBIGUOUS, None, f"pod {name} is not Ready"
    container = pod["spec"]["containers"][0]
    env = {e["name"]: e.get("value") for e in container.get("env", [])}
    status = next((s for s in pod.get("status", {}).get("containerStatuses", []) if s.get("name") == container.get("name")), {})
    return LIVE, {"pod": name, "image": container.get("image"), "imageID": status.get("imageID"), "env": env}, None


def refuse(message):
    # Identity can't be proven: INCOMPLETE, the same exit code as compare.
    print(f"INCOMPLETE: {message}", file=sys.stderr)
    raise SystemExit(EXIT[INCOMPLETE])


def identity_problem(meta):
    # Why a saved file does not prove its arm label, or None.
    try:
        want_build, want_passes = expected(meta.get("arm"))
    except ValueError as e:
        return str(e)
    if meta.get("build") != want_build:
        return f"arm {meta.get('arm')} needs the {want_build} build, server was {meta.get('build')!r}"
    if want_passes is not None and meta.get("passes") != want_passes:
        return f"arm {meta['arm']} needs {want_passes} passes, recorded {meta.get('passes')!r}"
    return None


def body(model, prompt, effort, max_tokens, seed, greedy):
    # Top-level effort goes through the server's --reasoning-effort-map; "none" turns thinking off.
    out = {"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": max_tokens,
           "stream": True, "stream_options": {"include_usage": True}, "seed": seed, "reasoning_effort": effort}
    if greedy:
        out.update(temperature=0.0, top_p=1.0, top_k=-1)
    return out


def grade(content, check, timeout=30):
    blocks = CODE.findall(content or "")
    if not blocks:
        return False, "no code block"
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "task.py"
        path.write_text(blocks[-1] + "\n\n" + check + "\n")
        try:
            done = subprocess.run([sys.executable, str(path)], cwd=tmp, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return False, "check timed out"
    return done.returncode == 0, (done.stderr or done.stdout)[-300:]


def check_server(args):
    identity = served(args.base_url, args.api_key)
    length = max_len(identity)
    if length != args.expect_max_model_len:
        refuse(f"server max_model_len is {length}, expected {args.expect_max_model_len}: "
               "for the stock arm serve the -control component, not prod")
    try:
        want_build, want_passes = expected(args.arm)
    except ValueError as e:
        refuse(str(e))
    if build(identity) != want_build:
        refuse(f"arm {args.arm} needs the {want_build} build but the server is {build(identity)}: "
               f"served {sorted(m['id'] for m in identity)}")
    passes, source = None, None
    if want_passes is not None:
        state, live, why = pod_passes(args.namespace)
        given = args.expect_passes
        if state == AMBIGUOUS:
            refuse(f"{why}; --expect-passes cannot override live state")
        if state == LIVE:
            if given is not None and given != live:
                refuse(f"the pod runs {live} passes but --expect-passes says {given}")
            passes, source = live, "kubectl pod env"
        else:
            if given is None:
                refuse(f"cannot read the pass count ({why}); pass --expect-passes N")
            passes, source = given, "--expect-passes"
        if passes != want_passes:
            refuse(f"arm {args.arm} needs {want_passes} passes but the server runs {passes} ({source})")
    args.passes, args.passes_source = passes, source
    return identity


def save(args, kind, rows, identity):
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    meta = {"kind": kind, "arm": args.arm, "base_url": args.base_url, "model": args.model, "served": identity,
            "build": build(identity), "max_model_len": max_len(identity),
            "passes": getattr(args, "passes", None), "passes_source": getattr(args, "passes_source", None),
            "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    Path(args.out).write_text(json.dumps({"meta": meta, "rows": rows}, indent=2))
    print(f"saved {len(rows)} rows to {args.out} (build: {meta['build']}, max_model_len {meta['max_model_len']})")


def cmd_parity(args, tasks):
    identity, rows = check_server(args), []
    for task in tasks:
        for effort in ("none", "high"):
            r = stream_chat(args.base_url, body(args.model, task["prompt"], effort, args.parity_tokens, 0, True),
                            args.api_key, args.timeout)
            rows.append({"id": task["id"], "effort": effort, "content": r.get("content"), "reasoning": r.get("reasoning"),
                         "finish_reason": r["finish_reason"], "error": r["error"]})
            print(f"{task['id']:<28} {effort:<5} {r['finish_reason']} {r['error'] or ''}")
    save(args, "parity", rows, identity)


def cmd_run(args, tasks):
    identity, rows = check_server(args), []
    for seed in [int(s) for s in args.seeds.split(",")]:
        for task in tasks:
            r = stream_chat(args.base_url, body(args.model, task["prompt"], args.effort, args.max_tokens, seed, False),
                            args.api_key, args.timeout)
            ok, why = grade(r.get("content"), task["check"]) if not r["error"] else (False, r["error"])
            rows.append({"id": task["id"], "seed": seed, "pass": ok, "why": why, "finish_reason": r["finish_reason"],
                         "error": r["error"], "usage": r["usage"], "content": r.get("content")})
            print(f"seed {seed} {task['id']:<28} {'PASS' if ok else 'fail'} {r['finish_reason']}")
    save(args, "run", rows, identity)


def broken(row, need_content):
    # Why a row cannot be judged, or None.
    if row is None:
        return "missing"
    if row.get("error"):
        return f"error: {row['error']}"
    if row.get("finish_reason") not in DONE:
        return f"finish_reason {row.get('finish_reason')!r}"
    if need_content and not (row.get("content") or "").strip():
        return "empty content"
    return None


def compare(a, b):
    """Return (verdict, report). Any missing, errored, unfinished or (parity) empty row makes it INCOMPLETE."""
    if a["meta"]["kind"] != b["meta"]["kind"]:
        raise SystemExit("compare two parity files or two run files")
    ma, mb = a["meta"], b["meta"]
    lines = [f"{m['arm']} ({m.get('build')}, passes {m.get('passes')}, {m.get('max_model_len')})" for m in (ma, mb)]
    parity = ma["kind"] == "parity"
    key = (lambda r: (r["id"], r["effort"])) if parity else (lambda r: (r["id"], r["seed"]))
    left, right = {key(r): r for r in a["rows"]}, {key(r): r for r in b["rows"]}
    keys = sorted(set(left) | set(right), key=str)
    problems = []
    if ma.get("max_model_len") is None or ma.get("max_model_len") != mb.get("max_model_len"):
        problems.append("arms served different or unknown --max-model-len")
    for m in (ma, mb):
        why = identity_problem(m)
        if why:
            problems.append(f"identity: {why}")
    if ma.get("arm") == mb.get("arm"):
        problems.append(f"both files are arm {ma.get('arm')}")
    if not keys:
        problems.append("no rows")
    for k in keys:
        for arm, side in ((ma["arm"], left), (mb["arm"], right)):
            why = broken(side.get(k), need_content=parity)
            if why:
                problems.append(f"{arm} {k}: {why}")
    if problems:
        lines += [f"INCOMPLETE {p}" for p in problems]
        lines.append(f"INCOMPLETE: {len(problems)} problem(s); rerun the broken arm before judging")
        return INCOMPLETE, "\n".join(lines)
    if parity:
        same = 0
        for k in keys:
            x, y = left[k], right[k]
            text, other = (x["reasoning"] or "") + (x["content"] or ""), (y["reasoning"] or "") + (y["content"] or "")
            if text == other:
                same += 1
            else:
                at = next((i for i, (p, q) in enumerate(zip(text, other)) if p != q), min(len(text), len(other)))
                lines.append(f"DIFF {k[0]} {k[1]}: first difference at char {at}")
        verdict = PASS if same == len(keys) else FAIL
        lines.append(f"{verdict}: {same}/{len(keys)} identical greedy outputs")
        return verdict, "\n".join(lines)
    wins = losses = 0
    for seed in sorted({k[1] for k in keys}):
        pairs = [(left[k], right[k]) for k in keys if k[1] == seed]
        w = sum(1 for x, y in pairs if y["pass"] and not x["pass"])
        l = sum(1 for x, y in pairs if x["pass"] and not y["pass"])
        wins, losses = wins + w, losses + l
        lines.append(f"seed {seed}: {mb['arm']} +{w} -{l} of {len(pairs)} paired tasks")
    for f in (a, b):
        n = len(f["rows"])
        cap = sum(1 for r in f["rows"] if r["finish_reason"] == "length")
        lines.append(f"{f['meta']['arm']}: pass {sum(r['pass'] for r in f['rows'])}/{n}, cap-truncated {cap}/{n}")
    verdict = PASS if wins > losses else FAIL
    lines.append(f"{verdict}: {mb['arm']} vs {ma['arm']} +{wins} -{losses} -> "
                 + ("paired gain" if verdict == PASS else "no paired gain: record it and return to stock"))
    return verdict, "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("parity", "run"):
        p = sub.add_parser(name)
        p.add_argument("--arm", required=True, help="label saved with the results, e.g. stock, t1, t3")
        p.add_argument("--base-url", default=os.environ.get("VLLM_BASE_URL", "http://vllm-service.vllm.svc.cluster.local:8080/v1"))
        p.add_argument("--api-key", default=os.environ.get("VLLM_API_KEY", "none"))
        p.add_argument("--model", default="qwen4-35b-a3b", help="the first served name exists on every build")
        p.add_argument("--tasks", default=str(DEFAULT_TASKS))
        p.add_argument("--timeout", type=int, default=1800)
        p.add_argument("--expect-max-model-len", type=int, default=TEST_LENGTH)
        p.add_argument("--expect-passes", type=int, help="looped arms: pass count, if kubectl can't read the pod")
        p.add_argument("--namespace", default="vllm", help="where the vllm-server pod runs")
        p.add_argument("--out", required=True)
    # Thinking-on parity needs room to finish reasoning: an empty answer is INCOMPLETE, never a match.
    sub.choices["parity"].add_argument("--parity-tokens", type=int, default=4096)
    sub.choices["run"].add_argument("--seeds", default="1,2,3")
    sub.choices["run"].add_argument("--effort", default="high", choices=["none", "low", "high", "xhigh"])
    sub.choices["run"].add_argument("--max-tokens", type=int, default=16384)
    c = sub.add_parser("compare")
    c.add_argument("first")
    c.add_argument("second")
    args = ap.parse_args(argv)
    if args.cmd == "compare":
        verdict, report = compare(json.loads(Path(args.first).read_text()), json.loads(Path(args.second).read_text()))
        print(report)
        return EXIT[verdict]
    tasks = json.loads(Path(args.tasks).read_text())["tasks"]
    (cmd_parity if args.cmd == "parity" else cmd_run)(args, tasks)
    return 0


if __name__ == "__main__":
    sys.exit(main())
