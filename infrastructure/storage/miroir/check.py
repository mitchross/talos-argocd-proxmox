"""Read-only checks after the Miroir canary or its separate RustFS restore."""
import argparse
import json
import re
import subprocess

NAMESPACE = "miroir-canary"
MINIS = {"hp-elite-gen12", "hp-elite-gen13"}
WITNESS = "mini-pc-dell-ultra-worker"


def clients():
    nodes = json.loads(kubectl("get", "nodes", "-l",
                    "node.vanillax.dev/miroir=enabled,node.vanillax.dev/miroir-pool=clients", "-o", "json"))
    return {node["metadata"]["name"] for node in nodes["items"]
            if node["metadata"]["labels"].get("topology.kubernetes.io/zone") not in {"shed", "house", "hp-sff"}}


def kubectl(*args):
    return subprocess.check_output(["kubectl", "-n", NAMESPACE, *args], text=True)


def get(kind, name):
    return json.loads(kubectl("get", kind, name, "-o", "json"))


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def check_volume(claim):
    pvc = get("pvc", claim)
    spec = pvc["spec"]
    require(spec["storageClassName"] == "miroir-standard", f"{claim}: unexpected class")
    csi = get("pv", spec["volumeName"])["spec"]["csi"]
    require(csi["driver"] == "miroir.home-operations.com", f"{claim}: wrong driver")
    volume = get("miroirvolumes.miroir.home-operations.com", csi["volumeHandle"])
    plan, state = volume["spec"], volume["status"]
    copies = {r["node"] for r in plan["replicas"] if not r.get("diskless") and r.get("pool") == "s3700"}
    voters = [r["node"] for r in plan["replicas"] if r.get("diskless")]
    require(plan["quorumPolicy"] == "freeze" and copies == MINIS, f"{claim}: unsafe placement")
    require(len(plan["replicas"]) == 3 and voters == [WITNESS] and WITNESS in clients(),
            f"{claim}: expected the HP pair and Dell vote")
    require(state["phase"] == "Ready" and state["readyReplicas"] == "2/2", f"{claim}: replicas not ready")
    for node in [*sorted(MINIS), *voters]:
        leg = state["perNode"][node]
        healthy = leg.get("diskState") == "UpToDate" if node in MINIS else leg.get("diskless")
        require(healthy and leg.get("connected"), f"{claim}: check {node}")
        require(not any(leg.get(k) for k in ("splitBrain", "diskFailed", "writebackError")), f"{claim}: fault on {node}")
    print(claim, csi["volumeHandle"], "two HP copies, diskless vote on", voters[0])
    return csi["volumeHandle"]


def hashes(job):
    name = "probe-" + job
    require(get("job", name)["status"].get("succeeded") == 1, f"{name}: job incomplete")
    logs = kubectl("logs", "job/" + name)
    return {file: digest for digest, file in re.findall(r"^([0-9a-f]{64})  (gen13|dell)\.bin$", logs, re.MULTILINE)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rustfs", action="store_true")
    args = parser.parse_args()
    expected = {node: hashes(node).get(node) for node in ("gen13", "dell")}
    require(all(expected.values()), "missing original checksum")
    require(hashes("gen12") == expected, "remount checksum mismatch")
    if args.rustfs:
        upload = get("snapshots.kopiur.home-operations.com", "miroir-upload")
        restore = get("restores.kopiur.home-operations.com", "from-rustfs")
        require(upload["status"]["phase"] == "Succeeded", "upload failed")
        require(restore["spec"]["source"]["snapshotRef"]["name"] == "miroir-upload", "wrong backup")
        backup = upload["status"]["snapshot"]["kopiaSnapshotID"]
        require(backup and upload["status"]["stats"]["sizeBytes"] > 0, "empty backup")
        claim = restore["status"]["claims"]["recovered"]
        require(claim["phase"] == "Populated", "restore did not populate the PVC")
        require(claim["resolved"]["kopiaSnapshotID"] == backup, "restored a different Kopia snapshot")
        pvc = get("pvc", "recovered")
        require(pvc["metadata"]["uid"] == claim["uid"], "restore belongs to a different PVC")
        require(pvc["spec"]["storageClassName"] == "longhorn", "wrong restore class")
        require(restore["spec"]["policy"]["onMissingSnapshot"] == "Fail", "unsafe missing-backup policy")
        require(hashes("rustfs") == expected, "RustFS recovery checksum mismatch")
    else:
        require(check_volume("source") != check_volume("restored"), "restore reused source")
        snap = get("volumesnapshot", "after-remount")
        require(snap["status"].get("readyToUse"), "CSI snapshot is not ready")
        require(hashes("restore") == expected, "CSI restore checksum mismatch")
    print("Both files match the original writes", expected)


if __name__ == "__main__":
    main()
