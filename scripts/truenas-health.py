#!/usr/bin/env python3
"""Collect a read-only TrueNAS sample over existing SSH. Write only JSON to stdout."""
import argparse
import datetime
import json
from pathlib import Path
import re
import subprocess
import sys
import time
import urllib.parse


def command(*args):
    return subprocess.check_output(args, text=True, timeout=25)


def api(method):
    return json.loads(command("midclt", "call", method))


def self_tests(data):
    hours = data.get("power_on_time", {}).get("hours")
    entries = data.get("ata_smart_self_test_log", {}).get("standard", {}).get("table", [])
    entries += [data[f"scsi_self_test_{i}"] for i in range(20) if f"scsi_self_test_{i}" in data]
    found = {}
    for entry in entries:
        kind = entry.get("type", entry.get("code", {})).get("string", "").lower()
        result = entry.get("status", entry.get("result", {}))
        stamp = entry.get("lifetime_hours", entry.get("power_on_time", {}).get("hours"))
        for name, pattern in [("short", "short"), ("long", "extended|long")]:
            if name in found or not re.search(pattern, kind):
                continue
            status = result.get("string", "unknown")
            if result.get("value") == 0 and hours is not None and stamp is not None and hours >= stamp:
                age = hours - stamp
                # ATA lifetime hours wrap at 65536. Keep the ambiguity visible.
                if "lifetime_hours" in entry and age >= 65536:
                    found[name] = f"{age % 65536}h (wrap?)"
                    continue
                status = f"{age}h" + (" overdue" if age > (48 if name == "short" else 40 * 24) else "")
            found[name] = status
    return {name: found.get(name, "unknown") for name in ("short", "long")}


def leaves(node):
    if not node.get("vdevs"):
        yield node
    for child in node.get("vdevs", {}).values():
        yield from leaves(child)


