"""Release one disposable Pod scheduling gate after checking the actual DRBD peers."""
import argparse
import json
import subprocess

NS = "miroir-canary"
A, B, VOTE = "hp-elite-gen12", "hp-elite-gen13", "mini-pc-dell-ultra-worker"
GATE = [{"name": "storage.vanillax.dev/check-peers"}]


def read(*args):
    return json.loads(subprocess.check_output(["kubectl", *args], timeout=20))


def require(ok, why):
    if not ok:
        raise SystemExit(why)


def peers(resource, offline):
    agents = read("-n", "miroir", "get", "pod", "-l", "app.kubernetes.io/component=agent", "-o", "json")
    pods = {p["spec"]["nodeName"]: p["metadata"]["name"] for p in agents["items"]}
    expected = {B, VOTE} if offline else {A, B, VOTE}
    require(set(pods) == expected and len(agents["items"]) == len(expected), "unexpected active agents")
    for node, pod in pods.items():
        row, = read("-n", "miroir", "exec", pod, "-c", "agent", "--", "drbdsetup", "status",
                    resource, "--json", "--verbose", "--statistics")
        device, = row["devices"]
        require(row["name"] == resource and row["role"] == "Secondary" and not row["suspended"]
                and not device["open"] and device["quorum"], f"{node}: check writer and quorum")
        require(device["disk-state"] == ("Diskless" if node == VOTE else "UpToDate"), f"{node}: local disk")
        links = {c["name"]: c for c in row["connections"]}
        require(set(links) == {A, B, VOTE} - {node}, f"{node}: unexpected peers")
        for peer, link in links.items():
            if offline and peer == A:
                require(link["connection-state"] in ("Connecting", "StandAlone", "Unconnected"),
                        f"{node}: Gen12 still serving or in transition")
                continue
            leg, = link["peer_devices"]
            require(link["connection-state"] == "Connected" and leg["replication-state"] == "Established"
                    and leg["out-of-sync"] == 0 and leg["peer-disk-state"] == ("Diskless" if peer == VOTE else "UpToDate"),
                    f"{node}: check {peer} replication")
        print(node, device["disk-state"], "quorum", device["quorum"],
              {peer: link["connection-state"] for peer, link in links.items()}, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["preflight", "survivor", "rejoin"])
    parser.add_argument("--release", action="store_true")
    args = parser.parse_args()
    pvc = read("-n", NS, "get", "pvc", "replicated", "-o", "json")
    require(pvc["status"]["phase"] == "Bound" and pvc["spec"]["storageClassName"] == "miroir-standard"
            and pvc["spec"]["dataSourceRef"]["name"] == "from-rustfs-replicated"
            and pvc["metadata"]["labels"]["argocd.argoproj.io/instance"] == "infrastructure-miroir", "wrong claim")
    pv = read("get", "pv", pvc["spec"]["volumeName"], "-o", "json")["spec"]
    require(pv["claimRef"]["uid"] == pvc["metadata"]["uid"] and pv["csi"]["driver"] == "miroir.home-operations.com",
            "check CSI binding")
    offline = args.operation == "survivor"
    peers(pv["csi"]["volumeHandle"], offline)
    if args.operation == "preflight":
        require(not args.release, "preflight is read-only")
        return
    job = "failover-" + args.operation
    pod, = read("-n", NS, "get", "pods", "-l", "batch.kubernetes.io/job-name=" + job, "-o", "json")["items"]
    spec = pod["spec"]
    require(spec.get("schedulingGates") == GATE and not spec.get("nodeName") and
            spec["nodeSelector"]["kubernetes.io/hostname"] == (B if offline else A) and
            [v["persistentVolumeClaim"]["claimName"] for v in spec["volumes"] if "persistentVolumeClaim" in v]
            == ["replicated"], "unexpected gate, volume or worker")
    if args.release:
        patch = [{"op": "test", "path": "/metadata/uid", "value": pod["metadata"]["uid"]},
                 {"op": "test", "path": "/spec/schedulingGates", "value": GATE},
                 {"op": "remove", "path": "/spec/schedulingGates"}]
        subprocess.run(["kubectl", "-n", NS, "patch", "pod", pod["metadata"]["name"], "--type=json",
                        "-p", json.dumps(patch)], timeout=20, check=True)


if __name__ == "__main__":
    main()
