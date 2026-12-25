#!/usr/bin/env python3
"""MTP weight A/B/C/D benchmark for Qwen4-35B-A3B on vLLM (stdlib only; reuses openai_probe/compare_models).

One invocation records one arm against whatever vLLM serves right now, after proving which build that is:

  A  old weights (Tech2wild ee8dacf), MTP=1   -> production component
  B  new MTP weights (Qwen e45bb95),  MTP=1   -> models/tech2wild-qwen4-35b-a3b-w4a16-mtp1207
  C  new MTP weights,                 MTP=2   -> same component, num_speculative_tokens 2
  D  new MTP weights,                 MTP=3   -> same component, num_speculative_tokens 3

  python3 tools/mtp_ab_bench.py run --arm A --out runs/mtp/A.json
  python3 tools/mtp_ab_bench.py compare runs/mtp/A.json runs/mtp/B.json runs/mtp/C.json runs/mtp/D.json

Identity gate (refuses to record otherwise; there is no operator override): a read-only `kubectl get pods` must show
exactly one Ready llamacpp-server pod with a sha256 image digest, TP, max-model-len, max-num-seqs, explicit prefix caching,
an MTP speculative config and no looped plugin. The MTP depth is the pod's, cross-checked against the per-position
spec-decode series in /metrics. /v1/models must serve the pod's model path at the pod's max-model-len, /metrics must
carry the pod's served name and prefix-caching setting, and the pod must be unchanged after the run.
Phases: warmup, single stream (decode tok/s, TTFT), MTP acceptance from vllm:spec_decode_* deltas, 8 concurrent,
~200K needle, tool call, fixed quality prompts. A request error, or a missing, reset or draft-less spec-decode delta in
either measured phase, makes the arm INCOMPLETE. `compare` refuses arms whose identities differ in anything but the
model path and num_speculative_tokens.
"""
import argparse
import copy
import json
import math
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
SA_TOKEN_MOUNT = "/var/run/secrets/kubernetes.io/serviceaccount"
SPEC = ("vllm:spec_decode_num_drafts_total", "vllm:spec_decode_num_draft_tokens_total",
        "vllm:spec_decode_num_accepted_tokens_total")
REQUIRED = ("image_digest", "model_path", "served_model_name", "tensor_parallel_size", "max_model_len",
            "max_num_seqs", "prefix_caching", "speculative_config", "mtp_depth")
QUALITY = Path(__file__).resolve().parent.parent / "workloads" / "compare-prompts.json"
TOOL = {"type": "function", "function": {
    "name": "get_weather", "description": "Get current weather for a city",
    "parameters": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}}}


def get(url, timeout=30):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.read().decode()


def parse_metrics(text):
    out = {}
    for name in SPEC:
        vals = [float(m) for m in re.findall(rf"^{re.escape(name)}{{[^}}]*}} (\S+)$", text, re.M)]
        out[name] = sum(vals) if vals else None
    out["per_pos"] = {}
    for p, v in re.findall(r'^vllm:spec_decode_num_accepted_tokens_per_pos_total{[^}]*position="(\d+)"[^}]*} (\S+)$',
                           text, re.M):
        out["per_pos"][p] = out["per_pos"].get(p, 0.0) + float(v)
    out["model_names"] = sorted(set(re.findall(rf'^{re.escape(SPEC[0])}{{[^}}]*model_name="([^"]*)"', text, re.M)))
    caching = re.findall(r'^vllm:cache_config_info{[^}]*enable_prefix_caching="([^"]*)"', text, re.M)
    out["prefix_caching"] = {"True": True, "False": False}.get(caching[0]) if len(set(caching)) == 1 else None
    return out


def metrics(root):
    """None when /metrics cannot be read, so the phase records as missing instead of crashing or passing."""
    try:
        return parse_metrics(get(root + "/metrics"))
    except Exception:  # noqa: BLE001 - any fetch/parse failure is a missing sample
        return None


def acceptance(before, after):
    if before is None or after is None or any(before[n] is None or after[n] is None for n in SPEC):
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


