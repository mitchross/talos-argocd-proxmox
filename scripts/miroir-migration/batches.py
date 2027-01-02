"""Project the reviewed migration by namespace. No cluster writes or automatic releases."""
import argparse
import csv
import sys
from pathlib import Path

from capacity import HOSTS, MATRIX, SLOTS, budget, limits, rows

BATCHES = (
    "restore-canary",
    "deal-scout",
    "imagery searxng worldmonitor libretranslate whisper vllm",
    "nginx-example copyparty jellyfin tubesync dozzle pi-roam mlflow presenton perplexica bifrost open-webui",
    "glitchtip umami intercept artex karakeep",
    "geocoder product-bench radar-ng immich",
    "consumers-energy-sync home-assistant wyze-bridge frigate",
    "paperless-ngx redis-instance",
    "container-registry gitea gitea-actions",
    "hindsight hermes temporal",
    "loki-stack prometheus-stack",
)


def plan(matrix, slots, pool, other, split):
    by_ns = {ns: i for i, group in enumerate(BATCHES) for ns in group.split()}
    if len(by_ns) != sum(len(group.split()) for group in BATCHES):
        raise ValueError("Duplicate namespace")
    if {row["namespace"] for row in matrix} != set(by_ns):
        raise ValueError("Review changed namespace coverage")
    if len({(r["namespace"], r["pvc"]) for r in matrix}) != len(matrix):
        raise ValueError("Duplicate claim")
    if any(r["destination"] not in {"miroir-standard", "truenas-nfs", "emptyDir"} for r in matrix):
        raise ValueError("Review destination")
    if pool <= 0 or other < 0:
        raise ValueError("Invalid pool or reservation")
    total, quotas = budget(matrix, slots, sys.maxsize, 0, split)
    standard = 0
    active = {}
    for index, group in enumerate(BATCHES):
        batch = [r for r in matrix if by_ns[r["namespace"]] == index]
        added = sum(int(r["proposed_gib"]) for r in batch if r["destination"] == "miroir-standard")
        standard += added
        active.update({ns: quotas[ns] for ns in group.split() if ns in quotas})
        stages = limits(active, split)
        missing = [r["namespace"] + "/" + r["pvc"] for r in batch if not r["used_gib"]]
        holds = [r["namespace"] + "/" + r["pvc"] for r in batch
                 if r["kopia_path"] and (r["backup"] != "Succeeded" or int(r.get("backup_bytes") or 0) <= 0)]
        yield dict(batch=f"{index:02}", claims=len(batch), protected=sum(bool(r["kopia_path"]) for r in batch),
                   added_gib=added, standard_gib=standard, gen12_staging=stages[HOSTS[0]],
                   gen13_staging=stages[HOSTS[1]], remaining_gib=pool - other - standard - max(stages.values()),
                   missing_usage=" ".join(missing), backup_holds=" ".join(holds), namespaces=group)
    if standard != total or active != quotas:
        raise ValueError("Unaccounted reservation")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", type=Path, default=MATRIX)
    parser.add_argument("--pool-gib", type=int, default=720)
    parser.add_argument("--other-gib", type=int, default=0)
    parser.add_argument("--split", action="store_true")
    args = parser.parse_args()
    report = list(plan(rows(args.matrix), rows(SLOTS), args.pool_gib, args.other_gib, args.split))
    writer = csv.DictWriter(sys.stdout, fieldnames=list(report[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(report)
    if any(batch["remaining_gib"] < 0 for batch in report):
        sys.exit("Stop before the first negative balance")
