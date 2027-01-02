#!/usr/bin/env python3
"""Read Longhorn, Kopiur and kubelet data. Print a review CSV, never apply it."""
import csv
import json
import math
import subprocess
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

GIB = 2**30
PROM = "/api/v1/namespaces/prometheus-stack/services/kube-prometheus-stack-prometheus:9090/proxy/api/v1/query?"
METRIC = "kubelet_volume_stats_used_bytes"
DEPENDENCIES = {
    "artex": "Postgres + keys + data",
    "deal-scout": "Temporal ingest + dashboard SQLite",
    "frigate": "Camera feeds + MQTT + NAS",
    "geocoder": "Ingest CronJob + public archives",
    "gitea": "Runners + Git SSH/HTTP + repositories + Postgres",
    "gitea-actions": "Drain runners + registry access",
    "hermes": "Agent tasks + sessions",
    "hindsight": "Agent API + Postgres + reauthentication",
    "immich": "NAS library + Postgres + ML workers",
    "intercept": "App files + Postgres",
    "karakeep": "Web + search index",
    "loki-stack": "WAL flush + RustFS + StatefulSet",
    "paperless-ngx": "Drain inbox + Celery + media + Postgres",
    "product-bench": "Verified external pg_dump",
    "prometheus-stack": "Independent monitoring during outage + chart persistence",
    "radar-ng": "Pause ingest + upstream weather and map feeds",
    "redis-instance": "Drain Paperless queue",
    "temporal": "Pause workers + check timers and workflow history",
    "vllm": "GPU placement + model cache",
    "wyze-bridge": "Verify enrollment seed and offline session state before enabling the receiver",
}
REBUILD = {
    "geocoder/geocoder-downloads", "geocoder/geocoder-postgres-19-data",
    "imagery/imagery-rust-tiles", "libretranslate/libretranslate-models",
    "radar-ng/openmeteo-data", "radar-ng/basemap-pmtiles", "product-bench/postgres-19-data",
    "redis-instance/redis-master-0", "searxng/redis-data", "worldmonitor/worldmonitor-redis-data",
    "vllm/vllm-compile-cache", "whisper/whisper-models", "immich/immich-ml-cache-rwx",
    "paperless-ngx/paperless-export-pvc",
}


def get(*args):
    return json.loads(subprocess.check_output(["kubectl", "get", *args], timeout=60))


def items(resource):
    return get(resource, "-A", "-o", "json")["items"]


def usage(expression, now):
    query = f"max by (namespace,persistentvolumeclaim) ({expression})"
    response = get("--raw", PROM + urlencode({"query": query, "time": now.timestamp()}))
    if response["status"] != "success" or response.get("warnings"):
        raise RuntimeError("Incomplete Prometheus query")
    return {(r["metric"]["namespace"], r["metric"]["persistentvolumeclaim"]): int(r["value"][1])
            for r in response["data"]["result"]}


def propose(ns, name, storage, modes, request, peak, protected, exempt, growth=None):
    size = max(1, math.ceil(request))
    fixed = (ns in {"container-registry", "loki-stack"}
             or (ns == "imagery" and name == "imagery-rust-tiles")
             or (ns == "prometheus-stack" and name.startswith("prometheus-kube-prometheus-stack-prometheus-db-")))
    if peak is not None and not fixed:
        size = min(size, math.ceil(peak / GIB + max(peak / GIB / 2, (growth or 0) * 30 / 14) + 1))
    action, check = "hold for offline copy", "tree hashes + ownership + app records"
    destination = "miroir-standard"
    if not protected and not exempt:
        return "HOLD", size, "resolve coverage", "recovery drill"
    if protected:
        action = "quiesce + Kopiur restore"
        if "postgres" in name or name == "hindsight-db-19-pvc":
            check = "clean startup + known rows + integrity checks"
        if name == "deal-scout-data":
            check = "hash + SQLite integrity + feedback records"
    elif f"{ns}/{name}" in REBUILD or storage == "longhorn-scratch":
        action, check = "rebuild", "successful refill + sample query"
        if storage == "longhorn-scratch":
            destination, size = "emptyDir", math.ceil(request)
        elif "ReadWriteMany" in modes:
            destination, size = "truenas-nfs", math.ceil(request)
        elif name == "vllm-compile-cache":
            destination, size = "emptyDir", math.ceil(request)
    if modes != ["ReadWriteOnce"] and destination != "truenas-nfs":
        destination, action = "HOLD", "review access mode"
    return destination, size, action, check