def spec_problems(phase, sd, depth):
    """Everything that makes a spec-decode delta unusable as an acceptance measurement."""
    if sd is None:
        return [f"{phase}: spec-decode metrics missing"]
    counts = [sd.get(k) for k in ("drafts", "draft_tokens", "accepted")]
    if any(not isinstance(v, (int, float)) or not math.isfinite(v) for v in counts):
        return [f"{phase}: non-finite spec-decode counters {counts}"]
    drafts, draft_tokens, accepted = counts
    if min(counts) < 0:
        return [f"{phase}: spec-decode counters went backwards (server restart?) {counts}"]
    if drafts <= 0 or draft_tokens <= 0:
        return [f"{phase}: no drafts proposed ({drafts} drafts, {draft_tokens} draft tokens)"]
    problems = []
    if accepted > draft_tokens:
        problems.append(f"{phase}: {accepted} accepted > {draft_tokens} draft tokens")
    for key in ("acceptance_rate", "mean_accepted_per_draft"):
        v = sd.get(key)
        if not isinstance(v, (int, float)) or not math.isfinite(v):
            problems.append(f"{phase}: {key} is {v}")
    positions = sd.get("acceptance_by_position") or {}
    if sorted(positions, key=int) != [str(i) for i in range(depth)]:
        problems.append(f"{phase}: acceptance positions {sorted(positions)} do not match MTP depth {depth}")
    elif any(not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0 for v in positions.values()):
        problems.append(f"{phase}: invalid per-position acceptance {positions}")
    return problems


def flag(args, name):
    return args[args.index(name) + 1] if name in args and args.index(name) + 1 < len(args) else None


def as_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def pod_identity(pod):
    """Identity of one llamacpp-server pod from its spec and status. Unknown fields stay None and fail the gate."""
    container = next((c for c in pod["spec"].get("containers", []) if c["name"] == "llamacpp-server"), {})
    status = next((s for s in pod.get("status", {}).get("containerStatuses", []) if s["name"] == "llamacpp-server"), {})
    args = list(container.get("args", []))
    digest = re.search(r"sha256:[0-9a-f]{64}", status.get("imageID") or "")
    try:
        spec = json.loads(flag(args, "--speculative-config") or "null")
    except json.JSONDecodeError:
        spec = None
    depth = spec.get("num_speculative_tokens") if isinstance(spec, dict) and spec.get("method") == "mtp" else None
    served = args[args.index("--served-model-name") + 1] if flag(args, "--served-model-name") else None
    return {
        "pod": pod["metadata"]["name"], "uid": pod["metadata"].get("uid"),
        "image": container.get("image"), "image_digest": digest.group(0) if digest else None,
        "model_path": args[0] if args and args[0].startswith("/models/") else None, "served_model_name": served,
        "tensor_parallel_size": as_int(flag(args, "--tensor-parallel-size")),
        "max_model_len": as_int(flag(args, "--max-model-len")), "max_num_seqs": as_int(flag(args, "--max-num-seqs")),
        "prefix_caching": True if "--enable-prefix-caching" in args and "--no-enable-prefix-caching" not in args
        else None,
        "speculative_config": spec, "mtp_depth": depth if isinstance(depth, int) and depth >= 1 else None,
        "argv": args, "env": container.get("env", []), "volume_mounts": container.get("volumeMounts", []),
        "init_containers": [c.get("name") for c in pod["spec"].get("initContainers", [])],
    }


def identity_problems(ident):
    problems = [f"pod {k} unknown" for k in REQUIRED if ident.get(k) is None]
    if "looped" in json.dumps([ident.get("env"), ident.get("volume_mounts"), ident.get("init_containers")]).lower() \
            or any(e.get("name") == "VLLM_PLUGINS" for e in ident.get("env") or []):
        problems.append("pod runs a looped/plugin build; never benchmark MTP with it")
    return problems