def previous_scrub(name):
    # A resilver replaces the last scan. Match the completed scrub by transaction group.
    txg = int(command("zpool", "get", "-Hp", "-o", "value", "last_scrubbed_txg", name))
    if not txg:
        return {"state": "NO RECORD"}
    start = None
    for line in command("zpool", "history", "-i", name).splitlines():
        if "scan setup" in line:
            start = None
            if "func=1 " in line and f"maxtxg={txg}" in line.split():
                start = time.mktime(time.strptime(line[:19], "%Y-%m-%d.%H:%M:%S"))
        if start and "scan done errors=" in line:
            end = time.mktime(time.strptime(line[:19], "%Y-%m-%d.%H:%M:%S"))
            return dict(state="FINISHED", age_days=int((time.time()-end)//86400),
                        elapsed_minutes=int((end-start)//60), errors=int(line.split("errors=")[1].split()[0]))
    return {"state": "unknown"}


def collect():
    pools, disks, datasets = {}, {}, {}
    for name, pool in json.loads(command("zpool", "status", "-jLPp"))["pools"].items():
        root = pool["vdevs"][name]
        scan = pool.get("scan_stats", {})
        scrub = {"state": "unknown"}
        if scan.get("function") == "SCRUB":
            scrub = {"state": scan["state"], "errors": int(scan["errors"])}
            if scan["state"] == "FINISHED":
                end = int(scan["end_time"])
                scrub.update(age_days=(int(time.time()) - end) // 86400,
                             elapsed_minutes=(end - int(scan["start_time"])) // 60)
            elif int(scan.get("scrub_pause", 0)):
                scrub["state"] = "PAUSED"
        elif scan.get("function") == "RESILVER":
            scrub = previous_scrub(name)
        devices = []
        for leaf in leaves(root):
            match = re.fullmatch(r"/dev/(sd[a-z]+)\d+", leaf["name"])
            if not match:
                raise ValueError("Check the new disk layout before using the SATA/SAS mapping")
            disk = match[1]
            devices.append(disk)
            raw = subprocess.run(["smartctl", "-j", "-A", "-l", "selftest", "/dev/" + disk],
                                 capture_output=True, timeout=15)
            disks[disk] = self_tests(json.loads(raw.stdout))
        pools[name] = dict(state=pool["state"], allocated=int(root["alloc_space"]),
                           size=int(root["total_space"]), data_errors=int(pool["error_count"]),
                           io_errors={k: sum(int(v.get(k, 0)) for v in leaves(root))
                                      for k in ("read_errors", "write_errors", "checksum_errors")},
                           scrub=scrub, devices=devices, last_scan=scan.get("function"))
    for line in command("zpool", "iostat", "-Hpl", "1", "2").splitlines()[-len(pools):]:
        fields = line.split()
        pools[fields[0]]["wait_ms"] = [round(int(n)/1e6, 1) if n != "-" else None for n in fields[7:9]]
    columns = "name,referenced,logicalused,usedbysnapshots,usedbyrefreservation,reservation,refreservation"
    for row in command("zfs", "list", "-Hp", "-t", "filesystem,volume", "-o", columns).splitlines():
        name, *values = row.split("\t")
        datasets[name] = dict(zip(columns.split(",")[1:], map(int, values)))
    services = {s["service"]: s["state"] for s in api("service.query")
                if s["service"] in ("cifs", "iscsitarget", "nfs")}
    targets = {t["id"]: t["name"] for t in api("iscsi.target.query")}
    extents = {e["id"]: e["disk"] for e in api("iscsi.extent.query") if e["enabled"]}
    mappings = api("iscsi.targetextent.query")
    for name in ("steam-linux", "steam-windows"):
        mapped = any(targets.get(m["target"]) == name and m["lunid"] == 0
                     and extents.get(m["extent"]) == "zvol/BigTank/" + name
                     for m in mappings)
        services[name] = "mapped" if mapped else "CHECK"
    jobs = [j["method"] for j in api("core.get_jobs")
            if j["state"] == "FAILED" and j["method"] in ("cronjob.run", "zpool.scrub.run")]
    return dict(at=datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
                pools=pools, tests=disks, datasets=datasets, services=services,
                failed_jobs=jobs, sessions=len(api("iscsi.global.sessions")))


def dashboard(report, previous):
    values = {"sample": report["at"], "services": " · ".join(
        f"{k} {v}" for k, v in report["services"].items()) + f" · {report['sessions']} iSCSI sessions"}
    rows = []
    for name, p in report["pools"].items():
        scan = p["scrub"]
        age = scan.get("age_days")
        result = scan["state"]
        if age is not None:
            result += f" {age}d ago, {scan['elapsed_minutes']} min"
            if age > (10 if name == "boot-pool" else 40):
                result += " OVERDUE"
        result += f", errors {scan.get('errors', '?')}"
        errors = sum(p["io_errors"].values())
        rows.append(f"{name} {p['state']} {100*p['allocated']/p['size']:.1f}% · "
                    f"data errors {p['data_errors']} · disk errors {errors} · scrub {result}")
    values["pools"] = " | ".join(rows) + f" | failed cron or scrub jobs retained {len(report['failed_jobs'])}"
    values["latency"] = " | ".join(
        f"{name} {','.join(p['devices'])} " + " / ".join("-" if n is None else str(n) for n in p["wait_ms"])
        for name, p in report["pools"].items())
    values["tests"] = " | ".join(f"{d} {v['short']} / {v['long']}" for d, v in sorted(report["tests"].items()))
    rows = []
    for name, ds in report["datasets"].items():
        snap = ds["usedbysnapshots"]
        held = ds["usedbyrefreservation"]
        if name not in ("BigTank/rustfs", "BigTank/steam-linux", "BigTank/steam-windows",
                        "BigTank/k8s/frigate", "vm-ssd/talosnas1-longhorn", "vm-ssd/talosnas1-system"):
            continue
        old = previous.get("datasets", {}).get(name)
        delta = f" ({(snap-old['usedbysnapshots'])/2**30:+.2f})" if old else ""
        rows.append(f"{name} {snap/2**30:.2f}{delta} / {held/2**30:.2f}")
    values["space"] = " | ".join(rows) + " | baseline " + previous.get("at", "none")
    query = urllib.parse.urlencode({"var-" + k: v for k, v in values.items()})
    return "https://grafana.vanillax.me/d/truenas-health/truenas-health?" + query


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous", type=Path, help="Earlier local JSON for snapshot deltas")
    args = parser.parse_args()
    previous = json.loads(args.previous.read_text()) if args.previous else {}
    remote = subprocess.run(["ssh", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes", "-oConnectTimeout=8",
                             "truenas_admin@192.168.10.133", "sudo -n python3 -"],
                            input=Path(__file__).read_bytes(), stdout=subprocess.PIPE, check=True, timeout=100)
    report = json.loads(remote.stdout)
    report["dashboard"] = dashboard(report, previous)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    if sys.argv[0] == "-":
        print(json.dumps(collect()))
    else:
        main()
