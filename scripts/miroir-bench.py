#!/usr/bin/env python3
"""Drive synthetic remounts in a disposable cluster, then measure kubelet events in Loki."""
import argparse
import json
import math
import re
import statistics
import subprocess
import sys
import time
import uuid
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

NS = "miroir-lab"
IMAGE = "docker.io/library/alpine:3.25.1@sha256:deacde40308b959536d03736c06b3d40e090189155a25fe244ec5c606cf9dc2e"
DRIVERS = {"miroir-standard": "miroir.home-operations.com", "longhorn": "driver.longhorn.io"}


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def check_lab(ns, nodes, targets, uid):
    require(ns["metadata"]["uid"] == uid and ns["metadata"].get("labels", {}).get(
        "storage.vanillax.dev/disposable") == "true", "wrong namespace or missing lab marker")
    names = {n["metadata"]["name"] for n in nodes}
    require(all(n.startswith("lab-") for n in names), "only lab-* clusters are allowed")
    require(len(set(targets)) == 3 and set(targets) <= names, "need three distinct lab workers")
    for node in nodes:
        if node["metadata"]["name"] in targets:
            labels = node["metadata"]["labels"]
            require(labels["kubernetes.io/hostname"] == node["metadata"]["name"]
                    and "node-role.kubernetes.io/control-plane" not in labels, "unexpected worker")


def pod(node, claim=None):
    container = {
        "name": "probe", "image": IMAGE, "imagePullPolicy": "Never" if claim else "IfNotPresent",
        "command": ["sleep", "3600"],
        "securityContext": {"readOnlyRootFilesystem": True, "allowPrivilegeEscalation": False,
                            "capabilities": {"drop": ["ALL"]}},
        "resources": {"requests": {"cpu": "10m", "memory": "16Mi"},
                      "limits": {"memory": "64Mi"}},
    }
    spec = {
        "nodeSelector": {"kubernetes.io/hostname": node}, "containers": [container],
        "terminationGracePeriodSeconds": 1, "restartPolicy": "Never",
        "automountServiceAccountToken": False,
        "securityContext": {"runAsNonRoot": True, "runAsUser": 1000, "runAsGroup": 1000,
                            "fsGroup": 1000, "seccompProfile": {"type": "RuntimeDefault"}},
    }
    if claim:
        spec["volumes"] = [{"name": "data", "persistentVolumeClaim": {"claimName": claim}}]
        container["volumeMounts"] = [{"name": "data", "mountPath": "/data"}]
    return spec


def ready(volume, after):
    status = volume["status"]
    for replica in volume["spec"]["replicas"]:
        leg = status.get("perNode", {}).get(replica["node"], {})
        require(not any(leg.get(k) for k in ("splitBrain", "writebackError")), "unsafe replica")
        if not leg.get("lastProbedAt") or datetime.fromisoformat(leg["lastProbedAt"]).timestamp() <= after:
            return False
        if not leg.get("connected") or leg.get("diskFailed"):
            return False
        if not (leg.get("diskless") if replica.get("diskless") else leg.get("diskState") == "UpToDate"):
            return False
    return status.get("phase") == "Ready" and status.get("readyReplicas") == "2/2"


