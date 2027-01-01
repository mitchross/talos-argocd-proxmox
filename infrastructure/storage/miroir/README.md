# Miroir pilot runbook

**Stop before activating agents.** [DRBD #171](https://github.com/LINBIT/drbd/issues/171) covers the installed 9.3.5 module.
Read the [decision, hardware diagram and rollback plan](../../../docs/domains/storage/miroir-pilot.md).
The pilot contains only disposable data. Keep the production default, NUC, USB devices and existing PVCs unchanged.

## 1. Stage the driver

Argo CD tracks this directory as `infrastructure-miroir`. The root installs the chart with CRDs and a PodMonitor.
It creates no storage class, topology, claim or test. The agent requires a new node label that no worker currently has.

```sh
kubectl -n argocd get application infrastructure-miroir
kubectl get nodes -l node.vanillax.dev/miroir=pilot
kubectl -n miroir get deployment,daemonset,pods
kubectl -n miroir logs deploy/miroir-controller -c controller --tail=30
kubectl get miroirnodegroups,miroirnodes,miroirvolumes
kubectl get storageclass,volumesnapshotclass
```

Expect a healthy controller, **zero desired agents**, no Miroir topology or volumes and only Longhorn marked default.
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

1. Reject any unexpected owner, partition, mount, holder, model or WWN. Check SMART, capacitor health and long self-tests.
2. Require a corrected DRBD build and test it outside production. Verify graceful shutdown on all four workers.
3. Get explicit approval for handover. Record each affected object and device. Preserve the [canary base](../piraeus-datastore/canary/) in Git.
4. Use separate reviewed steps to retire the Piraeus test, detach resources, stop its agents and release the disks.
5. Verify that no Piraeus manager, DRBD resource or listener on TCP 9810 remains on the four hosts.
6. Verify the approved `vg-miroir-s3700/thinpool` on the correct WWN on each HP. Do not rename or import LINSTOR volumes.
7. Through reviewed Omni configuration, label only the two HPs, Dell Ultra and GPU worker `node.vanillax.dev/miroir=pilot`.
8. Verify the four hostnames against [topology.yaml](pilot/topology.yaml). Confirm four Ready agents before adding `pilot` under root resources.

Keep these stages separate. Check Argo CD, events and live state after each merge.
Removing a node group can leave generated MiroirNodes behind. Check them before any role change.

## 3. Mount and restore

1. Confirm exactly four MiroirNodes. Only the HPs may advertise `s3700`. Check the driver on all four CSINodes.
2. Confirm that both pilot classes use `miroir.home-operations.com`. Neither should be default.
3. Add `canary` under root resources. Keep `upload.yaml` and `recovery.yaml` disabled.
4. Watch the GPU and Dell mounts during the 60-second holds. Record the primary node and client membership.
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
2. Enable `upload.yaml` in [canary/kustomization.yaml](canary/kustomization.yaml). The mover runs as UID 1000 on Gen12.
3. Require a successful Kopiur Snapshot, a Kopia snapshot ID and nonzero bytes. Verify Miroir staging and clone cleanup.
4. Enable `recovery.yaml` only after that upload succeeds. It references the exact backup and fails on a missing snapshot.
5. Require a separate Longhorn PVC on Dell and compare both original hashes. Failure or an empty claim stops the pilot.

```sh
kubectl -n miroir-canary get snapshots.kopiur.home-operations.com miroir-upload
kubectl -n miroir-canary get restores.kopiur.home-operations.com from-rustfs
python3 infrastructure/storage/miroir/check.py --rustfs
```

This proves file recovery only. Before any database migration, restore a disposable database and compare committed rows.

## 4. Compare equivalent workloads

Enable `bench` separately after recovery passes. It uses two fresh 1 GiB volumes with two replicas each.
Four serial Jobs alternate driver order between Gen12 and the GPU. Each runs [one profile](bench/pilot.fio) three times.
Save each Job's logs before cleanup. Report the median of the three runs and the range.

- Compare 512 MiB sequential writes and reads at 1 MiB, direct I/O, queue depth eight. Use `bw_bytes`.
- Compare 30 seconds of random 4 KiB writes, queue depth one, with an fsync per write. Use the sync latency p99 in nanoseconds.
- Record PVC creation, pod scheduling and container start times. Separate first provisioning, pull time and remount latency.
- Record actual Longhorn replica disks and node links. Gen12 is local only for Miroir. The comparison includes hardware differences.

Measure matched 15-minute quiet windows before and after the jobs. Run the same queries on each side.
Record background work, volume counts and host CPU. Container metrics omit some kernel DRBD work.
Use a separate quiet lab if production traffic prevents a fair idle comparison.

```promql
sum by (namespace) (rate(container_cpu_usage_seconds_total{namespace=~"longhorn-system|miroir",container!="",container!="POD",image!=""}[15m]))
sum by (namespace) (avg_over_time(container_memory_working_set_bytes{namespace=~"longhorn-system|miroir",container!="",container!="POD",image!=""}[15m])) / 1024 / 1024
```

## 5. Fault tests require separate approval

Use an isolated disposable writer with numbered, fsynced records. Save acknowledged sequence numbers outside the cluster.
Obtain an approved failure window and an independent way to fence the old writer. Stop without either.

| Exercise one failure at a time | Required evidence |
| --- | --- |
| Planned handoff, then separate compute loss | Record last acknowledgement and first successful write on the replacement. Confirm a single primary before resuming. |
| Lose the vote only | Both HPs stay current. Record quorum on each. Confirm no client gained a vote. |
| Lose one HP | The other HP needs the vote and current data. Record degraded writes, then reconnect and time resync. |
| Lose majority | Require failed writes on the minority. Check filesystem errors and restage before accepting new writes. |

Observe `miroir_volume_quorum`, `miroir_volume_out_of_sync_bytes`, `miroir_volume_resync_ratio` and `miroir_volume_needs_restage` per node.
Require fresh samples, zero remaining bytes, both copies connected and current, and all acknowledged records present.
Missing samples are inconclusive. Stop on a stale copy, split brain or a second writer. Never force promotion.

Keep all tests opt-in. Removing a test from Git can prune claims and snapshots. Obtain deletion approval before cleanup.
