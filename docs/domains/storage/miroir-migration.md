# Move Longhorn applications to Miroir

Keep every existing claim and the default StorageClass on Longhorn during validation.
The [migration matrix](miroir-migration.csv) proposes destinations for 62 workload claims.
The [Deal Scout components](https://github.com/mitchross/talos-argocd-proxmox/tree/main/scripts/miroir-migration) are outside Argo CD discovery.

## Check capacity first

Refresh the matrix from the repository root with Python 3.11 or later and a read-only Kubernetes context.
Check the context first. The script queries the cluster's Prometheus service through the Kubernetes API.

```sh
kubectl config current-context
python3 scripts/miroir-migration/inventory.py > /tmp/miroir-migration.csv
```

Compare the output with the reviewed CSV. Stop on missing metrics, failed backups or unexpected claims before moving affected data.
An empty cell means unknown. The application column uses the Argo CD tracking name, application label or namespace.

| 2 January 2027 at 00:28 UTC | Result |
| --- | --- |
| Longhorn V1 workload requests | 1,324.125 GiB across 62 claims, excluding temporary Kopiur staging |
| Mounted filesystem use | 234.817 GiB on 58 healthy attached volumes. Four detached volumes lacked current readings. |
| Longhorn allocation including snapshots | 317.219 GiB across logical volumes. Approximately 602.321 GiB across 114 active replica records. |
| Change over 14 days | +8.180 GiB across 49 comparable claims. Registry grew 5.89 GiB and Hermes grew 4.30 GiB. |
| Kopiur | 35 latest policy runs succeeded. The other 27 claims declare exemptions. Each restore still needs verification. |

The script uses the largest kubelet reading per claim across nodes.
It skips growth comparisons for claims younger than 14 days.
Longhorn reports one actual size per volume. Multiplying by replica count estimates physical allocation before host storage overhead.

### Proposed placement

- Place 56 single-writer claims on `miroir-standard` for 566 GiB per HP with two copies.
- Rebuild the two shared caches on the existing `truenas-nfs` class after testing permissions, shared reads and refill speed. Budget 100 GiB.
- Reserve up to 260 GiB across four disposable scratch and GPU caches. Check each worker's image, log and eviction budget first.
  Use disk-backed `emptyDir` with size limits and ephemeral storage requests only where it fits.
  Test Docker's storage driver there. Keep the current template until that passes.
  Consider `miroir-local` only if cache loss and placement on a storage node are acceptable.
- Preserve all existing NFS and SMB volumes. Keep databases on block storage.

Estimate a new volume at twice the 15-day filesystem peak plus 1 GiB, rounded up to whole GiB.
Cap it at the current request rounded up. Keep current sizes without samples and for registry, Loki, shared and ephemeral data.
These proposals need a full restore and peak-load test. Never shrink a bound claim.
Check database maintenance space, ingest bursts, sparse files and measured growth before selecting a final size.

### Reserve backup and recovery space

[Upstream admission](https://github.com/home-operations/miroir/blob/0.12.17/internal/csi/placement.go) counts a staging clone at its full request on its selected pool.
A one-copy clone can concentrate on either HP. Check the smaller pool's current provisioned bytes, actual free bytes and metadata before each batch.

The seven-day sample of 281 retained Kopiur runs showed up to four overlapping runs.
The script measures creation through reported completion for single-source runs with both timestamps.
That window approximates staging. It excludes pruned runs, incomplete runs and later cleanup.
Replaying these intervals with proposed sizes gave a peak of 162 GiB across staging claims.

| Per-HP case at ratio 1 | GiB committed | Room against 720 GiB |
| --- | ---: | ---: |
| Proposed standard claims | 566 | 154 |
| Plus largest stage, Hermes | 695 | 25 |
| Plus observed peak instead | 728 | −8 |
| Plus four largest stages instead, 129 + 30 + 15 + 12 | 752 | −32 |

LINSTOR reports 745.02 GiB. The proposed 720 GiB data pool leaves VG space for metadata and repair. Recheck Miroir capacity after provisioning.
Even the observed peak exceeds the budget. Leave room for expansion, restore drills or delayed cleanup.
Reserve these separately, including the entire new recovery claim alongside the original.
At the sampled growth rate, another 90 days could add 52.6 GiB of files.
Some growth fits existing requests. Check each claim separately.

**Hold the bulk move.** Keep ratio 1. Count every overlapping clone and simultaneous restore before approving a wave.
A schedule's concurrency policy only controls its own runs.
Stagger schedules in Git and measure again. If runs can overrun the available reserve, postpone those claims.
The 400 GB NUC cannot hold a complete third copy of this plan.
With three 800 GB drives, check actual replica distribution before adding claims.
A third drive cannot relieve a full pool until replicas move or new placements use it.

## First production candidate

Start with Deal Scout after the [platform checks](miroir-pilot.md) and owner review.
One dashboard uses one 2 GiB claim with 1.10 GiB of files.
A short outage affects deal ingestion. The Temporal worker calls the dashboard over HTTP.
The SQLite database includes feedback that a new scan cannot recreate.
Use the separate restore canary first.

The [app](https://github.com/mitchross/talos-argocd-proxmox/tree/main/my-apps/personal-projects/deal-scout) uses a Recreate Deployment.
Confirm a current etcd backup, working RustFS credentials, two healthy replicas and spare restore capacity.
Check the previous backup and the mover's ownership of `deals.db` at UID and GID 1000.
Run local checks from the repository root.

```sh
python3 -B -m unittest discover -s scripts/miroir-migration -v
kubectl -n deal-scout get deployment,pods,pvc,snapshotpolicy,snapshotschedule,restore
```

### One reviewed PR per phase

Keep the shared backup component. Append only the named migration component after it in the app's `kustomization.yaml`.
Replace that last entry for each phase. Never enable multiple phases together.
Render the app with `kustomize build my-apps/personal-projects/deal-scout --enable-helm`.
Compare both claims and the policy before merging. Check Argo CD and live state after every merge.

1. **Pause** with `../../../scripts/miroir-migration/pause`.
   Pause external ingest and drain Temporal jobs first.
   Confirm the dashboard has no pods, no writer remains and the backup schedule is suspended.
   Stop if any backup is running or the target claim or checkpoint already exists.
2. **Capture** with `../../../scripts/miroir-migration/capture`.
   Wait for `deal-scout-before-miroir` to report `Succeeded` and pinned.
   Record the Kopia snapshot ID, source identity and old PVC UID.
   Confirm the upload used the stopped Longhorn source.
3. **Compare** with `../../../scripts/miroir-migration/compare`.
   The comparison Job supplies a consumer for delayed binding.
   Kopiur selects the exact pinned checkpoint by name. A missing backup fails the restore.
   Keep the dashboard stopped. Inspect events if the repository is unreachable or the claim stays pending.

    ```sh
    kubectl -n deal-scout get pvc,restore,snapshot,job
    kubectl -n deal-scout logs job/compare-deal-scout
    python3 -B scripts/miroir-migration/gate.py
    ```

    Require a fresh Job, distinct volumes and an exact snapshot ID match for the current claim UID.
    The Job checks file hashes, ownership, modes and SQLite integrity on both read-only mounts.
    It rejects nonempty journals. Stop and investigate any uncheckpointed writes.
    Check Miroir replica placement, quorum and a known feedback record before proceeding.
4. **Cut over** with `../../../scripts/miroir-migration/cutover` only after reviewing the evidence.
   The dashboard uses the new claim. The original claim remains bound and offline.
   For future rebuilds, the Restore now follows the latest backup of the original identity.
   The same policy keeps the original Kopia path and switches capture and staging to Miroir.
   Confirm the schedule resumed. Check dashboard health and feedback before resuming ingest.
   Require a successful new scheduled backup and a separate restore with matching data.

### Stop and roll back

Before cutover, preserve the original claim, checkpoint and failed target for inspection.
If comparison started, switch to `../../../scripts/miroir-migration/rollback` in a reviewed PR.
It keeps the target and checkpoint in Git and restores the original dashboard and schedule.
If only capture ran, keep just the `checkpoint` component. If only pause ran, remove it.
Confirm the original PVC UID and policy source before restoring access.

After cutover, stop writers again. Capture and verify the new state first.
Reconcile later writes before using the rollback component to switch the deployment and backup policy back together.
Never run both writers. Keep the original claim for at least seven days and through a successful restore drill.
Remove temporary resources and release the pin only through a separate reviewed cleanup after retention checks.
Never remove finalizers or force promotion.

For later waves, stop related writers together, drain queues and checkpoint databases.
Use one consistent recovery point for files and database records. Validate known rows and application reads after recovery.
For exempt claims, prove rebuildability or copy offline and verify ownership and hashes.
Keep logs and monitoring available during migrations.
Require 14 days with zero Longhorn volumes, no remaining consumers or staging dependencies and a successful rebuild drill before proposing retirement.
