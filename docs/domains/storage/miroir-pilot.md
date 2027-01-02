# Move replicated storage to Miroir

**Longhorn still serves all 62 workload claims.** Miroir serves disposable validation volumes on three workers.
Keep Longhorn as default. Require owner approval before moving any application.

| Physical deployment on 2 January 2027 UTC | Verified state |
| --- | --- |
| Gen12 and Gen13 | One 720 GiB thin pool per HP. Each standard volume has one copy on each S3700. |
| Dell | Diskless voter and remote writer. No replicated application blocks reside here. |
| Piraeus | Pilot volumes, pools, operator, metadata and namespace removed. Never repeat disk initialization. |
| Kopiur | Both [physical recovery checks](miroir-bench.md#physical-results) passed. Verify each application separately before [migration](miroir-migration.md). |

## Follow one write

![Dell sends blocks to both HP SSDs and supplies the third vote.](../../assets/figures/miroir-pilot.svg)
![Kopiur reads a temporary HP clone. Dell checks a new Longhorn volume restored from RustFS.](../../assets/figures/miroir-restore.svg)

1. A pod asks for a `miroir-standard` volume. The controller records the placement in a `MiroirVolume`.
2. Both HP agents create logical volumes. LVM allocates physical blocks as applications write them.
3. Dell, which holds the third vote, opens a remote block device. DRBD, the kernel replication driver, promotes the writer automatically.
4. DRBD sends the changed blocks to Gen12 and Gen13. Protocol C waits for both healthy disks before acknowledging the write.
5. After release, Gen12 can mount the same filesystem. This is single-writer storage. Never force a second writer.

The [controller](https://github.com/home-operations/miroir/blob/0.12.17/internal/nodemap/nodemap.go) prefers a spare in another zone, then sorts by node name.
Only the HPs and Dell are active. Dell is the sole independent voter.
With seven workers, the same placement test chose the NUC. Check each new volume after adding clients.
The chart cannot pin a specific voter. Keep the other clients out until the three-host checks pass.
Ordinary clients do not vote. A pod on the voting node can use its existing diskless device.

## Know when writes stop

| Event | Expected effect |
| --- | --- |
| Vote unavailable | Both connected HPs can write. Wait for the vote before taking either HP offline. |
| One HP unavailable | The remaining current HP and vote can serve existing data. Verify quorum and fence the old writer before a handover. |
| Only one HP remains without the vote | Expect I/O errors under the Miroir `freeze` policy. Stop writers. Restore connectivity and check whether the filesystem needs a remount. |
| One of two storage hosts offline | No spare can hold a second copy. A new claim can wait or fail. Never reduce the replica count to unblock it. |
| Controller fails | The second controller can take the lease. Check provisioning and the existing kernel data path separately. |

DRBD quorum depends on connection history and current data. Count fresh reports from all peers before maintenance.
The [DRBD regression](miroir-drbd.md) reproduced loss of access to both copies on stock 9.3.5. A third disk cannot qualify remote reads by itself.

## Release the two HP disks

For a fresh installation, follow the [GitOps procedure](https://github.com/mitchross/talos-argocd-proxmox/tree/main/infrastructure/storage/miroir) one worker at a time.
The two test volumes, snapshot and empty pools were removed after the ownership and [recovery checks](miroir-omni.md).
After operator removal, all four former participants had zero DRBD minors and no port 9810 listener.

1. Confirm the obsolete Application is gone. Check retained metadata against the encrypted copy before approved cleanup.
2. Verify the controller pair, three unselected groups and zero desired agents. Keep Longhorn default.
3. Use official Talos 1.15.0 and signed DRBD 9.3.5. The owner accepts the availability risk. Keep signature checks enabled.
4. Apply the numbered Omni settings. Check each worker before continuing. Do not sync the final template directly.
5. Verify each exact WWN, serial, capacity and ownership again. The activation label permits native LVM creation.
6. Verify independent recovery before each production cutover. Never force a writer after quorum loss.

A Miroir storage agent can [tear down foreign DRBD resources](https://github.com/home-operations/miroir/blob/0.12.17/internal/agent/sweeps.go).
Changing ports alone cannot isolate two managers. A sync wave orders resources inside one application. It cannot enforce these cross-application checks.

## Choose a class

| Class | Copies and placement | Use |
| --- | --- | --- |
| `miroir-standard` | Two HPs, independent diskless vote, remote access | Portable RWO application data |
| `miroir-local` | One HP, node-local | Explicitly regenerable caches only. Losing the host loses access. |
| `miroir-staging` | One temporary clone in the same pool and filesystem as the source | Kopiur movers only. Avoid a replicated resync for every backup. |

[Miroir disables remote access for a single copy](https://github.com/home-operations/miroir/blob/0.12.17/internal/csi/controller.go#L1590-L1606).
The local and flexible staging classes use the same parameters. The staging name lets policies and dashboards distinguish temporary clones.
Two additional staging classes, `miroir-staging-gen12` and `miroir-staging-gen13`, restrict each large clone to one HP.
All five wait for a consumer, permit expansion and delete their volumes when claims are removed.
Protect production PVCs from automatic pruning. Expand through the app's Git declaration after checking both pools. Verify filesystem size after expansion.
Keep TrueNAS NFS, SMB and other existing shares. Do not place shared writers on this RWO class.

Start with the HPs and Dell. Add the NUC, TrueNAS VM and two wired retiring workers after validation.
Exclude the shed and control plane. Only HPs advertise `s3700`.
Other workers need a [mapped node](https://github.com/home-operations/miroir/blob/0.12.17/docs/src/content/docs/remote-consumers.md).
Their unused `clients` loopfile pool needs a reflink-capable host filesystem. No class selects it.
Require `node.vanillax.dev/miroir=enabled` on pods and restore movers.
Require `node.vanillax.dev/miroir-pool=s3700` on backup movers.
Check CSINode registration, the scheduler's VolumeLimitScaling gate and a negative scheduling test. Remote PVs can lack node affinity.

## Recover one volume

1. Stop conflicting writers. Flush files and coordinate related databases. Checkpoint SQLite or shut down Postgres cleanly before the final upload.
2. Create a CSI snapshot and restore it to a new PVC. Compare checksums. This still depends on the original pool.
3. Run the Kopiur policy. Confirm a successful upload, nonzero files and bytes, the Kopia ID and clone cleanup.
4. Pin the recovery point. Reference a Restore through the new PVC's `dataSourceRef`. Use `onMissingSnapshot: Fail` for expected data.
5. Keep writers stopped until the restored UID, resolved ID, hashes, database checks and application reads match.
6. Check a scheduled upload separately. Preserve identities, mover UID and GID, credentials and the repository password outside the cluster.

If RustFS is unreachable, keep the claim pending. Repair connectivity and check the Restore status.
For a missing snapshot, verify the repository, identity, source path and retention. Recreate only an approved failed, unbound target through Git.
Only the first empty disposable sample uses `Continue`. Never replace a failed restore with an empty production claim.
The [isolated repository test](https://github.com/mitchross/talos-argocd-proxmox/blob/main/scripts/miroir-backup.sh) used Kopia 0.23.1 and RustFS 1.1.0.
It recovered two 8 MiB files with matching hashes from a fresh client. A missing object and an unavailable backend produced no target.
Kopiur 0.11.7 passed 2,710 library tests and 12 Kopia integration tests. Both live Kopiur movers used Gen13. Dell verified restore-before-bind on a separate Longhorn claim.

Follow [cluster recovery](../../disaster-recovery.md) for a rebuild. Recover the original DRBD key and control state together before touching surviving volumes.
If rebuilding from backups alone, use fresh storage. Keep old disks disconnected until recovery succeeds.

## Grow or retire storage

- **Current limits.** The 720 GiB data pool leaves space for LVM metadata and repair. Both admission ratios are 1.
  Missing or stale capacity can bypass placement checks. Stop on stale metrics. Reserve full clone requests, simultaneous restores and growth on each affected host.
- **Add a disk.** Verify its WWN and ownership. Add a named pool to the matching group and select that name in a class.
  Give a replicated pool the same name on distinct hosts. Different capacities work. Two disks on one host give one failure domain.
- **NUC transition.** The 400 GB drive still has a Longhorn mount. Keep it diskless for Miroir despite zero scheduled replicas.
  Before replacing it, verify all Longhorn replicas and backing images have left. Retire its disk configuration and Talos user volume separately.
  Register the new WWN in a dedicated group. Remove the NUC from the client group and check generated nodes before assigning storage.
  Keep two copies across three 800 GB hosts. Check actual distribution. Existing volumes do not automatically rebalance.
- **Replace or retire.** Stop new placements. Check local caches, snapshot pins and independent recovery. Move one affected volume at a time.
  Prefer a new claim and verified restore on remaining hosts. With only one current copy, restore redundancy before further maintenance.
  Check clients, votes and snapshots before removing group membership. Inspect retained MiroirNodes and finalizers. Never clear them automatically.
- **Rejoin.** Fence stale writers. Require every local disk current, all links established, quorum, zero unsynced bytes and matching data.
  Adding VG extents alone [does not grow an existing thin pool](https://github.com/home-operations/miroir/issues/788).

Automatic client conversion and eviction stay off. Two HPs leave no replacement target. Snapshots can pin replicas.
After the third drive arrives, test [native replacement](https://github.com/home-operations/miroir/blob/0.12.17/docs/src/content/docs/resilience.md) against the longest maintenance window before enabling it.
Use [health checks](miroir-health.md) before every node change. Weekly DRBD verification checks replicas. It does not repair them.
