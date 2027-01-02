"""Prepare isolated Miroir restore candidates. Only read Kubernetes. Never switch a workload."""
import argparse
import os
import sys
from pathlib import Path

import yaml

from capacity import MATRIX, SLOTS, rows
from inventory import GIB, backup_bytes, items

GROUP = "kopiur.home-operations.com"
REPO = {"kind": "ClusterRepository", "name": "cluster-kopia"}
SELECTOR = {"node.vanillax.dev/miroir": "enabled"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def collect():
    def index(kind):
        return {(o["metadata"]["namespace"], o["metadata"]["name"]): o for o in items(kind)}

    return (index("pvc"), index("restores." + GROUP), index("snapshotpolicies." + GROUP),
            index("snapshots." + GROUP))


def candidate(row, policy_name, claims, restores, policies, snapshots):
    ns, name = row["namespace"], row["pvc"]
    require(row["destination"] == "miroir-standard" and row["migration"] == "quiesce + Kopiur restore",
            "separate recovery procedure")
    size = int(row["proposed_gib"])
    source = claims[ns, name]
    spec = source["spec"]
    require(source["status"]["phase"] == "Bound" and not source["metadata"].get("deletionTimestamp")
            and spec["storageClassName"] == row["storage_class"] and spec["storageClassName"].startswith("longhorn")
            and spec["accessModes"] == ["ReadWriteOnce"], "check original claim")
    ref = spec["dataSourceRef"]
    require(ref == dict(apiGroup=GROUP, kind="Restore", name=ref["name"]), "check original data source")
    restore = restores[ns, ref["name"]]["spec"]
    policy = policies[ns, policy_name]
    require(restore["repository"] == policy["spec"]["repository"] == REPO
            and restore["source"]["fromPolicy"]["name"] == policy_name, "check original policy")
    src, = policy["spec"]["sources"]
    require(src["pvc"]["name"] == name and src["readOnly"], "wrong source")
    identity = dict(policy["spec"]["identity"], sourcePath=row["kopia_path"])
    require(identity == policy["status"]["resolved"]["identity"], "changed Kopia identity")
    amount = backup_bytes(policy, snapshots)
    require(amount and 0 < amount < size * GIB, "missing, empty or oversized upload")
    snapshot = policy["status"]["runOutcome"]["cells"][0]["snapshot"]
    obj = snapshots[ns, snapshot]
    state = obj["status"]
    require(not obj["metadata"].get("deletionTimestamp") and state["snapshot"]["identity"] == identity
            and state["resolved"]["repository"] == REPO and state["resolved"]["sources"] == [
                {"pvc": f"{ns}/{name}", "sourcePath": row["kopia_path"]}], "check upload identity and source")
    mover = restore["mover"]
    allowed = {"securityContext", "podSecurityContext"}
    if (ns, name) == ("artex", "artex-data") and policy["spec"]["mover"].get("privilegedMode"):
        allowed.add("privilegedMode")
    require(set(mover) <= allowed and mover == policy["spec"]["mover"]
            and mover["securityContext"]["runAsUser"] == state["recorded"]["uid"], "review mover ownership")
    target = name + "-miroir-check"
    require((ns, target) not in claims and (ns, target) not in restores, "target already exists")
    restore_doc = {
        "apiVersion": GROUP + "/v1alpha1", "kind": "Restore",
        "metadata": {"name": target, "namespace": ns},
        "spec": {"repository": REPO, "source": {"snapshotRef": {"name": snapshot}},
                 "target": {"populator": {}}, "policy": {"onMissingSnapshot": "Fail"},
                 "mover": dict(mover, nodeSelector=SELECTOR)},
    }
    claim_doc = {
        "apiVersion": "v1", "kind": "PersistentVolumeClaim",
        "metadata": {"name": target, "namespace": ns, "labels": {"backup-exempt": "true"},
                     "annotations": {
                         "storage.vanillax.dev/backup-exempt-reason": "Isolated restore for read-only verification.",
                         "argocd.argoproj.io/compare-options": "ServerSideDiff=false",
                         "argocd.argoproj.io/sync-options": "ServerSideApply=false,Prune=confirm,Delete=confirm"}},
        "spec": {"storageClassName": "miroir-standard", "accessModes": ["ReadWriteOnce"],
                 "resources": {"requests": {"storage": f"{size}Gi"}},
                 "dataSourceRef": {"apiGroup": GROUP, "kind": "Restore", "name": target}},
    }
    return restore_doc, claim_doc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="New private directory outside the checkout")
    parser.add_argument("--namespace", help="Limit output to one namespace")
    args = parser.parse_args()
    if args.directory.resolve().is_relative_to(MATRIX.parents[3]):
        parser.error("Choose a directory outside the repository")
    os.umask(0o077)
    args.directory.mkdir()
    matrix = {(r["namespace"], r["pvc"]): r for r in rows(MATRIX)}
    slots = [s for s in rows(SLOTS) if not args.namespace or args.namespace == s["namespace"]]
    require(slots, "no matching policies")
    data = collect()
    held = 0
    for slot in slots:
        ns, pvc = slot["namespace"], slot["pvc"]
        try:
            docs = candidate(matrix[ns, pvc], slot["policy"], *data)
        except (KeyError, TypeError, ValueError) as exc:
            print(f"HOLD {ns}/{pvc}: {exc}", file=sys.stderr)
            held += 1
            continue
        path = args.directory / ns / pvc
        path.mkdir(parents=True)
        with (path / "restore.yaml").open("x") as stream:
            yaml.safe_dump_all(docs, stream, sort_keys=False)
        (path / "kustomization.yaml").write_text(
            "apiVersion: kustomize.config.k8s.io/v1alpha1\nkind: Component\nresources: [restore.yaml]\n")
    print(f"{len(slots) - held} candidates, {held} held. Check each final render before review.")
    return int(bool(held))


if __name__ == "__main__":
    sys.exit(main())
