#!/usr/bin/env python3
"""MTP weight A/B/C/D benchmark for Qwen4-35B-A3B on vLLM (stdlib only; reuses openai_probe/compare_models).

One invocation records one arm against whatever vLLM serves right now, after proving which build that is:

  A  old weights (Tech2wild ee8dacf), MTP=1   -> production component
  B  new MTP weights (Qwen e45bb95),  MTP=1   -> models/tech2wild-qwen4-35b-a3b-w4a16-mtp1207
  C  new MTP weights,                 MTP=2   -> same component, num_speculative_tokens 2
  D  new MTP weights,                 MTP=3   -> same component, num_speculative_tokens 3

  python3 tools/mtp_ab_bench.py run --arm A --out runs/mtp/A.json
  python3 tools/mtp_ab_bench.py compare runs/mtp/A.json runs/mtp/B.json runs/mtp/C.json runs/mtp/D.json

Identity gate (refuses to record otherwise): /v1/models root path and max_model_len 262144, plus the live pod's
--speculative-config and image digest read with a read-only `kubectl get pods`. Phases: warmup, single stream
(decode tok/s, TTFT), MTP acceptance from vllm:spec_decode_* deltas, 8 concurrent, ~200K needle, tool call,
fixed quality prompts (#4260 hardbench was not merged). Any request error or missing metric makes the arm INCOMPLETE.
"""
import argparse
import json
import re
import statistics
import subprocess
import sys
import time
import urllib.request
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_models import build_body  # noqa: E402
from concurrency_probe import one_round  # noqa: E402
from openai_probe import stream_chat, synthetic_prompt  # noqa: E402

ARMS = {
    "A": {"dir": "Qwen4-35B-A3B-W4A16-FP8PLE-ee8dacf40c7a", "mtp": 1},
    "B": {"dir": "Qwen4-35B-A3B-W4A16-FP8PLE-ee8dacf40c7a-mtp-e45bb9529f2e", "mtp": 1},
    "C": {"dir": "Qwen4-35B-A3B-W4A16-FP8PLE-ee8dacf40c7a-mtp-e45bb9529f2e", "mtp": 2},
    "D": {"dir": "Qwen4-35B-A3B-W4A16-FP8PLE-ee8dacf40c7a-mtp-e45bb9529f2e", "mtp": 3},
}
CONTEXT = 262144
SPEC = ("vllm:spec_decode_num_drafts_total", "vllm:spec_decode_num_draft_tokens_total",
        "vllm:spec_decode_num_accepted_tokens_total")
QUALITY = Path(__file__).resolve().parent.parent / "workloads" / "compare-prompts.json"
TOOL = {"type": "function", "function": {
    "name": "get_weather", "description": "Get current weather for a city",
    "parameters": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}}}


def get(url, timeout=30):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.read().decode()


def metrics(root):
    text = get(root + "/metrics")
    out = {}
    for name in SPEC:
        vals = [float(m) for m in re.findall(rf"^{re.escape(name)}{{[^}}]*}} (\S+)$", text, re.M)]
        out[name] = sum(vals) if vals else None
    pos = re.findall(r'^vllm:spec_decode_num_accepted_tokens_per_pos_total{[^}]*position="(\d+)"[^}]*} (\S+)$', text, re.M)
    out["per_pos"] = {p: float(v) for p, v in pos}
    return out


def acceptance(before, after):
    if any(before[n] is None or after[n] is None for n in SPEC):
        return None
    drafts = after[SPEC[0]] - before[SPEC[0]]
    draft_tokens = after[SPEC[1]] - before[SPEC[1]]
    accepted = after[SPEC[2]] - before[SPEC[2]]
    per_pos = {p: round((after["per_pos"].get(p, 0) - before["per_pos"].get(p, 0)) / drafts, 4) if drafts else None
               for p in sorted(after["per_pos"])}
    return {"drafts": drafts, "draft_tokens": draft_tokens, "accepted": accepted,
            "acceptance_rate": round(accepted / draft_tokens, 4) if draft_tokens else None,
            "mean_accepted_per_draft": round(accepted / drafts, 4) if drafts else None,
            "acceptance_by_position": per_pos}