def live_pod():
    """Read-only: the identity of the one Ready, non-terminating llamacpp-server pod. Refuses instead of guessing."""
    try:
        raw = subprocess.run(["kubectl", "-n", "vllm", "get", "pods", "-l", "app=llamacpp-server", "-o", "json"],
                             capture_output=True, text=True, timeout=30, check=True).stdout
    except (OSError, subprocess.SubprocessError) as e:
        raise SystemExit(f"Refusing to record: cannot read the live llamacpp-server pod ({e}); the MTP depth, image and "
                         "flags come only from live state")
    pods = [p for p in json.loads(raw)["items"] if not p["metadata"].get("deletionTimestamp")
            and any(c["type"] == "Ready" and c["status"] == "True" for c in p["status"].get("conditions", []))]
    if len(pods) != 1:
        raise SystemExit(f"Refusing to record: expected exactly one Ready llamacpp-server pod, found {len(pods)}")
    return pod_identity(pods[0])


def gate(arm_name, ident, models, snapshot):
    """Problems binding the arm, the inspected pod and the queried server together; empty means record."""
    arm = ARMS[arm_name]
    problems = identity_problems(ident)
    model = (models or [{}])[0]
    root, length = model.get("root"), model.get("max_model_len")
    if root != ident.get("model_path"):
        problems.append(f"served root {root} contradicts the pod's model path {ident.get('model_path')}")
    if root != "/models/" + arm["dir"]:
        problems.append(f"served root {root} is not arm {arm_name}'s /models/{arm['dir']}")
    if length != CONTEXT or ident.get("max_model_len") != CONTEXT:
        problems.append(f"max_model_len served {length}, pod {ident.get('max_model_len')}, expected {CONTEXT}")
    if ident.get("mtp_depth") != arm["mtp"]:
        problems.append(f"live MTP depth {ident.get('mtp_depth')} is not arm {arm_name}'s {arm['mtp']}")
    if snapshot is None:
        problems.append("/metrics unreadable")
        return problems
    depth = ident.get("mtp_depth") or 0
    if sorted(snapshot["per_pos"], key=int) != [str(i) for i in range(depth)]:
        problems.append(f"/metrics draft positions {sorted(snapshot['per_pos'])} contradict pod MTP depth {depth}")
    if snapshot["model_names"] != [ident.get("served_model_name")]:
        problems.append(f"/metrics model {snapshot['model_names']} is not the pod's {ident.get('served_model_name')}")
    if snapshot["prefix_caching"] is not True:
        problems.append(f"/metrics prefix caching is {snapshot['prefix_caching']}, pod says enabled")
    return problems


def comparable(ident):
    """The identity with only the intentional A/B/C/D differences (model path, MTP depth) and pod name removed."""
    ident = copy.deepcopy(ident)
    for key in ("pod", "uid", "model_path", "mtp_depth"):
        ident.pop(key, None)
    ident["volume_mounts"] = [dict(v, name="kube-api-access") if v.get("mountPath") == SA_TOKEN_MOUNT
                              and re.fullmatch(r"kube-api-access-[a-z0-9]{5}", str(v.get("name"))) else v
                              for v in ident.get("volume_mounts") or []]  # only the token's random suffix varies
    if isinstance(ident.get("speculative_config"), dict):
        ident["speculative_config"].pop("num_speculative_tokens", None)
    argv = ident.get("argv") or []
    if argv:
        argv[0] = "<model>"
    if "--speculative-config" in argv and argv.index("--speculative-config") + 1 < len(argv):
        argv[argv.index("--speculative-config") + 1] = json.dumps(ident.get("speculative_config"), sort_keys=True)
    return ident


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
    server = args.base_url.rsplit("/v1", 1)[0]
    ident = live_pod()
    models = json.loads(get(args.base_url + "/models"))["data"]
    problems = gate(args.arm, ident, models, metrics(server))
    if problems:
        raise SystemExit("Refusing to record: " + "; ".join(problems))

    result = {"arm": args.arm, "expected": arm, "served_root": models[0]["root"],
              "max_model_len": models[0]["max_model_len"], "identity": ident,
              "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "errors": [], "problems": []}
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
    for phase in ("single_stream", "concurrent_8"):
        result["problems"] += spec_problems(phase, result[phase]["spec_decode"], ident["mtp_depth"])
    if not result["long_context"]["needle_found"]:
        result["problems"].append("200K needle not found")
    try:
        after = live_pod()
    except SystemExit as e:
        after = {"pod": f"unreadable: {e}"}
    if comparable(after) != comparable(ident) or after.get("uid") != ident.get("uid"):
        result["problems"].append(f"llamacpp-server pod changed during the run ({ident['pod']} -> {after.get('pod')})")
    result["status"] = "INCOMPLETE" if result["errors"] or result["problems"] else "OK"
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({k: result[k] for k in ("arm", "status", "errors", "problems")}
                     | {"single": {k: v for k, v in result["single_stream"].items() if k != "runs"},
                        "c8": {k: v for k, v in result["concurrent_8"].items() if k != "rounds"},
                        "long": result["long_context"], "tool": f"{tool_ok}/{args.tool_repeats}"}, indent=2))
    return 0 if result["status"] == "OK" else 1


