"""Read evidence after a native Omni restore in an isolated network. Never bootstrap a cluster."""
import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path
from uuid import UUID

from verify import CLUSTER, decode


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def validate(args, omni, kube):
    require(args.target != CLUSTER and re.fullmatch("[a-z0-9][a-z0-9-]*", args.target), "Use a new cluster")
    source = str(UUID(args.snapshot.parent.name))
    name = args.snapshot.name
    require(re.fullmatch(r"[0-9A-F]{16}\.snapshot", name), "Check snapshot key")
    with args.snapshot.open("rb") as stream:
        require(hashlib.file_digest(stream, "sha256").hexdigest() == args.sha256, "Snapshot digest mismatch")
    store, = omni("etcdbackupoverallstatuses", "etcdbackup-overall-status")
    require(store["spec"]["configurationname"] and not store["spec"]["configurationerror"], "Backup store error")
    original, = omni("clusteruuids", CLUSTER)
    target, = omni("clusteruuids", args.target)
    require(original["spec"]["uuid"] == source and str(UUID(target["spec"]["uuid"])) != source,
            "Unexpected cluster identity")
    backups = omni("etcdbackups", "-l", "omni.sidero.dev/cluster=" + CLUSTER)
    match, = [b["spec"] for b in backups if b["spec"]["snapshot"] == name]
    require(match["size"] == args.snapshot.stat().st_size > 0, "Backup size mismatch")
    sets = omni("machinesets", "-l", "omni.sidero.dev/cluster=" + args.target)
    bootstrap, = [s["spec"]["bootstrapspec"] for s in sets if s["spec"].get("bootstrapspec")]
    require(bootstrap["clusteruuid"] == source and bootstrap["snapshot"] == name, "Wrong bootstrap source")
    boot, = omni("clusterbootstrapstatuses", args.target)
    status, = omni("clusterstatuses", args.target)
    require(boot["spec"]["bootstrapped"] and status["spec"]["kubernetesapiready"]
            and status["spec"]["controlplaneready"], "Bootstrap or control plane incomplete")
    kube("--raw", "/readyz")
    kube("--raw", "/readyz/etcd")
    node = json.loads(kube("node", args.isolated_node, "-o", "json"))
    require(any(c["type"] == "Ready" and c["status"] == "True" for c in node["status"]["conditions"]),
            "Isolated control plane node unavailable")
    for resource, uid in ((["namespace", args.namespace], args.namespace_uid),
                          (["pvc", args.pvc, "-n", args.namespace], args.pvc_uid)):
        obj = json.loads(kube(*resource, "-o", "json"))
        require(obj["metadata"]["uid"] == str(UUID(uid)), "Restored UID mismatch")
    return {"bootstrap": True, "api_and_etcd": True, "matching_uids": 2, "encrypted_object_sha256": args.sha256}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("omniconfig", "kubeconfig", "snapshot"):
        parser.add_argument("--" + key, type=Path, required=True)
    for key in ("omni-context", "kube-context", "target", "isolated-node", "sha256",
                "namespace", "namespace-uid", "pvc", "pvc-uid"):
        parser.add_argument("--" + key, required=True)
    args = parser.parse_args()
    for config in (args.omniconfig, args.kubeconfig):
        require(config.is_file(), "Missing isolated client configuration")
    require(args.omni_context and args.kube_context, "Explicit recovery contexts required")

    def omni(*query):
        command = ["omnictl", "--omniconfig", str(args.omniconfig), "--context", args.omni_context]
        return decode(subprocess.check_output([*command, "get", *query, "-o", "json"], text=True, timeout=90))

    def kube(*query):
        command = ["kubectl", "--kubeconfig", str(args.kubeconfig), "--context", args.kube_context]
        return subprocess.check_output([*command, "get", *query], text=True, timeout=90)

    print(json.dumps(validate(args, omni, kube)))


if __name__ == "__main__":
    main()
