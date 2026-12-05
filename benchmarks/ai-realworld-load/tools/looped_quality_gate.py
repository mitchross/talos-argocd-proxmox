#!/usr/bin/env python3
"""T=1 vs T=3 quality gate for the looped Qwen4 test (#4219 B′). Stdlib only.

One pod serves at a time, so each arm is a separate run saved to its own file, then compared offline:

  parity   greedy answers (temperature 0) for every task prompt, thinking off and on; stock vs T=1 must match
  run      each coding task x each seed, graded by the task's own Python check; records cap truncation
  compare  two saved files: exact-match report for parity, paired wins/losses per seed for run

Examples (from a pod or a port-forward to vllm-service; no LiteLLM, no fallback):
  looped_quality_gate.py parity --arm stock --out runs/looped/parity-stock.json
  looped_quality_gate.py parity --arm t1 --out runs/looped/parity-t1.json
  looped_quality_gate.py compare runs/looped/parity-stock.json runs/looped/parity-t1.json
  looped_quality_gate.py run --arm t1 --seeds 1,2,3 --out runs/looped/t1.json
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
LOOPED_NAME = "qwen4-35b-a3b-looped"  # third served name, present only on the looped build
CODE = re.compile(r"```(?:python|py)?\s*\n(.*?)```", re.S)


def served(base_url, api_key):
    req = urllib.request.Request(base_url.rstrip("/") + "/models", headers={"Authorization": f"Bearer {api_key}"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return [{"id": m["id"], "root": m.get("root")} for m in json.load(resp)["data"]]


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


def save(args, kind, rows, identity):
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    meta = {"kind": kind, "arm": args.arm, "base_url": args.base_url, "model": args.model, "served": identity,
            "looped": any(m["id"] == LOOPED_NAME for m in identity), "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    Path(args.out).write_text(json.dumps({"meta": meta, "rows": rows}, indent=2))
    print(f"saved {len(rows)} rows to {args.out} (looped build: {meta['looped']})")


def cmd_parity(args, tasks):
    identity, rows = served(args.base_url, args.api_key), []
    for task in tasks:
        for effort in ("none", "high"):
            r = stream_chat(args.base_url, body(args.model, task["prompt"], effort, args.parity_tokens, 0, True),
                            args.api_key, args.timeout)
            rows.append({"id": task["id"], "effort": effort, "content": r.get("content"), "reasoning": r.get("reasoning"),
                         "finish_reason": r["finish_reason"], "error": r["error"]})
            print(f"{task['id']:<28} {effort:<5} {r['finish_reason']} {r['error'] or ''}")
    save(args, "parity", rows, identity)


def cmd_run(args, tasks):
    identity, rows = served(args.base_url, args.api_key), []
    for seed in [int(s) for s in args.seeds.split(",")]:
        for task in tasks:
            r = stream_chat(args.base_url, body(args.model, task["prompt"], args.effort, args.max_tokens, seed, False),
                            args.api_key, args.timeout)
            ok, why = grade(r.get("content"), task["check"]) if not r["error"] else (False, r["error"])
            rows.append({"id": task["id"], "seed": seed, "pass": ok, "why": why, "finish_reason": r["finish_reason"],
                         "usage": r["usage"], "content": r.get("content")})
            print(f"seed {seed} {task['id']:<28} {'PASS' if ok else 'fail'} {r['finish_reason']}")
    save(args, "run", rows, identity)


def compare(a, b):
    if a["meta"]["kind"] != b["meta"]["kind"]:
        raise SystemExit("compare two parity files or two run files")
    lines = [f"{a['meta']['arm']} (looped={a['meta']['looped']}) vs {b['meta']['arm']} (looped={b['meta']['looped']})"]
    if a["meta"]["kind"] == "parity":
        right = {(r["id"], r["effort"]): r for r in b["rows"]}
        same = 0
        for r in a["rows"]:
            other = right.get((r["id"], r["effort"]), {})
            text, other_text = (r["reasoning"] or "") + (r["content"] or ""), (other.get("reasoning") or "") + (other.get("content") or "")
            if text == other_text:
                same += 1
            else:
                at = next((i for i, (x, y) in enumerate(zip(text, other_text)) if x != y), min(len(text), len(other_text)))
                lines.append(f"DIFF {r['id']} {r['effort']}: first difference at char {at}")
        lines.append(f"parity: {same}/{len(a['rows'])} identical greedy outputs")
        return "\n".join(lines)
    right = {(r["id"], r["seed"]): r for r in b["rows"]}
    totals = {"wins": 0, "losses": 0}
    for seed in sorted({r["seed"] for r in a["rows"]}):
        pairs = [(r, right[(r["id"], r["seed"])]) for r in a["rows"] if r["seed"] == seed and (r["id"], r["seed"]) in right]
        wins = sum(1 for x, y in pairs if y["pass"] and not x["pass"])
        losses = sum(1 for x, y in pairs if x["pass"] and not y["pass"])
        totals["wins"] += wins
        totals["losses"] += losses
        lines.append(f"seed {seed}: {b['meta']['arm']} +{wins} -{losses} of {len(pairs)} paired tasks")
    for f in (a, b):
        n = len(f["rows"]) or 1
        cap = sum(1 for r in f["rows"] if r["finish_reason"] == "length")
        lines.append(f"{f['meta']['arm']}: pass {sum(r['pass'] for r in f['rows'])}/{n}, cap-truncated {cap}/{n}")
    gain = totals["wins"] > totals["losses"]
    lines.append(f"net {b['meta']['arm']} vs {a['meta']['arm']}: +{totals['wins']} -{totals['losses']} -> "
                 + ("paired gain" if gain else "NO paired gain: record it and return to stock"))
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("parity", "run"):
        p = sub.add_parser(name)
        p.add_argument("--arm", required=True, help="label saved with the results, e.g. stock, t1, t3")
        p.add_argument("--base-url", default=os.environ.get("VLLM_BASE_URL", "http://vllm-service.vllm.svc.cluster.local:8080/v1"))
        p.add_argument("--api-key", default=os.environ.get("VLLM_API_KEY", "none"))
        p.add_argument("--model", default="qwen4-35b-a3b", help="the first served name exists on both builds")
        p.add_argument("--tasks", default=str(DEFAULT_TASKS))
        p.add_argument("--timeout", type=int, default=1800)
        p.add_argument("--out", required=True)
    sub.choices["parity"].add_argument("--parity-tokens", type=int, default=256)
    sub.choices["run"].add_argument("--seeds", default="1,2,3")
    sub.choices["run"].add_argument("--effort", default="high", choices=["none", "low", "high", "xhigh"])
    sub.choices["run"].add_argument("--max-tokens", type=int, default=16384)
    c = sub.add_parser("compare")
    c.add_argument("first")
    c.add_argument("second")
    args = ap.parse_args()
    if args.cmd == "compare":
        print(compare(json.loads(Path(args.first).read_text()), json.loads(Path(args.second).read_text())))
        return
    tasks = json.loads(Path(args.tasks).read_text())["tasks"]
    (cmd_parity if args.cmd == "parity" else cmd_run)(args, tasks)


if __name__ == "__main__":
    main()