def backup_bytes(policy, snapshots):
    """Match the latest policy outcome to its actual upload. Zero is distinct from missing evidence."""
    state = policy.get("status", {})
    cells = state.get("runOutcome", {}).get("cells", [])
    if len(cells) != 1 or cells[0].get("verdict") != "Succeeded":
        return None
    upload = snapshots.get((policy["metadata"]["namespace"], cells[0].get("snapshot")), {})
    status = upload.get("status", {})
    if (status.get("phase") != "Succeeded" or not (status.get("snapshot") or {}).get("kopiaSnapshotID")
            or upload.get("spec", {}).get("policyRef", {}).get("name") != policy["metadata"]["name"]
            or not state.get("lastSuccessfulSnapshot")
            or (status.get("timing") or {}).get("endTime") != state["lastSuccessfulSnapshot"]):
        return None
    return (status.get("stats") or {}).get("sizeBytes")


def validation_target(pvc):
    meta = pvc["metadata"]
    return ((meta["namespace"], meta["name"]) == ("miroir-canary", "recovered")
            and meta.get("labels", {}).get("argocd.argoproj.io/instance") == "infrastructure-miroir"
            and pvc["spec"].get("dataSourceRef") == {
                "apiGroup": "kopiur.home-operations.com", "kind": "Restore", "name": "from-rustfs"})


def inventory(now, uploads):
    snapshots = {(s["metadata"]["namespace"], s["metadata"]["name"]): s for s in uploads}
    claims = items("pvc")
    handles = {p["metadata"]["name"]: p["spec"]["csi"]["volumeHandle"] for p in items("pv")
               if p["spec"].get("csi", {}).get("driver") == "driver.longhorn.io"}
    volumes = {v["metadata"]["name"]: v for v in items("volumes.longhorn.io")}
    replicas = Counter(r["spec"]["volumeName"] for r in items("replicas.longhorn.io")
                       if r["spec"].get("active") and not r["spec"].get("failedAt"))
    policies = {}
    for policy in items("snapshotpolicies.kopiur.home-operations.com"):
        for source in policy["spec"]["sources"]:
            if "pvc" in source:
                policies[policy["metadata"]["namespace"], source["pvc"]["name"]] = policy
    used = usage(METRIC, now)
    prior = usage(METRIC + " offset 14d", now)
    peaks = usage(f"max_over_time({METRIC}[15d])", now)
    for pvc in claims:
        spec, meta = pvc["spec"], pvc["metadata"]
        storage = spec.get("storageClassName") or ""
        if storage == "longhorn-kopiur-staging-local" or validation_target(pvc):
            continue
        handle = handles.get(spec.get("volumeName"))
        if not handle and not storage.startswith("longhorn"):
            continue
        if handle not in volumes or pvc["status"]["phase"] != "Bound":
            raise RuntimeError(f"Reconcile unbound or missing volume for {meta['name']}")
        ns, name = key = meta["namespace"], meta["name"]
        volume = volumes[handle]
        status = volume["status"]
        count = replicas[handle]
        if count != volume["spec"]["numberOfReplicas"]:
            raise RuntimeError(f"Recheck replica count for {ns}/{name}")
        request = int(volume["spec"]["size"]) / GIB
        actual = int(status["actualSize"]) / GIB
        age = now - datetime.fromisoformat(meta["creationTimestamp"].replace("Z", "+00:00"))
        growth = None
        if age >= timedelta(days=14) and key in prior and key in used:
            growth = (used[key] - prior[key]) / GIB
        annotations = meta.get("annotations", {})
        app = (annotations.get("argocd.argoproj.io/tracking-id", "").split(":")[0]
               or meta.get("labels", {}).get("app.kubernetes.io/name") or ns)
        exempt = (meta.get("labels", {}).get("backup-exempt") == "true"
                  and annotations.get("storage.vanillax.dev/backup-exempt-reason"))
        policy = policies.get(key)
        backup = "exempt" if exempt else "MISSING"
        success = path = ""
        size_bytes = backup_bytes(policy, snapshots) if policy else None
        if policy:
            state = policy.get("status", {})
            cells = state.get("runOutcome", {}).get("cells", [])
            backup = "/".join(c["verdict"] for c in cells) or "unknown"
            success = state.get("lastSuccessfulSnapshot", "")
            path = state.get("resolved", {}).get("identity", {}).get("sourcePath", "")
        modes = spec["accessModes"]
        dest, size, action, check = propose(ns, name, storage, modes, request, peaks.get(key), bool(policy), exempt, growth)
        if policy and (backup != "Succeeded" or not success or not path):
            action = "HOLD until successful protected backup"
        elif policy and not size_bytes:
            action = "verify source before migration"
            check = "compare offline source with empty or unverified upload before any cutover"
        yield dict(application=app, namespace=ns, pvc=name, storage_class=storage,
                   access_mode="/".join(modes), state=status["state"], health=status["robustness"],
                   request=spec["resources"]["requests"]["storage"], provisioned_gib=request,
                   used_gib=used[key] / GIB if key in used else None,
                   peak_15d_gib=peaks[key] / GIB if key in peaks else None, growth_14d_gib=growth,
                   actual_gib=actual, replicas=count, replica_estimate_gib=count * actual,
                   backup=backup, backup_bytes=size_bytes, last_success_utc=success, kopia_path=path, destination=dest,
                   proposed_gib=size, dependencies=DEPENDENCIES.get(ns, "Stop all " + ns + " writers"),
                   migration=action, verify=check,
                   rollback="revert pod template" if storage == "longhorn-scratch" else "reconcile writes then remount old PVC")