def run(args):
    def k(*cmd, body=None):
        return subprocess.check_output(
            ["kubectl", "--kubeconfig", args.kubeconfig, "--context", NS, "-n", NS, *cmd],
            input=json.dumps(body) if body else None, text=True, timeout=940).strip()

    def get(*resource):
        return json.loads(k("get", *resource, "-o", "json"))

    def create(kind, spec, version="v1"):
        meta = {"generateName": run_id + "-"}
        if kind == "Pod":
            meta["labels"] = {"storage.vanillax.dev/bench": run_id}
        if kind == "PersistentVolumeClaim":
            meta.update(labels={"backup-exempt": "true"}, annotations={
                "storage.vanillax.dev/backup-exempt-reason": "Disposable lab handover test."})
        resource = dict(apiVersion=version, kind=kind, metadata=meta, spec=spec)
        return json.loads(k("create", "-f", "-", "-o", "json", body=resource))["metadata"]

    def wait(obj, condition):
        k("wait", obj, "--for=" + condition, "--timeout=910s")

    def remove(probe):
        name = probe["name"]
        require(name.startswith(run_id + "-") and
                get("pod", name)["metadata"]["uid"] == probe["uid"], "probe UID changed")
        k("delete", "pod", name, "--timeout=910s")

    def verify(probe):
        def execute(*cmd):
            return k("exec", probe["name"], "--", *cmd)

        if not hashes:
            execute("dd", "if=/dev/urandom", "of=/data/sample", "bs=1M", "count=8", "conv=fsync")
        files = [*hashes] or ["/data/sample"]
        got = {file: digest for digest, file in (line.split() for line in
               execute("sha256sum", *files).splitlines()) if re.fullmatch("[0-9a-f]{64}", digest)}
        require(set(got) == set(files) and (not hashes or hashes == got), "lost or corrupt data")
        hashes.update(got)
        if row["phase"] != "clone":
            file = f"/data/ack-{len(hashes)}"
            execute("dd", "if=/dev/urandom", "of=" + file, "bs=4096", "count=1", "conv=fsync")
            row["record"] = file
            row["ack"] = hashes[file] = execute("sha256sum", file).split()[0]
            require(re.fullmatch("[0-9a-f]{64}", row["ack"]), "missing acknowledgement")

    a, b, remote = args.nodes
    check_lab(get("namespace", NS), get("nodes")["items"], args.nodes, args.uid)
    sc = args.storage_class
    require(get("sc", sc)["provisioner"] == DRIVERS[sc], "wrong driver")
    require(get("volumesnapshotclass", args.snapshot_class)["driver"] == DRIVERS[sc], "wrong snapclass")
    run_id = "bench-" + uuid.uuid4().hex[:10]
    for node in args.nodes:
        warm = create("Pod", pod(node))
        wait("pod/" + warm["name"], "condition=Ready")
        remove(warm)

    hashes = {}
    spec = {"storageClassName": sc, "accessModes": ["ReadWriteOnce"],
            "resources": {"requests": {"storage": "1Gi"}}}
    row = {"phase": "fresh", "run": run_id}
    try:
        def provision(node):
            start = time.monotonic()
            claim = create("PersistentVolumeClaim", spec)["name"]
            probe = create("Pod", pod(node, claim))
            wait("pvc/" + claim, "jsonpath={.status.phase}=Bound")
            row["bound"] = time.monotonic() - start
            pv = get("pvc", claim)["spec"]["volumeName"]
            csi = get("pv", pv)["spec"]["csi"]
            require(csi["driver"] == DRIVERS[sc], "wrong PV driver")
            row.update(claim=claim, pv=pv, handle=csi["volumeHandle"], uid=probe["uid"], node=node)
            wait("pod/" + probe["name"], "condition=Ready")
            verify(probe)
            return probe

        current = provision(a)
        source = row["claim"]
        handle = row["handle"]
        if sc == "miroir-standard":
            volume = get("miroirvolumes.miroir.home-operations.com", handle)
            copies = sorted(r["node"] for r in volume["spec"]["replicas"] if not r.get("diskless"))
            require(copies == sorted([a, b]), "wrong replica layout for two-copy comparison")
            row["copies"] = copies
            row["voters"] = [r["node"] for r in volume["spec"]["replicas"] if r.get("diskless")]
            require(len(row["voters"]) == 1 and row["voters"][0] not in copies,
                    "missing independent vote")
            wait("miroirvolumes.miroir.home-operations.com/" + handle, "jsonpath={.status.phase}=Ready")
            if args.maintenance or args.fault:
                current_volume = get("miroirvolumes.miroir.home-operations.com", handle)
                require(ready(current_volume, time.time() - 120), "stale or unhealthy peers")
        print(json.dumps(dict(row, driver=sc, sha256=hashes["/data/sample"])), flush=True)
        routes = [("same", a), ("cross", b), ("remote", remote), ("return", a)] * args.repeat
        if args.maintenance:
            routes = [("planned", b)]
        if args.fault:
            print(f"Volume {handle}. Isolate one secondary or voter. Type DEGRADED when confirmed.", file=sys.stderr)
            require(sys.stdin.readline().strip() == "DEGRADED", "aborted")
            row = dict(phase="degraded-write", handle=handle)
            start = time.monotonic()
            verify(current)
            print(json.dumps(dict(row, driver=sc, elapsed=time.monotonic() - start)), flush=True)
            print("Press Enter immediately before rejoining the lab peer.", file=sys.stderr)
            require(sys.stdin.readline(), "aborted")
            row = dict(phase="repair", handle=handle)
            start, after = time.monotonic(), time.time()
            while not ready(get("miroirvolumes.miroir.home-operations.com", handle), after):
                require(time.monotonic() - start < 3600, "repair exceeded one hour")
                time.sleep(2)
            print(json.dumps(dict(row, driver=sc, elapsed=time.monotonic() - start)), flush=True)
            routes = [("after-repair", b)]
        previous = a
        for phase, node in routes:
            row = dict(phase=phase, handle=handle, old=current["uid"], origin=previous, node=node,
                       start=time.time_ns())
            if args.maintenance:
                print(f"Waiting for lab drain of {a}, selector storage.vanillax.dev/bench={run_id}", file=sys.stderr)
                wait("pod/" + current["name"], "delete")
                require(get("node", a)["spec"].get("unschedulable"), "worker still schedulable")
            else:
                remove(current)
            current = create("Pod", pod(node, source))
            row["uid"] = current["uid"]
            wait("pod/" + current["name"], "condition=Ready")
            row["end"] = time.time_ns()
            verify(current)
            print(json.dumps(dict(row, driver=sc, sha256=hashes["/data/sample"])), flush=True)
            previous = node
        row = {"phase": "snapshot"}
        remove(current)
        start = time.monotonic()
        snap = create("VolumeSnapshot", {
            "volumeSnapshotClassName": args.snapshot_class,
            "source": {"persistentVolumeClaimName": source}}, "snapshot.storage.k8s.io/v1")["name"]
        wait("volumesnapshot/" + snap, "jsonpath={.status.readyToUse}=true")
        print(json.dumps(dict(row, driver=sc, elapsed=time.monotonic() - start, name=snap)), flush=True)
        row = {"phase": "clone"}
        spec["dataSource"] = {"kind": "VolumeSnapshot", "apiGroup": "snapshot.storage.k8s.io", "name": snap}
        clone = provision(remote)
        require(row["handle"] != handle, "clone reused source")
        remove(clone)
        print(json.dumps(dict(row, driver=sc, sha256=hashes["/data/sample"])), flush=True)
    except Exception as error:
        print(json.dumps(dict(row, driver=sc, failure=type(error).__name__)), flush=True)
        raise


