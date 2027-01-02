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

- Place 56 single-writer claims on `miroir-standard` for 470 GiB per HP with two copies.
- Rebuild the two shared caches on the existing `truenas-nfs` class after testing permissions, shared reads and refill speed. Budget 100 GiB.
- Reserve up to 260 GiB across four disposable scratch and GPU caches. Check each worker's image, log and eviction budget first.
  Use disk-backed `emptyDir` with size limits and ephemeral storage requests only where it fits.
  Test Docker's storage driver there. Keep the current template until that passes.
  Consider `miroir-local` only if cache loss and placement on a storage node are acceptable.
- Preserve all existing NFS and SMB volumes. Keep databases on block storage.

Start with the 15-day filesystem peak. Add the larger of half that peak or 30 days of projected growth.
Project growth from the measured 14-day change when available. Add 1 GiB and round up to whole GiB.
For Hermes, a 63.87 GiB peak gives 97 GiB including headroom.
Cap it at the current request rounded up. Keep current sizes without samples and for registry, Loki, shared and ephemeral data.
These proposals need a full restore and peak-load test. Never shrink a bound claim.
Check database maintenance space, ingest bursts, sparse files and measured growth before selecting a final size.

### Bound staging on two HPs

Keep both admission ratios at 1. Each HP has a proposed 720 GiB data pool.
The volume group keeps the remaining space for metadata and repair.
Budget a temporary clone at the full request on either HP. The [Miroir controller](https://github.com/home-operations/miroir/blob/0.12.17/internal/csi/placement.go) counts it when admitting later volumes.
[Kopiur](https://github.com/home-operations/kopiur/blob/0.11.7/crates/controller/src/io/staging/builders.rs) requests the larger of the source request and snapshot restore size.

| Per-HP case | GiB committed | Room against 720 GiB |
| --- | ---: | ---: |
| Standard claims | 470 | 250 |
| Plus replay peak | 569 | 151 |
| Plus two largest distinct stages instead, 97 and 30 | 597 | 123 |
| Plus all 28 namespace staging quotas instead | 687 | 33 |

The last row assumes every namespace fills its quota on the same HP.
It includes all proposed standard requests, including growth within those requests.
It excludes tests, failed cleanup after PVC deletion, other classes, expansion and extra recovery claims.
Check current free data, thin-pool metadata and provisioned bytes on both HPs before admitting a batch.
Stop on stale statistics. Account for pinned snapshots, untrimmed writes and replication overhead separately.

#### Three controls

1. [Spread 35 schedules](https://github.com/mitchross/talos-argocd-proxmox/blob/main/scripts/miroir-migration/slots.csv) across UTC.
   Keep 28 daily and seven six-hourly schedules. Leave at least 20 minutes between planned Miroir starts.
   Use `Forbid` per policy. Keep existing direct NFS backups intact.
2. Limit `cluster-kopia.spec.concurrency.maxConcurrentJobs` to two.
   [Kopiur checks before staging](https://github.com/home-operations/kopiur/blob/0.11.7/crates/controller/src/snapshot/launch.rs).
   Queued backups retry automatically. [Restores bypass the cap](https://github.com/home-operations/kopiur/blob/0.11.7/crates/api/src/common/concurrency.rs) and count against subsequent admissions.
   The cap affects this entire repository, including Longhorn and NFS.
3. Limit each namespace to one `miroir-staging` claim and the largest planned clone in that namespace.
   [StorageClass quotas](https://kubernetes.io/docs/concepts/policy/resource-quotas/#storage-resource-quota) cover outstanding claims even when no mover Job exists.
   The one-copy class waits for an eligible mover on either HP.
   A quota denial can fail a backup. Inspect the existing stage and policy conditions. Never delete an active clone.

The seven-day sample at 01:15 UTC contained 280 retained, completed runs across 35 claims.
Using creation through reported completion gave four overlapping runs and a peak of 130 GiB at proposed sizes.
Replaying each claim's longest observed run on the new schedule gave two overlapping runs and 99 GiB.
This estimates timing from Longhorn. Pruning, retries, queue delays and later cleanup can change the result.
The quota budget remains independent of this timing estimate.

#### Prepare the limits through Git

From the repository root, install PyYAML in your development environment. Use a new output directory.
The first command checks the reviewed plan offline. The second reads Kopiur status. Neither applies resources.

```sh
python3 scripts/miroir-migration/capacity.py --render /tmp/miroir-budgets
python3 scripts/miroir-migration/capacity.py --replay
```

Use `--matrix /tmp/miroir-migration.csv` to verify a fresh inventory before the first wave.
Keep already migrated volumes in the reviewed matrix for subsequent waves.
Set `--pool-gib` to the smaller measured capacity rounded down.
Charge additional reservations with `--other-gib`. Include benchmarks, canaries, local claims, residual volumes and simultaneous restores.
A total above capacity stops generation. Preserve a separate operational margin.

1. After platform approval, add `../../../scripts/miroir-migration/repository` as a component of `infrastructure/backup/kopiur` in a separate PR.
   Verify live concurrency and a complete backup cycle, including every six-hourly schedule. Revert that component if jobs miss deadlines.
2. At each namespace cutover, include its generated component after the shared backup component.
   Update the source PVC and preserve the old Kopia path in the app.
   Move all listed policies together or split the patches explicitly. Confirm remaining Longhorn policies still target Longhorn.
   Deal Scout already includes its generated component in the inactive cutover.
3. Verify the quota, mover selector and scheduled upload in the live namespace.
   Update the quota before growing a protected source. Recheck both pools before changing a schedule or adding a namespace.
4. For a large restore, suspend scheduled runs through Git and wait for active stages to clear.
   With stages cleared, a second 97 GiB Hermes claim brings the total to 567 GiB before other reservations.
   Confirm free space first. Resume schedules after recovery and confirm the next backup.

An isolated Kubernetes 1.38 API accepted one 2 GiB Deal Scout stage.
It refused a 3 GiB stage and a second simultaneous claim. Longhorn and standard claims remained admissible.
The test initialized quota status explicitly because the API fixture lacks the quota controller.
All 28 generated quotas and 35 policy and schedule pairs passed schema checks against current Kopiur objects.
No production quotas, schedules or classes changed.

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
