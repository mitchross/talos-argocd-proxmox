"""Read the Deal Scout comparison evidence before proposing the separate switch PR."""
import argparse
from datetime import datetime, timezone

from inventory import get

NS = "deal-scout"
TARGET = "deal-scout-miroir"
SOURCE = "deal-scout-data"


def read(kind, name):
    return get(kind, name, "-n", NS, "-o", "json")


def require(ok, reason):
    if not ok:
        raise SystemExit(reason)


def instant(value):
    stamp = datetime.fromisoformat(value)
    require(stamp.tzinfo is not None, "Include the time zone")
    return stamp


def check(source_uid, frozen_at):
    frozen = instant(frozen_at)
    require(frozen <= datetime.now(timezone.utc), "Future freeze time")
    app = read("deployment", NS)
    require(app["spec"]["replicas"] == 0 and not app["status"].get("replicas"), "Dashboard not stopped")
    require(read("snapshotschedule", SOURCE + "-daily")["spec"]["schedule"].get("suspend"),
            "Schedule not suspended")
    old, new = read("pvc", SOURCE), read("pvc", TARGET)
    require(source_uid and old["metadata"]["uid"] == source_uid, "Longhorn claim changed")
    require(source_uid != new["metadata"]["uid"], "Same claim UID")
    for pvc, storage in ((old, "longhorn"), (new, "miroir-standard")):
        require(pvc["status"]["phase"] == "Bound" and pvc["spec"]["storageClassName"] == storage,
                "Check claim binding and class")
    require(old["spec"]["volumeName"] != new["spec"]["volumeName"], "Same PV")
    backup = read("snapshots.kopiur.home-operations.com", NS + "-before-miroir")
    captured = instant(backup["metadata"]["creationTimestamp"])
    created = instant(new["metadata"]["creationTimestamp"])
    require(frozen <= captured <= created, "Stale capture or reused target")
    state = backup["status"]
    require(state["phase"] == "Succeeded" and state.get("pinned"), "Confirm pinned upload")
    require(((state.get("stats") or {}).get("sizeBytes") or 0) > 0, "Missing or empty upload")
    snapshot = state["snapshot"]
    require(snapshot["identity"] == {"hostname": NS, "username": SOURCE, "sourcePath": "/pvc/" + SOURCE},
            "Unexpected Kopia identity")
    restore = read("restore", TARGET + "-restore")
    require(restore["spec"]["policy"]["onMissingSnapshot"] == "Fail", "Unsafe restore policy")
    require(restore["spec"]["source"] == {"snapshotRef": {"name": NS + "-before-miroir"}},
            "Comparison must use the pinned checkpoint")
    require(read("restore", SOURCE + "-restore")["spec"]["policy"]["onMissingSnapshot"] == "Fail",
            "Unsafe rollback restore")
    claim = restore["status"]["claims"][TARGET]
    require(claim["uid"] == new["metadata"]["uid"] and claim["phase"] == "Populated", "Stale or empty restore")
    sid = snapshot.get("kopiaSnapshotID")
    require(sid and sid == claim["resolved"]["kopiaSnapshotID"], "Wrong Kopia snapshot")
    job = read("job", "compare-deal-scout")
    require(job["status"].get("succeeded") == 1 and
            created <= instant(job["metadata"]["creationTimestamp"]) <= instant(job["status"]["completionTime"]),
            "Missing, failed or stale comparison")
    print("Backup, restored claim and comparison match. Review replica health and application data.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-uid", required=True)
    parser.add_argument("--frozen-at", required=True)
    args = parser.parse_args()
    check(args.source_uid, args.frozen_at)