def timings(row, events):
    events = sorted((t, host, msg) for t, host, msg in events if "^" + row["handle"] + '"' in msg)

    def matches(prefix, host, uid):
        return [t for t, h, msg in events if h == host and msg.startswith(prefix)
                and f'UID: "{uid}"' in msg]

    old = row["origin"], row["old"]
    new = row["node"], row["uid"]
    starts = matches("operationExecutor.UnmountVolume started", *old)
    releases = matches("UnmountVolume.TearDown succeeded", *old)
    waits = matches("MountVolume.WaitForAttach entering", *new)
    mounts = matches("MountVolume.MountDevice succeeded", *new)
    require(starts and len(releases) == 1 and len(mounts) == 1, "incomplete or duplicate events")
    begin, release, end = starts[0], releases[0], mounts[0]
    require(begin <= release <= end, "overlap or clock skew")
    require(not any(begin <= t < end and msg.startswith("MountVolume.MountDevice succeeded")
                    for t, _, msg in events), "intervening mount")
    result = {"total": (end - begin) / 1e9, "release": (release - begin) / 1e9}
    retries = [msg for t, host, msg in events if begin <= t <= end and host == row["node"]
               and f'UID: "{row["uid"]}"' in msg and "MountVolume.MountDevice failed" in msg]
    if retries:
        result["mount_retries"] = len(retries)
        result["quorum_waits"] = sum("no quorum" in msg for msg in retries)
    # Miroir skips controller attachment. The kubelet omits WaitForAttach on this path.
    require(waits or row.get("driver") == "miroir-standard", "missing attach wait")
    if waits:
        require(release <= waits[0] <= end, "overlap or clock skew")
        result["mount"] = (end - waits[0]) / 1e9
    return result


