"""Check Omni settings, cluster status and S3 inventory. Read-only, no secret resources."""
import json
import re
import subprocess
import sys
import time

CLUSTER = "talos-prod-cluster-v2"
HOUR = 3600


def get(*args):
    raw = subprocess.check_output(["omnictl", "get", *args, "-o", "json"], text=True, timeout=90)
    # omnictl emits consecutive pretty-printed objects, not a JSON list.
    decoder = json.JSONDecoder()
    objects = []
    cursor = 0
    while cursor < len(raw):
        if raw[cursor].isspace():
            cursor += 1
            continue
        obj, cursor = decoder.raw_decode(raw, cursor)
        objects.append(obj)
    return objects


def check(now):
    overall, = get("etcdbackupoverallstatuses", "etcdbackup-overall-status")
    if overall["spec"]["configurationname"] != "s3" or overall["spec"]["configurationerror"]:
        raise ValueError("S3 backup store is not ready")
    cluster, = get("clusters", CLUSTER)
    schedule = cluster["spec"]["backupconfiguration"] or {}
    if not schedule.get("enabled") or schedule["interval"]["seconds"] != HOUR:
        raise ValueError("expected hourly backups")
    state, = get("etcdbackupstatuses", CLUSTER)
    status = state["spec"]
    if status["status"] != 1 or status["error"]:
        raise ValueError("latest cluster backup attempt did not succeed")
    success = status["lastbackuptime"]["seconds"]
    if status["lastbackupattempt"] != status["lastbackuptime"]:
        raise ValueError("last attempt differs from last success")
    rows = get("etcdbackups", "-l", "omni.sidero.dev/cluster=" + CLUSTER)
    if not rows:
        raise ValueError("no backups in S3")
    newest = max(rows, key=lambda row: row["spec"]["createdat"]["seconds"])
    item = newest["spec"]
    created = item["createdat"]["seconds"]
    age = now - created
    if newest["metadata"]["id"] != f"{CLUSTER}-{created}":
        raise ValueError("unexpected cluster or timestamp")
    if not re.fullmatch(r"[0-9A-F]{16}\.snapshot", item["snapshot"]) or item["size"] <= 0:
        raise ValueError("invalid or empty snapshot")
    if not 0 <= age <= HOUR * 1.5 or not 0 <= success - created <= 600:
        raise ValueError("stale object, clock skew or mismatch with successful upload")
    return {"cluster": CLUSTER, "age_seconds": age, "bytes": item["size"],
            "snapshot": item["snapshot"], "objects_seen": len(rows)}


if __name__ == "__main__":
    try:
        print(json.dumps(check(int(time.time()))))
    except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(f"Omni etcd check failed: {exc}")