def compare_problems(arms):
    problems = []
    for a in arms:
        ident, name = a.get("identity") or {}, a.get("arm")
        if a.get("status") != "OK":
            problems.append(f"arm {name} is {a.get('status')}")
        problems += [f"arm {name}: {p}" for p in identity_problems(ident)]
        expected = ARMS.get(name)
        if expected is None or ident.get("model_path") != "/models/" + expected["dir"] \
                or ident.get("mtp_depth") != expected["mtp"] or a.get("served_root") != ident.get("model_path"):
            problems.append(f"arm {name}: recorded model {ident.get('model_path')} / MTP {ident.get('mtp_depth')} "
                            f"is not the arm's")
        for phase in ("single_stream", "concurrent_8"):
            problems += [f"arm {name}: {p}" for p in
                         spec_problems(phase, (a.get(phase) or {}).get("spec_decode"), ident.get("mtp_depth") or 0)]
    keys = {json.dumps(comparable(a.get("identity") or {}), sort_keys=True) for a in arms}
    if len(keys) != 1:
        base = comparable(arms[0].get("identity") or {})
        for a in arms[1:]:
            other = comparable(a.get("identity") or {})
            diff = sorted(k for k in base.keys() | other.keys() if base.get(k) != other.get(k))
            if diff:
                problems.append(f"arm {a.get('arm')} differs from arm {arms[0].get('arm')} in {', '.join(diff)}")
    return problems


def compare(paths):
    arms = [json.loads(Path(p).read_text()) for p in paths]
    problems = compare_problems(arms)
    print("| Arm | MTP | 1-stream tok/s | TTFT s | Accept | Mean accepted | 8-conc tok/s | 8-conc accept | 200K TTFT s | needle | tools |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|")
    for a in arms:
        s = a.get("single_stream") or {}
        sd = s.get("spec_decode") or {}
        c = a.get("concurrent_8") or {}
        lc, tc = a.get("long_context") or {}, a.get("tool_call") or {}
        print(f"| {a.get('arm')} | {(a.get('identity') or {}).get('mtp_depth')} | {s.get('decode_tps_median')} | "
              f"{s.get('ttft_s_median')} | {sd.get('acceptance_rate')} | {sd.get('mean_accepted_per_draft')} | "
              f"{c.get('aggregate_tps_median')} | {(c.get('spec_decode') or {}).get('acceptance_rate')} | "
              f"{lc.get('ttft_s')} | {lc.get('needle_found')} | {tc.get('correct')}/{tc.get('total')} |")
    print("\nVerdict: " + ("OK" if not problems else "INCOMPLETE\n- " + "\n- ".join(problems)))
    return 0 if not problems else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--arm", required=True, choices=sorted(ARMS))
    r.add_argument("--base-url", default="http://vllm-service.vllm.svc.cluster.local:8080/v1",
                   help="vLLM directly, not a gateway: /metrics must be the same server as the inspected pod")
    r.add_argument("--model", default="qwen4-35b-a3b")
    r.add_argument("--api-key", default="benchmark")
    r.add_argument("--repeats", type=int, default=5)
    r.add_argument("--rounds", type=int, default=3)
    r.add_argument("--long-tokens", type=int, default=200000)
    r.add_argument("--tool-repeats", type=int, default=5)
    r.add_argument("--timeout", type=int, default=1800)
    r.add_argument("--out", required=True)
    c = sub.add_parser("compare")
    c.add_argument("results", nargs="+")
    args = ap.parse_args()
    return run(args) if args.cmd == "run" else compare(args.results)


if __name__ == "__main__":
    sys.exit(main())
