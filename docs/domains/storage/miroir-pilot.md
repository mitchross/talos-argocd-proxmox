# Can Miroir replace Piraeus on the two HP Minis?

**Keep Longhorn in production.** Miroir is the preferred next experiment. Leave the agents off until the DRBD issue and disk handover are resolved.

![The GPU sends blocks to both HP SSDs. Dell supplies a third vote.](../../assets/figures/miroir-pilot.svg)
![Gen12 uploads a Miroir backup to RustFS. Dell checks the restored Longhorn volume.](../../assets/figures/miroir-restore.svg)

## Follow one write

1. A pod on the GPU worker writes a file. The worker has a DRBD device without a local data copy.
2. DRBD sends the changed blocks to Gen12 and Gen13. With both copies healthy, protocol C waits for both disks before acknowledging the write.
3. Dell supplies a third vote without storing a copy. It can mount the same volume after the GPU releases it.
4. Two votes form a majority. An ordinary diskless client has no vote. Under `freeze`, losing quorum returns I/O errors. The filesystem may need a remount.

The [Piraeus test](../../inventory/index.md#piraeus-pilot) proved clean remounts and a CSI snapshot restore with LINSTOR.
[Miroir 0.12.17](https://github.com/home-operations/miroir/tree/0.12.17) replaces LINSTOR with a controller, node agents and Kubernetes objects.
Both use DRBD. Fewer components make Miroir worth testing. We have no measurements yet showing a resource saving.

## What we verified on 1 January 2027

| Evidence | Result |
| --- | --- |
| Live Talos | All four workers Ready on Talos 1.15.0 and Kubernetes 1.38.0. DRBD 9.3.5, TCP transport and dm-thin loaded. Usermode helper disabled. |
| Physical ownership | Both WWNs match the [disk map](disk-map.md). Each `/dev/sda` belongs to `linstor_s3700`. Each VG has **zero free extents**. |
| Piraeus | Both 1 GiB test claims have current copies on both HPs. The CSI snapshot is ready. Dell votes for the source, GPU for the restore. |
| Longhorn | Only default class. All 58 attached volumes reported healthy. The NUC keeps its 400 GB S3700. |
| Kopiur | `cluster-kopia` Ready on RustFS, bucket `kopiur`. The Longhorn canary uploaded 329 bytes at 03:44 UTC. Last verification was 27 December. |
| Restore | The 3 December drill passed. The live claim UID, Kopia snapshot ID and first 16 SHA-256 digits of the restored file match its records. This predates the latest backup. |
| Isolated validation | Kubernetes 1.38 admitted the staged objects. With simulated nodes, the pinned controller selected both HPs and a diskless Dell vote for GPU, Dell and Gen12 requests. |
| Unproven on Miroir | Mounts, snapshot and backup recovery, idle safety, host loss, fencing, resync, resource use and performance. |

The HPs each report 745.02 GiB of thin capacity and 744.95 GiB free **inside LINSTOR**.
Two copies give at most one disk of logical capacity before reserves. Losing an HP leaves no third data host for rebuilding.
Keep snapshot and recovery space available. The third 800 GB drive is outside this pilot.

## Why activation is blocked

- [Miroir #636](https://github.com/home-operations/miroir/issues/636) and [DRBD #171](https://github.com/LINBIT/drbd/issues/171) describe both copies becoming outdated after a diskless peer loses contact and reads again.
  The report includes our 9.3.5 module. This is a kernel risk for both managers. We have not observed it here.
  Require a verified fix and an isolated regression test before activating the replicated pilot. Never force a primary to clear this state.
- The [Talos requirements](https://github.com/home-operations/miroir/blob/0.12.17/docs/src/content/docs/requirements.mdx) call for a critical shutdown window covering the agent's 60 seconds.
  All four kubelets reported 30 seconds total and 10 for critical pods. Plan 120 and 60 seconds respectively in a separate Omni change.
- The Piraeus CSI health probe and the Miroir agent both use TCP 9810 on the host.
  Changing that port would still leave two managers controlling DRBD. Retire Piraeus separately before labeling any agent host.
- The [LVM backend](https://github.com/home-operations/miroir/blob/0.12.17/internal/backend/lvmthin.go) expects `vg-miroir-s3700/thinpool` for this named pool.
  It cannot adopt `linstor_s3700/s3700` as configured. The manifest omits `device` to prevent raw device initialization.
  An existing VG can still have a thin pool created or activated. Verify both names before enabling it.
- [#788](https://github.com/home-operations/miroir/issues/788) reports that adding VG space does not grow the thin pool.
  [#699](https://github.com/home-operations/miroir/issues/699) describes automatic promotion leaving an extra copy. Automatic promotion and eviction stay off.

### Why the clients have pool entries

[Remote block access](https://github.com/home-operations/miroir/blob/0.12.17/docs/src/content/docs/remote-consumers.md) requires a mapped node.
Each node needs at least one pool. GPU and Dell get a separate loopfile directory on a reflink-capable filesystem.
Only the HPs advertise `s3700`. No class selects `clients`. Check the agent's reflink probe and the loop module before use.

The controller [selects a spare node](https://github.com/home-operations/miroir/blob/0.12.17/internal/nodemap/nodemap.go) by zone and name.
Dell is the expected vote with today's labels. Check every volume. Neither a third vote nor a local snapshot replaces an independent backup.
A remote PV can lack node affinity. Restrict every consumer and mover to mapped workers.

## Activation and proof

Use the [GitOps runbook](https://github.com/mitchross/talos-argocd-proxmox/tree/main/infrastructure/storage/miroir).
The first sync installs the driver, CRDs and monitoring. No node has the new agent label.
The class, topology, workloads, backup transfer and benchmarks each require a later Git change.

| Check | Pass condition |
| --- | --- |
| Remote writes | GPU writes 8 MiB. Dell remounts, checks it and adds 8 MiB. Gen12 checks both original hashes. Neither data copy moves. |
| CSI recovery | Gen13 reads a different claim restored from the CSI snapshot. Both SHA-256 hashes match the writers' logs. |
| Independent recovery | Kopiur uploads through a Miroir staging clone. Dell reads both originals from a fresh Longhorn PVC populated from that RustFS backup. |
| Quorum and host loss | One safe writer, zero acknowledged writes lost, application ready within the proposed ten minutes. Record time to restore both replicas separately. |
| Performance | Compare equivalent local and remote profiles, placement, p99 sync latency, throughput, idle footprint and rebuild traffic. |

### Measurements so far

A 15-minute Prometheus window ending at 22:01 UTC showed 1.31 CPU cores and 7,081 MiB for Longhorn.
Piraeus used 0.046 cores and 2,155 MiB. These are namespace totals under different loads.
Longhorn served production. Piraeus held test volumes. **Neither is an idle baseline.**

| Matched test | Longhorn | Miroir |
| --- | --- | --- |
| Gen12 and GPU p99 fsync, sequential read/write, attach time | Pending | Pending |
| Idle CPU and working set on the four workers | Pending | Pending |

Do not substitute the [December disk results](../../inventory/2026-12-08-disk-bench.md) for this comparison.

## Rollback and migration

1. Leave the default class and existing claims unchanged. Stop at the first failed check. Preserve logs, both copies and the DRBD key.
2. Before activation, revert the driver change through Git. The ApplicationSet preserves resources when a path disappears. Verify retained resources explicitly.
3. After activation, stop test writers and verify independent recovery before any cleanup. Obtain approval for each deletion. The test classes use `Delete`.
4. Preserve the CRDs and key while any volume exists. Never arm the [destructive uninstall hook](https://github.com/home-operations/miroir/blob/0.12.17/docs/src/content/docs/uninstall.md).
5. After approval and all tests, choose one low-risk service. Quiesce writes, capture a backup and [restore to a new claim](pvc-storageclass-migration.md).
6. Verify application records and hashes before switching. Keep the old claim stopped and intact. Reconcile later writes before switching back.
7. Keep shared files on TrueNAS. Check independent recovery outside the NAS before moving critical state.

Track [worker access #4515](https://github.com/mitchross/talos-argocd-proxmox/issues/4515) and [single-node recovery #4492](https://github.com/mitchross/talos-argocd-proxmox/issues/4492) separately.