def live_pod():
    """Read-only: the one Ready, non-terminating vllm-server pod's image digest and speculative config."""
    raw = subprocess.run(["kubectl", "-n", "vllm", "get", "pods", "-l", "app=vllm-server", "-o", "json"],
                         capture_output=True, text=True, timeout=30, check=True).stdout
    pods = [p for p in json.loads(raw)["items"] if not p["metadata"].get("deletionTimestamp")
            and any(c["type"] == "Ready" and c["status"] == "True" for c in p["status"].get("conditions", []))]
    if len(pods) != 1:
        raise SystemExit(f"Expected exactly one Ready vllm-server pod, found {len(pods)}; wait for the rollout")
    pod = pods[0]
    container = next(c for c in pod["spec"]["containers"] if c["name"] == "vllm-server")
    args = container.get("args", [])
    spec = json.loads(args[args.index("--speculative-config") + 1]) if "--speculative-config" in args else None
    status = next(s for s in pod["status"]["containerStatuses"] if s["name"] == "vllm-server")
    flags = {f: args[args.index(f) + 1] for f in ("--max-model-len", "--max-num-seqs", "--kv-cache-dtype",
                                                  "--gpu-memory-utilization") if f in args}
    flags["--enable-prefix-caching"] = "--enable-prefix-caching" in args
    return {"pod": pod["metadata"]["name"], "image_id": status["imageID"], "model_path": args[0],
            "speculative_config": spec, "flags": flags}


def single(args, n):
    rows = []
    for i in range(n):
        text = f"[run {uuid.uuid4().hex[:12]}]\nExplain how a write-ahead log makes a database crash-safe, in about 400 words of plain prose."
        rows.append(stream_chat(args.base_url, build_body(args.model, text, 512, "off", 100 + i),
                                api_key=args.api_key, timeout=args.timeout))
    return rows


def med(rows, key):
    vals = [r[key] for r in rows if r.get(key) is not None]
    return round(statistics.median(vals), 3) if vals else None


def run(args):
    arm = ARMS[args.arm]
    models = json.loads(get(args.base_url + "/models"))["data"]
    root, length = models[0].get("root"), models[0].get("max_model_len")
    pod = live_pod() if not args.no_kubectl else {"speculative_config": {"num_speculative_tokens": args.expect_mtp}}
    problems = []
    if root != "/models/" + arm["dir"]:
        problems.append(f"served root {root} is not arm {args.arm}'s /models/{arm['dir']}")
    if length != CONTEXT:
        problems.append(f"max_model_len {length} != {CONTEXT}")
    if (pod["speculative_config"] or {}).get("num_speculative_tokens") != arm["mtp"]:
        problems.append(f"live MTP depth {pod['speculative_config']} != {arm['mtp']}")
    if problems:
        raise SystemExit("Refusing to record: " + "; ".join(problems))

    server = args.base_url.rsplit("/v1", 1)[0]
    result = {"arm": args.arm, "expected": arm, "served_root": root, "max_model_len": length, "pod": pod,
              "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "errors": []}
    single(args, 2)  # warmup: CUDA graphs, prefix cache paths; not recorded

    before = metrics(server)
    rows = single(args, args.repeats)
    result["single_stream"] = {"decode_tps_median": med(rows, "decode_tps"), "ttft_s_median": med(rows, "ttft_s"),
                               "runs": [{k: r[k] for k in ("decode_tps", "ttft_s", "e2e_s", "usage", "error")} for r in rows]}
    result["single_stream"]["spec_decode"] = acceptance(before, metrics(server))

    before = metrics(server)
    conc = argparse.Namespace(base_url=args.base_url, model=args.model, api_key=args.api_key,
                              max_tokens=256, timeout=args.timeout)
    rounds = [one_round(conc, 8, r) for r in range(args.rounds)]
    result["concurrent_8"] = {"aggregate_tps_median": round(statistics.median(r["aggregate_tps"] for r in rounds), 1),
                              "rounds": rounds, "spec_decode": acceptance(before, metrics(server))}

    long_text = f"[run {uuid.uuid4().hex[:12]}]\n" + synthetic_prompt(args.long_tokens)
    r = stream_chat(args.base_url, build_body(args.model, long_text, 256, "off", 7), api_key=args.api_key,
                    timeout=args.timeout)
    result["long_context"] = {"prompt_tokens": (r["usage"] or {}).get("prompt_tokens"), "ttft_s": r["ttft_s"],
                              "decode_tps": r["decode_tps"], "needle_found": "JADE-4471" in r["content"],
                              "error": r["error"]}

    tool_ok = 0
    tool_runs = []
    for i in range(args.tool_repeats):
        body = build_body(args.model, "What's the weather in Rotterdam right now?", 512, "off", 200 + i)
        body["tools"], body["tool_choice"] = [TOOL], "auto"
        r = stream_chat(args.base_url, body, api_key=args.api_key, timeout=args.timeout)
        name, arguments = "", ""
        for chunk in r["tool_calls"]:
            for call in chunk:
                fn = call.get("function", {})
                name += fn.get("name") or ""
                arguments += fn.get("arguments") or ""
        try:
            ok = name == "get_weather" and "rotterdam" in json.loads(arguments).get("city", "").lower()
        except (json.JSONDecodeError, AttributeError):
            ok = False
        tool_ok += ok
        tool_runs.append({"name": name, "arguments": arguments, "ok": ok, "error": r["error"]})
    result["tool_call"] = {"correct": tool_ok, "total": args.tool_repeats, "runs": tool_runs}

    quality = []
    for spec in json.loads(QUALITY.read_text())["prompts"]:
        text = synthetic_prompt(spec["synthetic_tokens"]) if spec.get("synthetic_tokens") else spec["prompt"]
        r = stream_chat(args.base_url, build_body(args.model, text, spec["max_tokens"], "off", 1234),
                        api_key=args.api_key, timeout=args.timeout)
        quality.append({"id": spec["id"], "expect_ok": spec.get("expect") in r["content"] if spec.get("expect") else None,
                        "answer": r["content"], "decode_tps": r["decode_tps"], "error": r["error"]})
    result["quality"] = quality

    for part in rows + [x for rd in rounds for x in rd["requests"]] + tool_runs + quality + [result["long_context"]]:
        if part.get("error"):
            result["errors"].append(part["error"])
    missing = result["single_stream"]["spec_decode"] is None
    result["status"] = "INCOMPLETE" if result["errors"] or missing or not result["long_context"]["needle_found"] else "OK"
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({k: result[k] for k in ("arm", "status", "errors")}
                     | {"single": {k: v for k, v in result["single_stream"].items() if k != "runs"},
                        "c8_tps": result["concurrent_8"]["aggregate_tps_median"],
                        "long": result["long_context"], "tool": f"{tool_ok}/{args.tool_repeats}"}, indent=2))
    return 0 if result["status"] == "OK" else 1


