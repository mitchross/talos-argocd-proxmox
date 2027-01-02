"""Check the reviewed proposal and render one offline Kopiur component per namespace."""
import argparse
import csv
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from inventory import items, observed_runs, peak_overlap

HERE = Path(__file__).resolve().parent
MATRIX = HERE.parents[1] / "docs/domains/storage/miroir-migration.csv"
SLOTS = HERE / "slots.csv"
STAGE = "miroir-staging"
HOSTS = ("hp-elite-gen12", "hp-elite-gen13")
TOPOLOGY = "miroir.home-operations.com/node"


def placement(ns, size):
    if size <= 4:
        return None
    return HOSTS[0] if ns == "hermes" else HOSTS[1]


def stage_name(host):
    return STAGE + "-" + host.split("-")[-1] if host else STAGE


def limits(quotas, split):
    return {host: sum(size for ns, size in quotas.items()
                      if not split or placement(ns, size) in (None, host)) for host in HOSTS}


def classes(directory):
    import yaml

    path = HERE.parents[1] / "infrastructure/storage/miroir/pilot/classes.yaml"
    stage, = (doc for doc in yaml.safe_load_all(path.read_text()) if doc["metadata"]["name"] == STAGE)
    if (stage["volumeBindingMode"] != "WaitForFirstConsumer"
            or stage["parameters"]["miroir.home-operations.com/replicas"] != "1"
            or stage["parameters"].get("miroir.home-operations.com/allowRemoteVolumeAccess", "false") != "false"):
        raise ValueError("Need a one-copy local staging class")
    results = []
    for host in HOSTS:
        term = {"matchLabelExpressions": [{"key": TOPOLOGY, "values": [host]}]}
        results.append(dict(stage, metadata=dict(stage["metadata"], name=stage_name(host)), allowedTopologies=[term]))
    (directory / "staging-classes.yaml").write_text(yaml.safe_dump_all(results, sort_keys=False))


def rows(path):
    with path.open() as stream:
        return list(csv.DictReader(stream))


def budget(matrix, slots, pool, other, split=False):
    if pool <= 0 or other < 0:
        raise ValueError("Invalid pool or existing reservations")
    sizes = {}
    total = 0
    for row in matrix:
        if row["destination"] == "HOLD" or row["migration"].startswith("HOLD"):
            raise ValueError("Resolve held claims before allocation")
        if row["destination"] != "miroir-standard":
            continue
        size = int(row["proposed_gib"])
        if size <= 0:
            raise ValueError("Invalid request")
        total += size
        if row["kopia_path"]:
            sizes[row["namespace"], row["pvc"]] = size
    quotas = defaultdict(int)
    starts = []
    for slot in slots:
        ns, name = slot["namespace"], slot["pvc"]
        if (ns, name) not in sizes:
            raise ValueError(f"Missing or duplicate scheduled source {ns}/{name}")
        quotas[ns] = max(quotas[ns], sizes.pop((ns, name)))
        minute, hours, *calendar = slot["cron"].split()
        times = [int(h) * 60 + int(minute) for h in hours.split(",")]
        if calendar != ["*"] * 3 or not 0 <= int(minute) < 60 or any(t < 0 or t >= 1440 for t in times):
            raise ValueError("Invalid daily schedule")
        if len(times) != 1 and times != [times[0] + i * 360 for i in range(4)]:
            raise ValueError("Expected daily or six-hour schedule")
        starts.extend(times)
    if sizes or not starts:
        raise ValueError(f"Unscheduled claims {list(sizes)}")
    starts.sort()
    if min(b - a for a, b in zip(starts, starts[1:] + [starts[0] + 1440])) < 20:
        raise ValueError("Allow at least 20 minutes between scheduled Miroir starts")
    if total + max(limits(quotas, split).values()) + other > pool:
        raise ValueError("Staging and current reservations exceed one pool")
    return total, quotas


