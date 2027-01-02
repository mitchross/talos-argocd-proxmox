"""Report remaining Longhorn dependencies before removing any CSI or storage component."""
import json
import sys

from inventory import items

DRIVER = "driver.longhorn.io"
DEPENDENTS = (
    "pvc", "pv", "volumeattachments.storage.k8s.io", "volumesnapshots.snapshot.storage.k8s.io",
    "volumesnapshotcontents.snapshot.storage.k8s.io", "deployments", "statefulsets", "daemonsets",
    "jobs", "cronjobs", "pods", "snapshotpolicies.kopiur.home-operations.com",
    "clusterrepositories.kopiur.home-operations.com", "restores.kopiur.home-operations.com",
)
BACKEND = ("volumes", "replicas", "engines", "backingimages", "snapshots", "volumeattachments",
           "backupvolumes", "backups", "recurringjobs")


def refers(value, classes):
    if isinstance(value, list):
        return any(refers(entry, classes) for entry in value)
    if isinstance(value, dict):
        for key, entry in value.items():
            if key in {"storageClassName", "volumeSnapshotClassName", "storageClass"} and isinstance(entry, str):
                if entry in classes or entry.startswith("longhorn"):
                    return True
            if key in {"driver", "attacher", "provisioner"} and entry == DRIVER:
                return True
            if refers(entry, classes):
                return True
    return False


def scan():
    classes = set()
    for kind in ("storageclasses", "volumesnapshotclasses.snapshot.storage.k8s.io"):
        for obj in items(kind):
            if not refers(obj, set()):
                continue
            meta = obj["metadata"]
            classes.add(meta["name"])
            default = any(k.endswith("/is-default-class") and v == "true"
                          for k, v in meta.get("annotations", {}).items())
            yield ("default" if default else "class", kind, "", meta["name"])
    for kind in DEPENDENTS:
        for obj in items(kind):
            if refers(obj.get("spec", {}), classes):
                meta = obj["metadata"]
                yield ("reference", kind, meta.get("namespace", ""), meta["name"])
    for entry in BACKEND:
        kind = entry + ".longhorn.io"
        for obj in items(kind):
            meta = obj["metadata"]
            yield ("review", kind, meta.get("namespace", ""), meta["name"])


if __name__ == "__main__":
    found = list(scan())
    for reason, kind, ns, name in found:
        print(json.dumps(dict(reason=reason, kind=kind, namespace=ns, name=name)))
    sys.exit(int(bool(found)))
