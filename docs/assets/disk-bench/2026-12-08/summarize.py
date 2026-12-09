#!/usr/bin/env python3
"""Median of each profile per target from the bench JSONL files; prints a markdown table and writes summary.json."""
import json, sys, statistics, collections, os

files = sys.argv[1:]
meta, runs, notes = {}, collections.defaultdict(list), collections.defaultdict(list)
for fn in files:
    for line in open(fn):
        r = json.loads(line)
        k = r["kind"]
        if k == "target-start":
            meta[r["target"]] = {x: r.get(x) for x in ("lane", "node", "host", "path", "via", "disk", "cls", "pool")}
        elif k == "fio":
            runs[(r["target"], r["profile"])].append(r)
        elif k in ("run-error", "target-error"):
            notes[r["target"]].append(f'{r.get("profile", "target")}: {r["error"][:120]}')

def med(xs):
    xs = [x for x in xs if x is not None]
    return statistics.median(xs) if xs else None

out = {}
for tid in meta:
    s = {"n": {}}
    def g(p, f):
        rs = runs.get((tid, p), [])
        s["n"][p] = len(rs)
        return med([f(r["job"]) for r in rs])
    s["commit_iops"] = g("a-commit", lambda j: j["write"]["iops"])
    s["commit_p50_ms"] = g("a-commit", lambda j: j["sync"]["lat_ns"]["percentile"]["50.000000"] / 1e6)
    s["commit_p99_ms"] = g("a-commit", lambda j: j["sync"]["lat_ns"]["percentile"]["99.000000"] / 1e6)
    s["randread_iops"] = g("b-randread", lambda j: j["read"]["iops"])
    s["write_MBs"] = g("c-bulkwrite", lambda j: j["write"]["bw_bytes"] / 1e6)
    s["read_MBs"] = g("d-bulkread", lambda j: j["read"]["bw_bytes"] / 1e6)
    s["files_s"] = g("e-smallfiles", lambda j: 20000 / (j["job_runtime"] / 1000) if j["write"]["io_bytes"] >= 20000 * 16384 else None)
    s["notes"] = notes.get(tid, [])
    temps = [t for p in ("a-commit", "b-randread", "c-bulkwrite", "d-bulkread", "e-smallfiles") for r in runs.get((tid, p), []) for t in (r.get("temps_before") or {}).values() if t is not None]
    s["max_temp_c"] = max(temps) if temps else None
    s["fio_version"] = next((r["fio_version"] for (t, _), rs in runs.items() if t == tid for r in rs), None)
    out[tid] = {**meta[tid], **s}

json.dump(out, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "summary.json"), "w"), indent=1)
f = lambda v, d=0: "—" if v is None else f"{v:,.{d}f}"
print("| Target | Disk | A commits/s (p50 / p99 ms) | B read IOPS | C write MB/s | D read MB/s | E files/s | runs A-E | notes |")
print("|---|---|---|---|---|---|---|---|---|")
for tid, s in out.items():
    n = "/".join(str(s["n"].get(p, 0)) for p in ("a-commit", "b-randread", "c-bulkwrite", "d-bulkread", "e-smallfiles"))
    print(f'| {tid} | {s["disk"]} | {f(s["commit_iops"])} ({f(s["commit_p50_ms"],1)} / {f(s["commit_p99_ms"],1)}) | {f(s["randread_iops"])} | {f(s["write_MBs"])} | {f(s["read_MBs"])} | {f(s["files_s"])} | {n} | {"; ".join(s["notes"])[:90]} |')
