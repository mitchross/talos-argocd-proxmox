"""Render GitOps handovers or collect the resulting Job identities. Never apply or delete."""
import argparse
import json
import runpy
import subprocess
from datetime import datetime
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
BENCH = runpy.run_path(str(HERE.parent / "miroir-bench.py"))
NS = "miroir-handover"
A, B, DELL = "hp-elite-gen12", "hp-elite-gen13", "mini-pc-dell-ultra-worker"
ROUTES = [("seed", A)] + [("same", A), ("cross", B), ("remote", DELL), ("return", A)] * 30
LABEL = "storage.vanillax.dev/disposable"


def meta(name, wave):
    return {"name": name, "annotations": {"argocd.argoproj.io/sync-wave": str(wave)}}


def job(name, node, index=None):
    spec = BENCH["pod"](node, "samples" if index is not None else None)
    spec["nodeSelector"]["node.vanillax.dev/miroir"] = "enabled"
    container = spec["containers"][0]
    container["command"] = ["true"]
    if index is not None:
        spec["volumes"].append({"name": "probe", "configMap": {"name": "physical-probe"}})
        container["volumeMounts"].append({"name": "probe", "mountPath": "/probe", "readOnly": True})
        container["command"] = ["/bin/sh", "/probe/record.sh", str(index)]
    return {"apiVersion": "batch/v1", "kind": "Job",
            "metadata": meta(name, 31 if index is None else 32 + index),
            "spec": {"backoffLimit": 0, "activeDeadlineSeconds": 180,
                     "template": {"spec": spec}}}


def render(directory):
    directory.mkdir()
    objects = [{"apiVersion": "v1", "kind": "Namespace", "metadata": {
        **meta(NS, -2), "labels": {LABEL: "true", "pod-security.kubernetes.io/enforce": "restricted"}}}]
    objects.extend(job("warm-" + node, node) for node in (A, B, DELL))
    claim = meta("samples", 32)
    claim["labels"] = {"backup-exempt": "true"}
    claim["annotations"]["storage.vanillax.dev/backup-exempt-reason"] = "Disposable hardware handovers."
    objects.append({"apiVersion": "v1", "kind": "PersistentVolumeClaim", "metadata": claim,
                    "spec": {"storageClassName": "miroir-standard", "accessModes": ["ReadWriteOnce"],
                             "resources": {"requests": {"storage": "1Gi"}}}})
    defaults = job("move-defaults", A, 0)
    defaults["metadata"] = {"name": "move-defaults"}
    spec = defaults["spec"]["template"]["spec"]
    del spec["nodeSelector"]["kubernetes.io/hostname"]
    spec["containers"][0]["command"].pop()
    (directory / "move-defaults.yaml").write_text(yaml.safe_dump(defaults, sort_keys=False))
    moves = []
    for idx, (_, node) in enumerate(ROUTES):
        pod = {"nodeSelector": {"kubernetes.io/hostname": node},
               "containers": [{"name": "probe", "args": [str(idx)]}]}
        moves.append({"apiVersion": "batch/v1", "kind": "Job", "metadata": meta(f"move-{idx:03}", 32 + idx),
                      "spec": {"template": {"spec": pod}}})
    (directory / "moves.yaml").write_text("---\n".join(
        yaml.safe_dump(move, default_flow_style=True, width=320, sort_keys=False) for move in moves))
    retry = job("retry-dell", DELL, len(ROUTES))
    retry["spec"]["template"]["spec"]["containers"][0]["command"][-1] = "retry"
    retry["spec"]["backoffLimit"] = 1
    objects.append(retry)
    (directory / "jobs.yaml").write_text(yaml.safe_dump_all(objects, sort_keys=False))
    (directory / "record.sh").write_bytes((HERE / "record.sh").read_bytes())
    (directory / "kustomization.yaml").write_text(yaml.safe_dump({
        "apiVersion": "kustomize.config.k8s.io/v1beta1", "kind": "Kustomization", "namespace": NS,
        "resources": ["jobs.yaml", "moves.yaml"],
        "patches": [{"path": "move-defaults.yaml", "target": {"kind": "Job", "name": "move-[0-9]+"}}],
        "configMapGenerator": [
            {"name": "physical-probe", "files": ["record.sh"]}]}))


def read(*args):
    return json.loads(subprocess.check_output(["kubectl", "-n", NS, "get", *args, "-o", "json"]))


def timestamp(value):
    return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp() * 1e9)


def collect():
    require = BENCH["require"]
    require(read("namespace", NS)["metadata"]["labels"].get(LABEL) == "true", "wrong namespace")
    claim = read("pvc", "samples")["spec"]
    csi = read("pv", claim["volumeName"])["spec"]["csi"]
    require(claim["storageClassName"] == "miroir-standard" and
            csi["driver"] == BENCH["DRIVERS"]["miroir-standard"], "wrong claim or driver")
    pods = read("pods")["items"]
    previous = None
    failed = False
    for index, (phase, node) in enumerate(ROUTES):
        name = f"move-{index:03}"
        matches = [p for p in pods if p["metadata"]["labels"].get("batch.kubernetes.io/job-name") == name]
        row = dict(driver="miroir-standard", phase=phase, node=node, handle=csi["volumeHandle"], job=name)
        if len(matches) != 1 or matches[0]["status"]["phase"] != "Succeeded":
            row["failure" if any(p["status"]["phase"] == "Failed" for p in matches)
                else "incomplete"] = "missing, incomplete, failed or duplicate probe"
            previous, failed = None, True
        else:
            p = matches[0]
            require(p["spec"]["nodeName"] == node and
                    any(v.get("persistentVolumeClaim", {}).get("claimName") == "samples"
                        for v in p["spec"]["volumes"]), "unexpected probe placement or volume")
            row.update(uid=p["metadata"]["uid"], created=timestamp(p["metadata"]["creationTimestamp"]))
            if previous:
                row.update(old=previous["uid"], origin=previous["node"], start=previous["created"],
                           end=timestamp(p["status"]["containerStatuses"][0]["state"]["terminated"]["finishedAt"]))
            elif index:
                row["incomplete"] = "missing predecessor"
            previous = row
        if index:
            print(json.dumps(row))
    retry = [pod for pod in pods if pod["metadata"]["labels"].get("batch.kubernetes.io/job-name") == "retry-dell"]
    codes = sorted(p["status"]["containerStatuses"][0]["state"]["terminated"]["exitCode"]
                   for p in retry if p["status"]["phase"] in ("Succeeded", "Failed"))
    require(len(retry) == 2 and codes == [0, 42] and all(p["spec"]["nodeName"] == DELL for p in retry),
            "Expected one deliberate failure and successful Dell remount")
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--render", type=Path)
    mode.add_argument("--collect", action="store_true")
    args = parser.parse_args()
    raise SystemExit(render(args.render) if args.render else collect())
