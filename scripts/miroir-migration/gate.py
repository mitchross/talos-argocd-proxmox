"""Read Deal Scout rehearsal or frozen comparison evidence. Never write cluster state."""
import argparse
from datetime import datetime, timezone

from inventory import get

NS = "deal-scout"
TARGET = "deal-scout-miroir"
SOURCE = "deal-scout-data"
REHEARSAL = "deal-scout-rehearsal"
SCHEDULED = "deal-scout-data-daily-20270102035500"


def read(kind, name):
    return get(kind, name, "-n", NS, "-o", "json")


def require(ok, reason):
    if not ok:
        raise SystemExit(reason)


def instant(value):
    stamp = datetime.fromisoformat(value)
    require(stamp.tzinfo is not None, "Include the time zone")
    return stamp


def check(source_uid, frozen_at=None):
    rehearsal = frozen_at is None
    target = REHEARSAL if rehearsal else TARGET
    checkpoint = SCHEDULED if rehearsal else NS + "-before-miroir"
    app = read("deployment", NS)
    schedule = read("snapshotschedule", SOURCE + "-daily")["spec"]["schedule"]
    if rehearsal:
        require(app["status"].get("readyReplicas") == 1 and not schedule.get("suspend"),
                "Dashboard or backup schedule changed")
    else:
        require(app["spec"]["replicas"] == 0 and not app["status"].get("replicas"), "Dashboard not stopped")
        require(schedule.get("suspend"), "Schedule not suspended")
        require(read("restore", SOURCE + "-restore")["spec"]["policy"]["onMissingSnapshot"] == "Fail",
                "Unsafe rollback restore")
        for pod in get("pods", "-n", NS, "-o", "json")["items"]:
            if pod["status"].get("phase") in {"Succeeded", "Failed"}:
                continue
            for vol in pod["spec"].get("volumes", []):
                require(vol.get("persistentVolumeClaim", {}).get("claimName") not in {SOURCE, TARGET},
                        "A pod still uses a migration claim")
    old, new = read("pvc", SOURCE), read("pvc", target)
    require(source_uid and old["metadata"]["uid"] == source_uid, "Longhorn claim changed")
    require(source_uid != new["metadata"]["uid"], "Same claim UID")
    for pvc, storage in ((old, "longhorn"), (new, "miroir-standard")):
        require(pvc["status"]["phase"] == "Bound" and pvc["spec"]["storageClassName"] == storage,
                "Check claim binding and class")
    require(old["spec"]["volumeName"] != new["spec"]["volumeName"], "Same PV")
    backup = read("snapshots.kopiur.home-operations.com", checkpoint)
    captured = instant(backup["metadata"]["creationTimestamp"])
    created = instant(new["metadata"]["creationTimestamp"])
    state = backup["status"]
    if not rehearsal:
        frozen = instant(frozen_at)
        require(frozen <= datetime.now(timezone.utc), "Future freeze time")
        require(frozen <= captured and state.get("pinned"), "Stale or unpinned checkpoint")
    require(state["phase"] == "Succeeded" and captured <= created, "Unsuccessful backup or reused target")
    require(((state.get("stats") or {}).get("sizeBytes") or 0) > 0, "Missing or empty upload")
    snapshot = state["snapshot"]
    require(snapshot["identity"] == {"hostname": NS, "username": SOURCE, "sourcePath": "/pvc/" + SOURCE},
            "Unexpected Kopia identity")
    restore = read("restore", REHEARSAL if rehearsal else TARGET + "-restore")
    require(restore["spec"]["policy"]["onMissingSnapshot"] == "Fail", "Unsafe restore policy")
    require(restore["spec"]["source"] == {"snapshotRef": {"name": checkpoint}}, "Unexpected Restore source")
    claim = restore["status"]["claims"][target]
    require(claim["uid"] == new["metadata"]["uid"] and claim["phase"] == "Populated", "Stale or empty restore")
    sid = snapshot.get("kopiaSnapshotID")
    require(sid and sid == claim["resolved"]["kopiaSnapshotID"], "Wrong Kopia snapshot")
    job = read("job", "verify-deal-scout-backup" if rehearsal else "compare-deal-scout")
    require(job["status"].get("succeeded") == 1 and
            created <= instant(job["metadata"]["creationTimestamp"]) <= instant(job["status"]["completionTime"]),
            "Missing, failed or stale comparison")
    volume = get("miroirvolume", new["spec"]["volumeName"], "-o", "json")["status"]
    require(volume["phase"] == "Ready" and volume["readyReplicas"] == "2/2", "Replica count or phase")
    for node in ("hp-elite-gen12", "hp-elite-gen13"):
        replica = volume["perNode"][node]
        require(replica["diskState"] == "UpToDate" and replica["connected"] and not replica["splitBrain"],
                f"Unhealthy replica on {node}")
    print("Rehearsal passed. Source was not compared." if rehearsal else
          "Frozen comparison passed. Review quorum and application data before switching.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-uid", required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--frozen-at")
    mode.add_argument("--rehearsal", action="store_true")
    args = parser.parse_args()
    check(args.source_uid, args.frozen_at)