def replay(snapshots, matrix, slots, since):
    """Replay each claim's longest observed run twice to capture midnight overlap."""
    sizes = {r["namespace"] + "/" + r["pvc"]: int(r["proposed_gib"]) for r in matrix}
    longest = {}
    for key, start, end in observed_runs(snapshots, since):
        if key in sizes:
            longest[key] = max(longest.get(key, 0), (end - start).total_seconds())
    events = []
    for slot in slots:
        key = slot["namespace"] + "/" + slot["pvc"]
        if not longest.get(key) or longest[key] >= 86400:
            raise ValueError(f"Missing or excessive run duration for {key}")
        minute, hours, *_ = slot["cron"].split()
        for day in (0, 1):
            for hour in hours.split(","):
                start = day * 86400 + (int(minute) + 60 * int(hour)) * 60
                events.append((start, 1, sizes[key]))
                events.append((start + longest[key], -1, sizes[key]))
    return peak_overlap(events)


def render(directory, ns, size, slots, split=False):
    import yaml

    host = placement(ns, size) if split else None
    storage = stage_name(host)
    hard = {}
    for candidate in ([None, *HOSTS] if split else [None]):
        prefix = stage_name(candidate) + ".storageclass.storage.k8s.io/"
        hard[prefix + "persistentvolumeclaims"] = "1" if candidate == host else "0"
        hard[prefix + "requests.storage"] = f"{size}Gi" if candidate == host else "0"
    selector = {"node.vanillax.dev/miroir-pool": "s3700"}
    if host:
        selector[TOPOLOGY] = host
    quota = {
        "apiVersion": "v1", "kind": "ResourceQuota",
        "metadata": {"name": "miroir-staging", "namespace": ns,
                     "annotations": {"argocd.argoproj.io/sync-wave": "-1"}},
        "spec": {"hard": hard},
    }
    patches = []
    for slot in slots:
        if slot["namespace"] != ns:
            continue
        for kind, name, spec in (
            ("SnapshotSchedule", slot["schedule"], {"schedule": {
                "cron": slot["cron"], "timezone": "UTC", "concurrencyPolicy": "Forbid", "runOnCreate": False,
            }}),
            ("SnapshotPolicy", slot["policy"], {
                "copyMethod": "Snapshot", "volumeSnapshotClassName": "miroir-standard",
                "staging": {"storageClassName": storage},
                "mover": {"nodeSelector": selector},
            }),
        ):
            patch = {"apiVersion": "kopiur.home-operations.com/v1alpha1", "kind": kind,
                     "metadata": {"name": name, "namespace": ns}, "spec": spec}
            patches.append(yaml.safe_dump(patch, sort_keys=False))
    directory.mkdir()
    (directory / "quota.yaml").write_text(yaml.safe_dump(quota, sort_keys=False))
    with (directory / "kustomization.yaml").open("w") as f:
        f.write("apiVersion: kustomize.config.k8s.io/v1alpha1\nkind: Component\nresources: [quota.yaml]\npatches:\n")
        for patch in patches:
            f.write("  - patch: |-\n")
            for line in patch.splitlines():
                f.write("      " + line + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", type=Path, default=MATRIX)
    parser.add_argument("--pool-gib", type=int, default=720)
    parser.add_argument("--other-gib", type=int, default=0)
    parser.add_argument("--split", action="store_true", help="Constrain large clones to one HP per policy")
    parser.add_argument("--render", type=Path, help="New directory for inactive components")
    parser.add_argument("--replay", action="store_true", help="Read seven days of Kopiur runs for a timing estimate")
    args = parser.parse_args()
    slots = rows(SLOTS)
    matrix = rows(args.matrix)
    total, quotas = budget(matrix, slots, args.pool_gib, args.other_gib, args.split)
    print(f"Standard {total} GiB, all staging quotas {sum(quotas.values())} GiB across {len(quotas)} namespaces")
    for host, maximum in limits(quotas, args.split).items():
        print(f"{host}: up to {maximum} GiB staging, {args.pool_gib - total - maximum - args.other_gib} GiB free")
    if args.replay:
        since = datetime.now(timezone.utc) - timedelta(days=7)
        count, peak = replay(items("snapshots.kopiur.home-operations.com"), matrix, slots, since)
        print(f"Replay peak overlap {count}, peak staging {peak} GiB")
    if args.render:
        args.render.mkdir()
        if args.split:
            classes(args.render)
        for ns, size in quotas.items():
            render(args.render / ns, ns, size, slots, args.split)
