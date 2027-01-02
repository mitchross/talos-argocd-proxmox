"""Read the Deal Scout comparison evidence before proposing the separate switch PR."""
from inventory import get

NS = "deal-scout"
TARGET = "deal-scout-miroir"
SOURCE = "deal-scout-data"


def read(kind, name):
    return get(kind, name, "-n", NS, "-o", "json")


def require(ok, reason):
    if not ok:
        raise SystemExit(reason)


def check():
    app = read("deployment", NS)
    require(app["spec"]["replicas"] == 0 and not app["status"].get("replicas"), "Dashboard not stopped")
    require(read("snapshotschedule", SOURCE + "-daily")["spec"]["schedule"].get("suspend"),
            "Schedule not suspended")
    old, new = read("pvc", SOURCE), read("pvc", TARGET)
    for pvc, storage in ((old, "longhorn"), (new, "miroir-standard")):
        require(pvc["status"]["phase"] == "Bound" and pvc["spec"]["storageClassName"] == storage,
                "Check claim binding and class")
    require(old["spec"]["volumeName"] != new["spec"]["volumeName"], "Same PV")
    backup = read("snapshots.kopiur.home-operations.com", NS + "-before-miroir")
    state = backup["status"]
    require(state["phase"] == "Succeeded" and state.get("pinned"), "Confirm pinned upload")
    snapshot = state["snapshot"]
    require(snapshot["identity"] == {"hostname": NS, "username": SOURCE, "sourcePath": "/pvc/" + SOURCE},
            "Unexpected Kopia identity")
    restore = read("restore", TARGET + "-restore")
    require(restore["spec"]["policy"]["onMissingSnapshot"] == "Fail", "Unsafe restore policy")
    claim = restore["status"]["claims"][TARGET]
    require(claim["uid"] == new["metadata"]["uid"] and claim["phase"] == "Populated", "Stale or empty restore")
    sid = snapshot.get("kopiaSnapshotID")
    require(sid and sid == claim["resolved"]["kopiaSnapshotID"], "Wrong Kopia snapshot")
    job = read("job", "compare-deal-scout")
    require(job["status"].get("succeeded") == 1 and
            job["status"]["completionTime"] >= new["metadata"]["creationTimestamp"],
            "Missing, failed or stale comparison")
    print("Backup, restored claim and comparison match. Review replica health and application data.")


if __name__ == "__main__":
    check()
