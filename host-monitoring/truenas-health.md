# TrueNAS health

Open [TrueNAS health](https://grafana.vanillax.me/d/truenas-health).
Check both collectors, five online pools and twelve SMART results.
A missing series needs investigation. Backup10T receives manual copies only.

The graphs use the existing physical-monitoring app, guest node exporter, Home Assistant plugs, Kubernetes metrics and Kopiur.
The NAS plug excludes the drive shelf. The guest runs inside the NAS.
Look at disk wait alongside demand data misses and ghost hits. A ghost hit means the cache discarded a block that a client needed again.

## Read the NAS sample

Use an approved workstation with the NAS host key already verified, working SSH and noninteractive sudo.
Review [the command](../scripts/truenas-health.py) before running it. It runs read-only checks with administrative access.
It sends Python over SSH and leaves no installed code on TrueNAS.
Keep the JSON private. It lists dataset names. The generated URL contains operational summaries and can enter browser history.

Run from the repository root. Use fresh filenames.

```sh
umask 077
python3 scripts/truenas-health.py > first.json
jq '.pools, .services, .failed_jobs, .tests' first.json
jq -r .dashboard first.json
```

Open the printed URL to populate the dated panels. Grafana refreshes the graphs independently.
Collect another sample later to measure changes in snapshot space.

```sh
python3 scripts/truenas-health.py --previous first.json > second.json
jq -r .dashboard second.json
```

| Signal | How to interpret it |
| --- | --- |
| Pool errors | Check disk read, write and checksum counts separately in JSON. Check permanent data errors in TrueNAS. |
| Scrub age | Investigate over 40 days, or 10 days on boot. A resilver is a rebuild. It can hide a scrub, so the tool checks pool history. |
| Duration | Elapsed minutes include pauses. A successful scheduler job can still skip a scan. Verify the finished scan and error count. |
| Self-tests | Check short tests over 48 powered hours and extended tests over 960 hours. Missing history, wrap and failed results require review. Drive logs roll over. |
| Jobs | Inspect failed cron and scrub jobs in TrueNAS. Job history is finite. Check the actual scan after each window. |
| Space | Compare snapshot bytes on the same dataset. Unused refreservation represents guaranteed space. Releasing it would change allocation guarantees. |
| Availability | Service state, enabled extents, LUN zero mappings and session count are control-plane checks. A disconnected target still needs protection. |
| Backups | Inspect the policy schedule and last success. Check RustFS separately if repository failures rise. A fresh snapshot alone cannot prove recovery. |

The command expects the current SATA and SAS layout and TrueNAS 28. Check the disk mapping after hardware changes.
Review the [TrueNAS scrub API](https://api.truenas.com/v28.0/api_methods_zpool.scrub.run.html) before changing schedules.
Avoid overlapping scrubs with repository maintenance, backup copies and extended tests. Never start a scan to test this dashboard.
To withdraw the dashboard, revert its ConfigMap generator and JSON through Git. No exporter change is necessary.
