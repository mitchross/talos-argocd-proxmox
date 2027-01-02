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

| 2 January 2027 at 05:55 UTC | Result |
| --- | --- |
| Longhorn V1 workload requests | 1,324.125 GiB across 62 claims, excluding temporary Kopiur staging |
| Mounted filesystem use | 233.116 GiB on 58 healthy attached volumes. Four detached volumes lacked current readings. |
| Longhorn allocation including snapshots | 278.964 GiB across logical volumes. Approximately 527.318 GiB across 114 active replica records. |
| Change over 14 days | +6.395 GiB across 49 comparable claims. Registry grew 5.89 GiB and Hermes grew 4.30 GiB. |
| Kopiur | 35 latest runs succeeded. 34 reported positive sizes. One reported zero bytes. Another 27 claims declare exemptions. |

The script uses the largest kubelet reading per claim across nodes.
It skips growth comparisons for claims younger than 14 days.
Longhorn reports one actual size per volume. Multiplying by replica count estimates physical allocation before host storage overhead.

### Check what a successful upload contains

The inventory matches each policy to its last terminal run, snapshot ID and completion time.
`backup_bytes` shows the logical upload size. A blank means no matched size. Zero means Kopiur reported zero bytes.
`batches.py` lists protected claims with absent or empty evidence under `backup_holds`. Reserve their capacity even while they wait.
The inventory excludes only the identified disposable cross-driver restore in `miroir-canary` and temporary Longhorn staging claims.
The retirement check still counts these dependencies.

