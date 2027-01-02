# Miroir deployment runbook

**Stop before activating agents.** [DRBD #171](https://github.com/LINBIT/drbd/issues/171) covers the installed 9.3.5 module.
Read the [decision, hardware diagram and rollback plan](../../../docs/domains/storage/miroir-pilot.md).
The pilot contains only disposable data. Keep the production default, NUC, USB devices and existing PVCs unchanged.

## 1. Stage the driver

Argo CD tracks this directory as `infrastructure-miroir`. The root installs the chart with CRDs and a PodMonitor, rules and two dashboard ConfigMaps.
It creates no storage class, topology, claim or test. The agent requires a new node label that no worker currently has.

```sh
kubectl -n argocd get application infrastructure-miroir
kubectl get nodes -l node.vanillax.dev/miroir=enabled
kubectl -n miroir get deployment,daemonset,pods
kubectl -n miroir logs deploy/miroir-controller -c controller --tail=30
kubectl get miroirnodegroups,miroirnodes,miroirvolumes
kubectl get storageclass,volumesnapshotclass
```

Expect two healthy controller pods on different wired hosts, **zero desired agents**, no Miroir topology or volumes and only Longhorn marked default.
Stop on any mismatch. A running controller proves no data path.

## 2. Check before handing over disks

Run from the repository root. These queries do not change the cluster.

```sh
kubectl get nodes -l node.vanillax.dev/piraeus=pilot -o wide
kubectl -n piraeus-canary get pvc,volumesnapshot
kubectl -n piraeus-datastore exec deploy/linstor-controller -- linstor storage-pool list
kubectl -n piraeus-datastore exec deploy/linstor-controller -- linstor resource list
kubectl -n piraeus-datastore exec deploy/linstor-controller -- linstor snapshot list
kubectl -n piraeus-datastore get pods -o wide
kubectl -n longhorn-system get volumes.longhorn.io
```

For each HP, set `satellite` to its pod. Set `node` to the Kubernetes node name for each of the four workers.

```sh
kubectl -n piraeus-datastore exec "$satellite" -c linstor-satellite -- lsblk -o NAME,MODEL,WWN,SIZE,FSTYPE,MOUNTPOINTS
kubectl -n piraeus-datastore exec "$satellite" -c linstor-satellite -- pvs -o pv_name,vg_name,pv_free
kubectl -n piraeus-datastore exec "$satellite" -c linstor-satellite -- lvs -o lv_name,lv_attr,pool_lv
kubectl get --raw "/api/v1/nodes/$node/proxy/configz" | jq '.kubeletconfig | {shutdownGracePeriod, shutdownGracePeriodCriticalPods}'
```

| Worker | Required identity | Existing owner |
| --- | --- | --- |
| hp-elite-gen12 | `0x55cd2e404b7176ff` | `linstor_s3700/s3700` |
| hp-elite-gen13 | `0x55cd2e404b5fa42c` | `linstor_s3700/s3700` |

The live HP serial suffixes were `W7800JGN` and `Y1800JGN`, respectively. Each device reported 800166076416 bytes.
Both VGs had zero free extents. Each contained only the thin pool, two 1 GiB test volumes and the source snapshot.
The 2 January 01:26–01:29 UTC audit traced both PVCs and the snapshot to these LVs.
All four Jobs had completed. Neither claim had an attachment. All four diskful copies were current, secondary and unopened.
Dell voted for the original and the GPU worker voted for the restore. All four hosts still had DRBD resources and listeners.
Gen13's CSI registrar recovered after 19 failed port 9809 probes. Check for recurrence at handover.
The NUC reported WWN `0x50015178f3620d02`, serial suffix `18400HGN` and 400088457216 bytes.
It remains mounted for Longhorn. Scheduling was off with no scheduled replicas. Leave it alone.

### Owner review before destructive work

The first maintenance window covers only the pilot. Review phases 02–05, three separate host upgrades and the two named HP disks together.
The snapshot and claim policies delete their contents. Git preserves the configuration only.
Keep each release separate. Check the previous result live before starting the next step.
If any residual storage requires manual removal, stop and review the exact operation against that WWN and its current holders.
No step here authorizes deleting a Longhorn claim, changing the default, rebooting an unrelated worker or removing shared storage.

### Rehearse and release one phase per PR

Run `bash scripts/miroir-rollout/verify.sh` locally. It exercises the diffs in a temporary tree with example registry settings.
The [patches](../../../scripts/miroir-rollout) are inactive. Use `git apply --check` then `git apply` for **one** named patch on a fresh feature branch.
Review the diff. Use the repo verify procedure, merge through owner review and run verify-deploy before the next patch.
Omni changes require a separate reviewed template diff and rollout. Do not sync unrelated template drift.

1. **01-backup.** Use [PR #4715](https://github.com/mitchross/talos-argocd-proxmox/pull/4715) for this patch. Skip it if already merged.
   The protected RustFS store received a manual upload. Verify two scheduled [Omni backups](../../../docs/domains/storage/miroir-omni.md).
   Restore a copy on an isolated control plane. Verify etcd health and known object UIDs without connecting it to production workers or storage.
2. **Before 02**, require a factory image that retains each worker's extensions. Check its signing chain. Qualify [DRBD](../../../docs/domains/storage/miroir-drbd.md). Reconcile the inventory above against Talos disks, mounts and listeners.
   Confirm all four test Jobs finished. Require exactly `piraeus-canary/{source,restored}`, one `after-remount` snapshot, two unused LINSTOR resources and zero attachments.
   Match PV names to LV and DRBD names. Stop on any other resource, mount, signature, consumer, degraded copy or identity mismatch.
3. **02-claims.** Use [draft PR #4716](https://github.com/mitchross/talos-argocd-proxmox/pull/4716) only after both gates pass.
   Keep the canary namespace and CSI controllers while Argo prunes test resources. Verify PV, snapshot content, resource and test LV removal.
   This step destroys the disposable samples. Git restores configuration only. Preserve the shared canary base for Miroir.
4. **03-pools.** Review confirmed prunes of both satellite pool configurations. Check removal in LINSTOR and LVM separately.
   If the operator leaves a pool, stop here. Keep the satellites available for diagnosis. Never force finalizers.
5. **04-cluster.** Confirm pruning only the empty LinstorCluster. Wait for managed satellites, CSI registration, controllers and DRBD resources to disappear.
6. **05-operator.** Verify the remaining namespace is empty of workloads. Check webhooks, CRDs, CSI nodes and host listeners.
   The AppSet preserves resources when removing a path. Remove its Piraeus entry only after confirming cleanup.
   Archive the configuration in Git. Keep the canary directory until the Miroir base reference moves with it.
   Recheck DRBD status before the satellites exit. Then inspect `talosctl -n "$ip" read /proc/partitions` on all four hosts.
   Stop on major 147. Talos disk inventory omitted active minors on Gen13 and the GPU worker during the audit.
7. **Disk release.** Check both WWNs and serials again, including LVM metadata, holders and mounts. Check health and capacitor status.
   If residual pilot metadata remains, present the exact per-WWN release command and effect before execution. Never wipe by kernel device number.
   Require two empty HP drives before adding topology. Never import LINSTOR volumes.
8. **06 preparation.** Apply 06-1, 06-2 and 06-3 separately for Gen12, Gen13 and Dell. Check each group has one member.
   Verify the installation and wait for health after each. Leave 06-4 through 06-7 for later.
   The template's `siderolabs/drbd` entry follows the Talos release. It does not install the local test build.
   Block activation until the approved image digest and loaded module match the qualified release. Reject stock 9.3.5.
   Verify helper disabled, DRBD TCP, thin provisioning, loop support, 120s/60s shutdown windows and no foreign resources.
   Confirm no agent starts during preparation. Run `scripts/miroir-rollout/check-hosts.sh` with Bash and the approved module source version.
   Stop if any of the three workers fails.
9. **07 activation.** Apply 07-1, 07-2 and 07-3 separately. Each patch adds exactly one worker group's labels.
   Before each change, recheck the module, host port 9810 and ownership. After each, check agent logs, CSINode registration and node health.
   Require exactly three agents. Dell must be the only client. Keep the shed and control plane excluded.
10. Add `pilot` under root resources in a separate PR. **This authorizes the agent to initialize the two named WWNs.**
   Expect `vg-miroir-s3700/thinpool` and 720 GiB per HP. Verify actual capacity and metadata before writing.

```sh
omnictl get etcdbackupoverallstatus
omnictl get etcdbackupstatuses
omnictl get etcdbackups -l omni.sidero.dev/cluster=talos-prod-cluster-v2
kubectl get pv,volumesnapshotcontents,volumeattachments,csinodes
kubectl -n piraeus-datastore get linstorclusters,linstorsatelliteconfigurations
kubectl -n piraeus-datastore exec "$satellite" -c linstor-satellite -- drbdsetup status
talosctl -n "$ip" get disks -o yaml
talosctl -n "$ip" mounts
talosctl -n "$ip" netstat -l
```

Before disk release, recover configuration from the parent of the relevant patch. Reconcile the operator before pools and tests.
After release, never replay the old pool definitions against reused drives. Keep the Miroir namespace, CRDs and DRBD key while any volume remains.
Never enable the destructive uninstall hook. Stop writers and [restore separately](../../../docs/domains/storage/miroir-pilot.md#recover-one-volume) if necessary.

## 3. Mount and restore

1. Confirm three MiroirNodes and three CSINodes with the driver. Only the HPs may advertise `s3700`.
2. Confirm that all three storage classes and the snapshot class use `miroir.home-operations.com`. None should be default.
3. Add `canary` under root resources. Keep `upload.yaml` and `recovery.yaml` disabled.
4. Watch Gen13 and Dell during the 60-second holds. Gen13 runs the inherited `probe-gpu` fixture and writes `gpu.bin`.
5. Check the fresh CSI clone on Gen13. Run the read-only checker after the jobs finish.

```sh
kubectl -n miroir-canary get pods -o wide
kubectl -n miroir-canary get pvc,volumesnapshot
kubectl get miroirvolumes -o json | jq '.items[] | {name:.metadata.name, replicas:.spec.replicas, clients:.spec.clients, ready:.status.readyReplicas, nodes:.status.perNode}'
python3 infrastructure/storage/miroir/check.py
```

The initial populator permits an empty source only for bootstrap. An existing sample stops the writer.
Check `miroir_volume_diskless_primary` on the active client. Inspect the actual tie-breaker on each volume.
After detach, leave both copies idle and check them again before remounting. Never infer quorum from a completed Job.

### Prove independent recovery

1. Verify the `cluster-kopia` repository and namespace credentials. Check the source hashes outside the volume.
2. Enable `upload.yaml` in [canary/kustomization.yaml](canary/kustomization.yaml). The mover runs as UID 1000 on an HP.
3. Require a successful Kopiur Snapshot, a Kopia snapshot ID and nonzero bytes. Verify Miroir staging and clone cleanup.
4. Enable `recovery.yaml` only after that upload succeeds. It references the exact backup and fails on a missing snapshot.
5. Require a separate Longhorn PVC on Dell and compare both original hashes. Failure or an empty claim stops the pilot.

```sh
kubectl -n miroir-canary get snapshots.kopiur.home-operations.com miroir-upload
kubectl -n miroir-canary get restores.kopiur.home-operations.com from-rustfs
python3 infrastructure/storage/miroir/check.py --rustfs
```

Enable `schedule.yaml` after recovery. Require a distinct successful scheduled upload and staging cleanup.
Exercise `bash scripts/miroir-backup.sh` for independent cold recovery with synthetic Docker data.
This proves file recovery only. Before any database migration, restore a disposable database and compare committed rows.

## 4. Benchmark and fault testing

Use [physical validation](../../../docs/domains/storage/miroir-bench.md#physical-validation) and the [health gates](../../../docs/domains/storage/miroir-health.md).
Test only disposable claims. Never interrupt production networking or restart shared hosts to simulate failures.
After review, add the remaining wired clients one at a time. Pair each 06 preparation patch with its corresponding 07 activation.
Require all seven agents before unrestricted portability. Check actual voters again. Adding the NUC can change voter selection on new volumes.
Leave Longhorn default. Require the [migration gates](../../../docs/domains/storage/miroir-migration.md) and separate review for each move.
