"""Read-only checks after the Miroir canary or its separate RustFS restore."""
import argparse
import json
import re
import subprocess
from datetime import datetime
from urllib.parse import urlencode
from urllib.request import Request, urlopen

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


def check_volume(claim, local=None):
    pvc = get("pvc", claim)
    spec = pvc["spec"]
    storage = "miroir-staging-" + local.split("-")[-1] if local else "miroir-standard"
    require(pvc["status"]["phase"] == "Bound" and spec["storageClassName"] == storage, f"{claim}: unexpected class")
    csi = get("pv", spec["volumeName"])["spec"]["csi"]
    require(csi["driver"] == "miroir.home-operations.com", f"{claim}: wrong driver")
    volume = get("miroirvolumes.miroir.home-operations.com", csi["volumeHandle"])
    plan, state = volume["spec"], volume["status"]
    copies = {r["node"] for r in plan["replicas"] if not r.get("diskless") and r.get("pool") == "s3700"}
    voters = [r["node"] for r in plan["replicas"] if r.get("diskless")]
    if local:
        require(spec["dataSource"]["name"] == "after-remount", f"{claim}: wrong snapshot")
        require(len(plan["replicas"]) == 1 and copies == {local}, f"{claim}: wrong local copy")
        require(state["phase"] == "Ready" and state["readyReplicas"] == "1/1", f"{claim}: stage not ready")
        return csi["volumeHandle"]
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


def hashes(job, loki):
    name = "probe-" + job
    state = get("job", name)["status"]
    require(state.get("succeeded") == 1 and not state.get("failed"), f"{name}: job incomplete")
    if loki:
        # Completed pods can expire before the final recovery Job starts.
        query = f'{{k8s_namespace_name="{NAMESPACE}",k8s_pod_name=~"{name}-[a-z0-9]+"}}'
        times = [int(datetime.fromisoformat(state[k].replace("Z", "+00:00")).timestamp())
                 for k in ("startTime", "completionTime")]
        params = urlencode(dict(query=query, start=(times[0]-2)*10**9, end=(times[1]+2)*10**9, limit=100))
        req = Request(loki.rstrip("/") + "/loki/api/v1/query_range?" + params, headers={"X-Scope-OrgID": "1"})
        with urlopen(req, timeout=30) as response:
            streams = json.load(response)["data"]["result"]
        require(len({s["stream"]["k8s_pod_name"] for s in streams}) == 1, f"{name}: missing or ambiguous logs")
        logs = "\n".join(line for stream in streams for _, line, *_ in stream["values"])
    else:
        logs = kubectl("logs", "job/" + name)
    pairs = re.findall(r"^([0-9a-f]{64})  (gen13|dell)\.bin$", logs, re.MULTILINE)
    require(len(pairs) == len(set(file for _, file in pairs)), f"{name}: ambiguous checksums")
    return {file: digest for digest, file in pairs}


def check_recovery(target, replicated):
    name = "from-rustfs-replicated" if replicated else "from-rustfs"
    upload = get("snapshots.kopiur.home-operations.com", "miroir-upload")
    restore = get("restores.kopiur.home-operations.com", name)
    require(upload["status"]["phase"] == "Succeeded", "upload failed")
    require(restore["spec"]["source"]["snapshotRef"]["name"] == "miroir-upload", "wrong backup")
    backup = upload["status"]["snapshot"]["kopiaSnapshotID"]
    require(backup and upload["status"]["stats"]["sizeBytes"] > 0, "empty backup")
    claim = restore["status"]["claims"][target]
    require(claim["phase"] == "Populated", "restore did not populate the PVC")
    require(claim["resolved"]["kopiaSnapshotID"] == backup, "restored a different Kopia snapshot")
    pvc = get("pvc", target)
    require(pvc["metadata"]["uid"] == claim["uid"] and pvc["status"]["phase"] == "Bound", "wrong target UID or phase")
    require(pvc["spec"]["dataSourceRef"]["name"] == name, "wrong restore reference")
    storage = "miroir-standard" if replicated else "longhorn"
    require(pvc["spec"]["storageClassName"] == storage, "wrong restore class")
    require(restore["spec"]["policy"]["onMissingSnapshot"] == "Fail", "unsafe missing-backup policy")


def check_stages(expected, loki):
    volumes = {check_volume(claim) for claim in ("source", "restored", "replicated")}
    for host in sorted(MINIS):
        stage = "stage-" + host.split("-")[-1]
        volumes.add(check_volume(stage, host))
        require(hashes(stage, loki) == expected, f"{stage}: checksum mismatch")
    require(len(volumes) == 5, "storage reused a volume")
    run = get("snapshots.kopiur.home-operations.com", "miroir-gen12")
    state = run["status"]
    require(state.get("phase") == "Succeeded", "Gen12 upload incomplete")
    require(state["snapshot"]["kopiaSnapshotID"] and state["stats"]["sizeBytes"] > 0, "empty Gen12 backup")
    job = get("job", "miroir-gen12")
    require(any(ref["uid"] == run["metadata"]["uid"] for ref in job["metadata"]["ownerReferences"]),
            "unexpected mover owner")
    require(job["status"].get("succeeded") == 1 and
            job["spec"]["template"]["spec"]["nodeSelector"].get("miroir.home-operations.com/node") == "hp-elite-gen12",
            "check Gen12 mover placement")
    attached = [v["persistentVolumeClaim"]["claimName"] for v in job["spec"]["template"]["spec"]["volumes"]
                if "persistentVolumeClaim" in v]
    require(state["staged"]["pvcName"] in attached, "mover used a different stage")
    claims = json.loads(kubectl("get", "pvc", "-o", "json"))["items"]
    require(state["staged"]["pvcName"] not in {p["metadata"]["name"] for p in claims}, "stage cleanup pending")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--rustfs", action="store_true")
    mode.add_argument("--replicated", action="store_true")
    parser.add_argument("--loki", help="Read completed probe logs from Loki within each Job's execution window")
    args = parser.parse_args()
    expected = {node: hashes(node, args.loki).get(node) for node in ("gen13", "dell")}
    require(all(expected.values()), "missing original checksum")
    require(hashes("gen12", args.loki) == expected, "remount checksum mismatch")
    if args.rustfs or args.replicated:
        check_recovery("replicated" if args.replicated else "recovered", args.replicated)
        reader = "replicated" if args.replicated else "rustfs"
        require(hashes(reader, args.loki) == expected, "RustFS recovery checksum mismatch")
        if args.replicated:
            check_stages(expected, args.loki)
    else:
        require(check_volume("source") != check_volume("restored"), "restore reused source")
        snap = get("volumesnapshot", "after-remount")
        require(snap["status"].get("readyToUse"), "CSI snapshot is not ready")
        require(hashes("restore", args.loki) == expected, "CSI restore checksum mismatch")
    print("Both files match the original writes", expected)


if __name__ == "__main__":
    main()