def loki(base, row):
    params = urlencode(dict(query='{service_name="talos-system"} |= ' + json.dumps("^" + row["handle"]),
                            start=row["start"] - 5_000_000_000, end=row["end"] + 5_000_000_000, limit=1000))
    req = Request(base.rstrip("/") + "/loki/api/v1/query_range?" + params, headers={"X-Scope-OrgID": "1"})
    with urlopen(req, timeout=30) as response:
        streams = json.load(response)["data"]["result"]
    events = [(int(t), s["stream"]["host_name"], msg) for s in streams for t, msg, *_ in s["values"]]
    require(len(events) < 1000, "log query truncated")
    return events


def talos_events(directory):
    events = []
    for path in directory.glob("*.kubelet.jsonl"):
        node = path.name.removesuffix(".kubelet.jsonl")
        with path.open() as stream:
            for line in stream:
                if "kubernetes.io/csi/" in line:
                    record = json.loads(line[line.index("{"):])
                    events.append((round(record["ts"] * 1_000_000), node, record["msg"]))
    require(events, "no Talos kubelet CSI records")
    return events


def stats(values):
    if not values:
        return {}
    values = sorted(values)
    return {"median": statistics.median(values), "p95": values[math.ceil(.95 * len(values)) - 1],
            "worst": values[-1]}


