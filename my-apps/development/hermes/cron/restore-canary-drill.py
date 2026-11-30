#!/usr/bin/env python3
"""End-to-end kopiur restore drill for namespace restore-canary only (docs/disaster-recovery.md#the-restore-canary).

Monthly Hermes cron runs the full drill; --check only reads the namespace's last-drill-* annotations.
Exit codes: 0 pass/fresh, 1 failed or stale drill, 2 could not check.
"""
import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import uuid

NS = "restore-canary"
PVC = "restore-canary-data"
RESTORE = "restore-canary-data-restore"
POLICY = "restore-canary-data"
APP = "my-apps-restore-canary"
ANN = "restore-canary.vanillax.dev/"
LOCK = os.path.join(os.environ.get("HERMES_HOME", "/opt/data"), "state", "restore-canary-drill.lock")
RECORDED = False


def kubectl(*args, input_=None, check=True):
    r = subprocess.run(["kubectl", *args], input=input_, capture_output=True, text=True, timeout=120)
    if check and r.returncode != 0:
        raise RuntimeError(f"kubectl {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout


def kjson(*args):
    return json.loads(kubectl(*args, "-o", "json"))


def log(msg):
    print(f"[{dt.datetime.now(dt.timezone.utc).strftime('%H:%M:%SZ')}] {msg}", flush=True)


def wait(desc, fn, timeout, every=10):
    end = time.time() + timeout
    while time.time() < end:
        try:
            v = fn()
            if v:
                return v
        except Exception:
            pass
        time.sleep(every)
    raise TimeoutError(f"timed out after {timeout}s waiting for {desc}")


def running_pod():
    pods = kjson("get", "pods", "-n", NS, "-l", "app.kubernetes.io/name=restore-canary")["items"]
    for p in pods:
        if p["status"].get("phase") == "Running" and not p["metadata"].get("deletionTimestamp") and all(
            c.get("ready") for c in p["status"].get("containerStatuses", [])
        ):
            return p["metadata"]["name"]
    return None


def exec_sh(pod, cmd):
    return kubectl("exec", "-n", NS, pod, "-c", "sleeper", "--", "sh", "-c", cmd)


def record(result, final=True, **fields):
    global RECORDED
    anns = {ANN + "last-drill-result": result, ANN + "last-drill-at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    anns.update({ANN + "last-drill-" + k: str(v) for k, v in fields.items()})
    kubectl("annotate", "namespace", NS, "--overwrite", *[f"{k}={v}" for k, v in anns.items()])
    RECORDED = RECORDED or final
    log(f"recorded {result} on namespace {NS}")


def drill():
    pod = wait("running canary pod", running_pod, 120)
    token = f"{uuid.uuid4()} {dt.datetime.now(dt.timezone.utc).isoformat()}"
    exec_sh(pod, f"printf '%s\\n' '{token}' > /data/drill-sentinel && sync")
    want = hashlib.sha256((token + "\n").encode()).hexdigest()
    got = exec_sh(pod, "sha256sum /data/drill-sentinel").split()[0]
    if got != want:
        raise RuntimeError(f"sentinel write mismatch {got} != {want}")
    log(f"sentinel written on {pod}, sha256 {want[:16]}")

    snap = f"{POLICY}-drill-{dt.datetime.now(dt.timezone.utc).strftime('%Y%m%d%H%M%S')}"
    manifest = {
        "apiVersion": "kopiur.home-operations.com/v1alpha1",
        "kind": "Snapshot",
        "metadata": {"name": snap, "namespace": NS},
        "spec": {"policyRef": {"name": POLICY}, "description": "restore-canary drill"},
    }
    kubectl("create", "-f", "-", input_=json.dumps(manifest))
    log(f"created Snapshot {snap}")

    def snap_done():
        s = kjson("get", "snapshot", "-n", NS, snap).get("status", {})
        if s.get("phase") == "Failed":
            raise SystemExit(f"FAIL snapshot {snap} failed: {json.dumps(s)[:400]}")
        return s if s.get("phase") == "Succeeded" else None

    s = wait(f"snapshot {snap}", snap_done, 900)
    snap_done_at = dt.datetime.now(dt.timezone.utc)
    our_id = snapshot_id(s)
    log(f"snapshot {snap} Succeeded, kopia id {our_id or 'n/a'}")

    record("running", final=False, snapshot=snap)  # a drill killed mid-way must not leave the old pass standing
    old_pv = kjson("get", "pvc", "-n", NS, PVC)["spec"]["volumeName"]
    kubectl("delete", "restore", "-n", NS, RESTORE, "--wait=false")
    kubectl("delete", "pvc", "-n", NS, PVC, "--wait=false")
    kubectl("delete", "pod", "-n", NS, "-l", "app.kubernetes.io/name=restore-canary", "--wait=false")
    log(f"deleted Restore, PVC ({old_pv}) and pod; waiting for Argo to recreate")
    kubectl("annotate", "application", "-n", "argocd", APP, "--overwrite", "argocd.argoproj.io/refresh=normal", check=False)

    def restored():
        r = kjson("get", "restore", "-n", NS, RESTORE)
        if r["metadata"]["creationTimestamp"] < snap_done_at.strftime("%Y-%m-%dT%H:%M:%SZ"):
            return None
        pvc = kjson("get", "pvc", "-n", NS, PVC)
        if pvc["status"].get("phase") != "Bound" or pvc["spec"].get("volumeName") == old_pv:
            return None
        return r

    r = wait("Argo-recreated Restore + newly bound PVC", restored, 1800, every=15)
    resolved = r.get("status", {}).get("resolved", {})
    pinned = resolved.get("pinnedAt", "")
    snap_id = resolved.get("kopiaSnapshotID", "")
    our_id = our_id or snapshot_id(kjson("get", "snapshot", "-n", NS, snap).get("status", {}))
    log(f"Restore pinnedAt={pinned} kopiaSnapshotID={snap_id} (drill snapshot id={our_id or 'n/a'})")
    if our_id and snap_id != our_id:
        record("fail", reason="wrong-snapshot", snapshot=snap)
        raise SystemExit(f"FAIL Restore used {snap_id}, drill snapshot is {our_id}")
    if not pinned or pinned[:19] < snap_done_at.strftime("%Y-%m-%dT%H:%M:%S"):
        record("fail", reason="stale-pin", snapshot=snap)
        raise SystemExit(f"FAIL Restore pinned {pinned}, older than drill snapshot {snap_done_at.isoformat()}")

    pod = wait("canary pod on restored PVC", running_pod, 600)
    got = exec_sh(pod, "sha256sum /data/drill-sentinel").split()[0]
    if got != want:
        record("fail", reason="hash-mismatch", snapshot=snap)
        raise SystemExit(f"FAIL restored sentinel sha256 {got} != {want}")
    record("pass", snapshot=snap, kopia_id=snap_id or our_id, sha256=want[:16])
    log(f"PASS restored sentinel matches on {pod}")


def snapshot_id(status):
    """kopia snapshot id from a Snapshot status; the logTail is the fallback when status.snapshot is not set yet."""
    sid = (status.get("snapshot") or {}).get("kopiaSnapshotID")
    if sid:
        return sid
    m = re.search(r"Snapshot created: ([0-9a-f]{16,})", status.get("logTail") or "")
    return m.group(1) if m else ""


def drill_status(annotations, now, max_age_days):
    """(ok, message) from the namespace annotations; ok only for a pass no older than max_age_days."""
    res, at = annotations.get(ANN + "last-drill-result"), annotations.get(ANN + "last-drill-at")
    if not at:
        return False, "restore-canary: no drill recorded"
    try:
        when = dt.datetime.fromisoformat(at.replace("Z", "+00:00"))
    except ValueError:
        return False, f"restore-canary: unreadable last-drill-at {at!r}"
    if when.tzinfo is None:
        when = when.replace(tzinfo=dt.timezone.utc)
    age = (now - when).days
    reason = annotations.get(ANN + "last-drill-reason")
    if res != "pass" or age > max_age_days:
        return False, f"restore-canary: last drill {res}{f' ({reason})' if reason else ''} {age}d ago ({at})"
    return True, f"restore-canary: last drill pass {age}d ago ({at})"


def check(max_age_days):
    try:
        a = kjson("get", "namespace", NS)["metadata"].get("annotations") or {}
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as e:
        print(f"restore-canary: check failed: {e}")
        return 2
    ok, msg = drill_status(a, dt.datetime.now(dt.timezone.utc), max_age_days)
    if not ok:
        print(msg)
    return 0 if ok else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="only report a stale or failed drill")
    ap.add_argument("--max-age-days", type=int, default=35)
    a = ap.parse_args()
    if a.check:
        sys.exit(check(a.max_age_days))
    os.makedirs(os.path.dirname(LOCK), exist_ok=True)
    lock = open(LOCK, "w")
    try:  # cron and a manual run would delete each other's PVC and Restore
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print(f"restore-canary drill already running (lock {LOCK}); not starting another")
        sys.exit(1)
    try:
        drill()
    except BaseException as e:  # noqa: BLE001  record every failure so --check sees it
        if not RECORDED:
            try:
                record("fail", reason=type(e).__name__)
            except Exception as rec_err:
                print(f"could not record failure: {rec_err}")
        if isinstance(e, SystemExit):
            print(e.code if isinstance(e.code, str) else f"FAIL exit {e.code}")
            sys.exit(1)
        print(f"FAIL drill error: {e}")
        sys.exit(1)