**Hold only the Wyze session for zero bytes.** The bridge has no running replicas.
The [enrollment change](https://github.com/mitchross/talos-argocd-proxmox/pull/3060) removes the session seed until enrollment.
Longhorn recorded the last pod reference on 13 October. All 19 successful retained uploads reported zero bytes and a Kopia ID.
Three other retained runs failed. No retained successful upload demonstrates a recoverable session.
This is consistent with an unenrolled receiver. The detached source contents remain unverified.

Keep the old claim. Compare an offline file inventory and a separate restore before cutover.
Verify the seed independently before enabling the receiver. Never print session contents.
Continue preparing the other claims. A positive upload size alone cannot prove recovery.

### Prepare isolated restores for later batches

Run this read-only command from the repository root with PyYAML installed.
Use a new private directory outside Git. Omit the namespace option to check every scheduled Longhorn source.

```sh
python3 -B scripts/miroir-migration/rehearse.py /tmp/miroir-checks --namespace open-webui
```

The command writes one inactive Kustomize component per eligible backup.
A hold returns a nonzero exit status. Review the named claim separately. Other candidates remain available.
The output contains a Restore and a new PVC. It leaves writers, source claims, schedules and policy identities unchanged.
For example, Open WebUI uses claim `storage-recovered` but Kopia path `/pvc/storage`.

1. Verify the source UID, backup age, proposed size, available space on both HPs and restore queue.
   Check the referenced Snapshot still exists before merge. A scheduled recovery point can expire.
2. Copy only the selected component to the feature branch. Include it after the shared backup component.
   Check the rendered `snapshotRef`, `onMissingSnapshot: Fail`, mover identity, enabled node selector and new PVC name.
   The existing bootstrap policy can allow an empty volume. Never inherit that setting for a recovery check.
3. Add an application-specific read-only reader Job to the same PR. Select an enabled worker.
   The class waits for a consumer. Charge each temporary claim on both HPs. Restores bypass the repository limit.
4. Match the populated claim UID and exact Kopia ID. Verify both HP replicas and quorum.
   Check the restored data and application invariants. A successful upload or bound claim alone proves neither.
5. Keep the old claim. Use a fresh pinned upload after quiescing writers for the actual switch.
   The preview creates no final capture and cannot establish write consistency.

The January 2 inventory has two dependencies outside the target PVC manifests.

- Only the shed worker advertised Intercept's USB radios. It cannot run the Miroir agent.
  Keep `intercept-data` on Longhorn until the radios have an eligible host or another placement passes recovery checks.
  Verify both the USB label and Miroir registration before moving this consumer.
- The monthly Hermes drill deletes a fixed canary PVC and Restore.
  Update and verify its target before switching the sleeper. Keep the drill away from the rollback claim.

### Proposed placement

- Place 56 single-writer claims on `miroir-standard` for 500 GiB per HP with two copies.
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
Keep imagery at 20 GiB for its 18 GiB cache. Reserve 50 GiB for Prometheus retention and its write-ahead log.
These proposals need a full restore and peak-load test. Never shrink a bound claim.
Check database maintenance space, ingest bursts, sparse files and measured growth before selecting a final size.

### Bound staging on two HPs

Keep both admission ratios at 1. Each HP has a 720 GiB data pool.
The volume group keeps the remaining space for metadata and repair.
Budget a temporary clone at the full request on either HP. The [Miroir controller](https://github.com/home-operations/miroir/blob/0.12.17/internal/csi/placement.go) counts it when admitting later volumes.
[Kopiur](https://github.com/home-operations/kopiur/blob/0.11.7/crates/controller/src/io/staging/builders.rs) requests the larger of the source request and snapshot restore size.

| Per-HP case | GiB committed | Room against 720 GiB |
| --- | ---: | ---: |
| Standard claims | 500 | 220 |
| Plus replay peak | 599 | 121 |
| Plus two largest distinct stages instead, 97 and 30 | 627 | 93 |
| Plus all 28 namespace staging quotas instead | 717 | 3 |

The last row assumes every namespace fills its quota on the same HP.
It includes all proposed standard requests, including growth within those requests.
It excludes tests, failed cleanup after PVC deletion, other classes, expansion and extra recovery claims.
Check current free data, thin-pool metadata and provisioned bytes on both HPs before admitting a batch.
Stop on stale statistics. Account for pinned snapshots, untrimmed writes and replication overhead separately.

#### Constrain large temporary copies

Use `--split` for the two-HP layout after verifying real CSI placement.
Keep up to 4 GiB per small namespace flexible. Reserve Hermes on Gen12 and the other larger stages on Gen13.
The two extra staging classes constrain topology. The mover selects the same host. Each quota blocks the other staging classes.
These limits apply only to the generated policies. Application volumes stay portable.

| Host | Maximum staging | Standard plus staging | Remaining before other uses |
| --- | ---: | ---: | ---: |
| Gen12 | 134 GiB | 634 GiB | 86 GiB |
| Gen13 | 120 GiB | 620 GiB | 100 GiB |

Verify the `miroir.home-operations.com/node` topology key and values on both CSINodes and Nodes.
Each restricted CSI class placed its test clone on the intended HP.
The Gen12 Kopiur upload used the flexible class with a fixed mover.
Check each restricted class with its matching Kopiur mover before relying on these limits.
A missing host can delay or fail its backups. Do not switch to flexible staging without recalculating capacity.
If placement differs, use the unconstrained estimate above. Stop before consuming the required margin.

#### Three controls

1. [Spread 35 schedules](https://github.com/mitchross/talos-argocd-proxmox/blob/main/scripts/miroir-migration/slots.csv) across UTC.
   Keep 28 daily and seven six-hourly schedules. Leave at least 20 minutes between planned Miroir starts.
   Use `Forbid` per policy. Keep existing direct NFS backups intact.
2. Limit `cluster-kopia.spec.concurrency.maxConcurrentJobs` to two.
   [Kopiur checks before staging](https://github.com/home-operations/kopiur/blob/0.11.7/crates/controller/src/snapshot/launch.rs).
   Queued backups retry automatically. [Restores bypass the cap](https://github.com/home-operations/kopiur/blob/0.11.7/crates/api/src/common/concurrency.rs) and count against subsequent admissions.
   The cap affects this entire repository, including Longhorn and NFS.
3. Limit each namespace to one permitted staging claim and the largest planned clone in that namespace.
   [StorageClass quotas](https://kubernetes.io/docs/concepts/policy/resource-quotas/#storage-resource-quota) cover outstanding claims even when no mover Job exists.
   The one-copy class waits for an eligible mover.
   A quota denial can fail a backup. Inspect the existing stage and policy conditions. Never delete an active clone.

The seven-day sample at 05:55 UTC contained 282 retained, completed runs across 35 claims.
Using creation through reported completion gave four overlapping runs and a peak of 130 GiB at proposed sizes.
Replaying each claim's longest observed run on the new schedule gave two overlapping runs and 99 GiB.
This estimates timing from Longhorn. Pruning, retries, queue delays and later cleanup can change the result.
The quota budget remains independent of this timing estimate.

#### Prepare the limits through Git

From the repository root, install PyYAML in your development environment. Use a new output directory.
The first command checks the reviewed plan offline. The second reads Kopiur status. Neither applies resources.

```sh
python3 scripts/miroir-migration/capacity.py --split --render /tmp/miroir-budgets
python3 scripts/miroir-migration/capacity.py --split --replay
```

Use `--matrix /tmp/miroir-migration.csv` to verify a fresh inventory before the first wave.
Keep already migrated volumes in the reviewed matrix for subsequent waves.
Set `--pool-gib` to the smaller measured capacity rounded down.
Charge additional reservations with `--other-gib`. Include benchmarks, canaries, local claims, residual volumes and simultaneous restores.
A total above capacity stops generation. Preserve a separate operational margin.

1. Check the [repository limit](https://github.com/mitchross/talos-argocd-proxmox/blob/main/infrastructure/backup/kopiur/kustomization.yaml) after Argo CD syncs `kopiur-config`.
   Require `Ready` and a limit of two. Monitor each six-hourly schedule, daily Longhorn backups and direct NFS uploads.
   Check queue delays against each backup deadline. A successful run with zero bytes still needs investigation.
   If backups miss deadlines, remove only the `../../../scripts/miroir-migration/repository` component through Git.
   Confirm the limit disappears and queued runs finish. Leave policies, retention and repository identity unchanged.
2. Compare the generated `staging-classes.yaml` with the deployed classes before using split policies.
   At each namespace cutover, include its generated component after the shared backup component.
   Update the source PVC and preserve the old Kopia path in the app.
   Move all listed policies together or split the patches explicitly. Confirm remaining Longhorn policies still target Longhorn.
   Deal Scout already includes its generated component in the inactive cutover.
3. Verify the quota, mover selector and scheduled upload in the live namespace.
   Update the quota before growing a protected source. Recheck both pools before changing a schedule or adding a namespace.
4. For a large restore, suspend scheduled runs through Git and wait for active stages to clear.
   With stages cleared, a second 97 GiB Hermes claim brings the total to 597 GiB before other reservations.
   Confirm free space first. Resume schedules after recovery and confirm the next backup.

An isolated Kubernetes 1.38 API accepted one 2 GiB Deal Scout stage.
It refused a 3 GiB stage and a second simultaneous claim. Longhorn and standard claims remained admissible.
The test initialized quota status explicitly because the API fixture lacks the quota controller.
All 28 generated quotas and 35 policy and schedule pairs passed schema checks against current Kopiur objects.
The repository limit changes no quotas, schedules or storage classes.

```sh
kubectl get clusterrepository cluster-kopia -o custom-columns='PHASE:.status.phase,LIMIT:.spec.concurrency.maxConcurrentJobs'
kubectl get snapshotschedules.kopiur.home-operations.com -A
kubectl get snapshotpolicies.kopiur.home-operations.com -A
```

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

### Review each transition

Keep the shared backup component. Append only the named migration component after it in the app's `kustomization.yaml`.
Replace that last entry for each phase. Never enable multiple phases together.
Render the app with `kustomize build my-apps/personal-projects/deal-scout --enable-helm`.
Compare both claims and the policy before merging. Check Argo CD and live state after every merge.

1. **Pause** with `../../../scripts/miroir-migration/pause`.
   Pause external ingest and drain Temporal jobs first.
   Confirm the dashboard has no pods, no writer remains and the backup schedule is suspended.
   Record the original claim UID in `OLD_UID`. Record the UTC freeze time in `FROZEN_AT` after the last writer exits.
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
    python3 -B scripts/miroir-migration/gate.py --source-uid "$OLD_UID" --frozen-at "$FROZEN_AT"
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
Never run both writers. Keep the original claim until application checks, an independent restore and rollback review pass.
Remove temporary resources and release the pin only through a separate reviewed cleanup after retention checks.
Never remove finalizers or force promotion.

For later waves, stop related writers together, drain queues and checkpoint databases.
Use one consistent recovery point for files and database records. Validate known rows and application reads after recovery.
For exempt claims, prove rebuildability or copy offline and verify ownership and hashes.
Keep logs and monitoring available during migrations.
### Complete the migration

Run `python3 -B scripts/miroir-migration/batches.py --split`. Review all 11 batches, from restore-canary to monitoring.
Hold the four claims without current usage until measured. Recheck every dependency and backup after each batch.
Run `python3 -B scripts/miroir-migration/retirement.py` before requesting Longhorn retirement.
The command reports live defaults, classes, claims, controllers, backup references and backend objects. Findings return a nonzero exit.
Review Git templates and backup defaults separately. Replace the Longhorn recovery target in the canary before retirement.
Check that all eligible workers can mount restored claims. Verify application data and recovery from an empty target.
Obtain approval before changing the default, deleting rollback copies or uninstalling the driver.
Remove dependent policies and classes before their controller. Require zero remaining Longhorn volumes, snapshots, replicas, attachments and consumers.