def backup_rows(objects):
    claims = {o["metadata"]["uid"]: o for o in objects if o["kind"] == "PersistentVolumeClaim"}
    for obj in objects:
        status = obj.get("status", {})
        if obj["kind"] == "Snapshot":
            start = obj["metadata"]["creationTimestamp"]
            end = status.get("timing", {}).get("endTime")
            row = {"phase": "backup", "driver": "kopiur/" + obj["metadata"]["namespace"],
                   "name": obj["metadata"]["name"]}
            if status.get("phase") != "Succeeded" or not status.get("stats", {}).get("sizeBytes") or not end:
                yield dict(row, failure=status.get("phase", "unknown"))
            else:
                yield dict(row, elapsed=(datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds())
        if obj["kind"] == "Restore":
            if not status.get("claims"):
                yield dict(phase="restore", driver="kopiur/" + obj["metadata"]["namespace"],
                           name=obj["metadata"]["name"], incomplete="no observed claims")
            for claim in status.get("claims", {}).values():
                pvc = claims.get(claim["uid"])
                row = {"phase": "restore", "driver": "kopiur/" + obj["metadata"]["namespace"],
                       "name": obj["metadata"]["name"]}
                if not pvc or claim["phase"] != "Populated" or not claim.get("resolved", {}).get("kopiaSnapshotID"):
                    yield dict(row, failure="unverified restore")
                else:
                    start = datetime.fromisoformat(pvc["metadata"]["creationTimestamp"])
                    yield dict(row, elapsed=(datetime.fromisoformat(claim["observedAt"]) - start).total_seconds())


def fio_rows(stream):
    data = stream.read().lstrip()
    runs = 0
    while data:
        result, end = json.JSONDecoder().raw_decode(data)
        data = data[end:].lstrip()
        runs += 1
        jobs = {job["jobname"]: job for job in result["jobs"]}
        for phase in ("write", "read", "commit"):
            job = jobs.get(phase)
            row = {"driver": stream.name, "phase": phase}
            if not job or job["error"]:
                yield dict(row, failure="fio job failed or missing")
            elif phase == "commit":
                yield dict(row, fsync_p99_ns=job["sync"]["lat_ns"]["percentile"]["99.000000"],
                           iops=job["write"]["iops"])
            else:
                yield dict(row, mean_latency_ns=job[phase]["lat_ns"]["mean"],
                           bytes_per_second=job[phase]["bw_bytes"])
    require(runs == 3, "expected three fio runs")


def report(args):
    results = defaultdict(list)
    events = talos_events(args.talos_logs) if args.talos_logs else None
    if args.backup:
        data = backup_rows(json.load(args.input)["items"])
    elif args.fio:
        data = fio_rows(args.input)
    else:
        data = map(json.loads, args.input)
    for row in data:
        phase = row["phase"]
        if "old" in row and "failure" not in row:
            try:
                row.update(timings(row, events if events is not None else loki(args.loki, row)))
            except (RuntimeError, KeyError, OSError, ValueError) as error:
                row["incomplete"] = str(error)
        print(json.dumps(row), file=sys.stderr)
        results[row["driver"], phase].append(row)
    failed = False
    for (driver, phase), rows in results.items():
        failures = sum("failure" in r for r in rows)
        missing = sum("incomplete" in r for r in rows)
        failed |= bool(failures or missing)
        summary = dict(driver=driver, phase=phase, attempts=len(rows), failures=failures, incomplete=missing)
        if any("old" in r for r in rows):
            summary["retried"] = sum("mount_retries" in r for r in rows)
            summary["mount_retries"] = sum(r.get("mount_retries", 0) for r in rows)
            summary["quorum_waits"] = sum(r.get("quorum_waits", 0) for r in rows)
        for key in ("bound", "elapsed", "total", "release", "mount", "fsync_p99_ns",
                    "iops", "mean_latency_ns", "bytes_per_second"):
            values = [r[key] for r in rows if key in r and "failure" not in r]
            if values:
                summary[key] = stats(values)
                if key in ("iops", "bytes_per_second"):
                    summary[key]["worst"] = min(values)
        print(json.dumps(summary))
    return int(failed or not results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(required=True)
    lab = sub.add_parser("run")
    lab.add_argument("--kubeconfig", required=True)
    lab.add_argument("--uid", required=True)
    lab.add_argument("--storage-class", required=True, choices=DRIVERS)
    lab.add_argument("--snapshot-class", required=True)
    lab.add_argument("--nodes", required=True, nargs=3, metavar=("A", "B", "REMOTE"))
    lab.add_argument("--repeat", type=int, default=30)
    mode = lab.add_mutually_exclusive_group()
    mode.add_argument("--maintenance", action="store_true")
    mode.add_argument("--fault", action="store_true")
    lab.set_defaults(func=run)
    summary = sub.add_parser("report")
    source = summary.add_mutually_exclusive_group(required=True)
    source.add_argument("--loki")
    source.add_argument("--talos-logs", type=Path)
    source.add_argument("--backup", action="store_true")
    source.add_argument("--fio", action="store_true")
    summary.add_argument("input")
    summary.set_defaults(func=report)
    args = parser.parse_args()
    if not 1 <= getattr(args, "repeat", 1) <= 100:
        parser.error("--repeat must be 1 to 100")
    if getattr(args, "fault", False) and args.storage_class != "miroir-standard":
        parser.error("--fault requires miroir-standard")
    if args.func is report:
        with (open(args.input) if args.input != "-" else sys.stdin) as stream:
            args.input = stream
            return report(args)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