def observed_runs(snapshots, since):
    for snapshot in snapshots:
        state = snapshot.get("status", {})
        sources = state.get("resolved", {}).get("sources", [])
        end = state.get("timing", {}).get("endTime")
        start = datetime.fromisoformat(snapshot["metadata"]["creationTimestamp"].replace("Z", "+00:00"))
        if start < since or not end or len(sources) != 1:
            continue
        yield sources[0].get("pvc"), start, datetime.fromisoformat(end)


def overlap(rows, snapshots, since):
    sizes = {r["namespace"] + "/" + r["pvc"]: int(r["proposed_gib"]) for r in rows}
    events = []
    for key, start, end in observed_runs(snapshots, since):
        if key in sizes:
            events.append((start, 1, sizes[key]))
            events.append((end, -1, sizes[key]))
    return len(events) // 2, *peak_overlap(events)


def peak_overlap(events):
    active = total = max_count = max_gib = 0
    for _, delta, size in sorted(events):
        active += delta
        total += size * delta
        max_count = max(max_count, active)
        max_gib = max(max_gib, total)
    return max_count, max_gib


def main():
    now = datetime.now(timezone.utc)
    uploads = items("snapshots.kopiur.home-operations.com")
    rows = sorted(inventory(now, uploads), key=lambda r: (r["namespace"], r["pvc"]))
    if not rows:
        raise RuntimeError("No Longhorn workload claims found")
    print(f"{now.isoformat()} | {len(rows)} claims", file=sys.stderr)
    for key in ("provisioned_gib", "used_gib", "growth_14d_gib", "actual_gib", "replica_estimate_gib"):
        values = [r[key] for r in rows if r[key] is not None]
        print(f"{key} {sum(values):.3f} ({len(values)} claims)", file=sys.stderr)
    for dest in sorted({r["destination"] for r in rows}):
        group = [r for r in rows if r["destination"] == dest]
        clones = sorted((r["proposed_gib"] for r in group if r["kopia_path"]), reverse=True)
        print(dest, len(group), "claims", sum(r["proposed_gib"] for r in group),
              "GiB, largest four stages (GiB)", clones[:4], file=sys.stderr)
    runs, count, peak = overlap(rows, uploads, now - timedelta(days=7))
    print(f"{runs} retained runs, peak overlap {count}, peak proposed staging {peak} GiB", file=sys.stderr)
    writer = csv.DictWriter(sys.stdout, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: round(v, 6) if isinstance(v, float) else v for k, v in row.items()})


if __name__ == "__main__":
    main()