def compare(paths):
    arms = [json.loads(Path(p).read_text()) for p in paths]
    images = {a["pod"].get("image_id") for a in arms}
    flags = {json.dumps(a["pod"].get("flags"), sort_keys=True) for a in arms}
    verdict = "OK"
    if len(images) != 1 or len(flags) != 1:
        verdict = "INCOMPLETE: arms ran on different images or flags"
    if any(a["status"] != "OK" for a in arms):
        verdict = "INCOMPLETE: an arm has errors"
    print(f"| Arm | MTP | 1-stream tok/s | TTFT s | Accept | Mean accepted | 8-conc tok/s | 200K TTFT s | needle | tools |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|---|---|")
    for a in arms:
        s, sd = a["single_stream"], a["single_stream"]["spec_decode"] or {}
        print(f"| {a['arm']} | {a['expected']['mtp']} | {s['decode_tps_median']} | {s['ttft_s_median']} | "
              f"{sd.get('acceptance_rate')} | {sd.get('mean_accepted_per_draft')} | "
              f"{a['concurrent_8']['aggregate_tps_median']} | {a['long_context']['ttft_s']} | "
              f"{a['long_context']['needle_found']} | {a['tool_call']['correct']}/{a['tool_call']['total']} |")
    print(f"\nVerdict: {verdict}")
    return 0 if verdict == "OK" else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--arm", required=True, choices=sorted(ARMS))
    r.add_argument("--base-url", default="http://vllm-service.vllm.svc.cluster.local:8080/v1",
                   help="vLLM directly, not LiteLLM: /metrics must be the same server")
    r.add_argument("--model", default="qwen4-35b-a3b")
    r.add_argument("--api-key", default="benchmark")
    r.add_argument("--repeats", type=int, default=5)
    r.add_argument("--rounds", type=int, default=3)
    r.add_argument("--long-tokens", type=int, default=200000)
    r.add_argument("--tool-repeats", type=int, default=5)
    r.add_argument("--timeout", type=int, default=1800)
    r.add_argument("--no-kubectl", action="store_true", help="only when kubectl cannot reach the API")
    r.add_argument("--expect-mtp", type=int, help="with --no-kubectl: the MTP depth you deployed")
    r.add_argument("--out", required=True)
    c = sub.add_parser("compare")
    c.add_argument("results", nargs="+")
    args = ap.parse_args()
    return run(args) if args.cmd == "run" else compare(args.results)


if __name__ == "__main__":
    sys.exit(main())
