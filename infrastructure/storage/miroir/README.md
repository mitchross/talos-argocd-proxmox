# Miroir deployment runbook

**Keep Longhorn online and default.** Use the official Talos 1.15.0 image and signed DRBD 9.3.5 extension.
The owner accepted [DRBD #171](../../../docs/domains/storage/miroir-drbd.md). Both copies can become inaccessible after a quorum change.
Stop writers if both copies report Outdated. Preserve both disks. Never force promotion.
Verify independent recovery before each production cutover. Keep [#4717](https://github.com/mitchross/talos-argocd-proxmox/pull/4717) experimental.

## 1. Verify the handover

The [original pilot](https://github.com/mitchross/talos-argocd-proxmox/tree/adf609e7c24baf99d447e8dc5b4e1772428bea79/infrastructure/storage/piraeus-datastore) used two disposable PVCs and one snapshot.
PRs #4716 and #4718 removed the claims, snapshot and pool definitions. Both empty HP pools were released.
The operator recreated CSI pods during #4719. [#4720](https://github.com/mitchross/talos-argocd-proxmox/pull/4720) removed the reconciler and webhook.
The four workers then reported no DRBD minors or 9810 listeners. Never replay the retired pool definitions.

Argo CD deploys the controller pair, monitoring, three groups, three non-default storage classes and one snapshot class.
The agent requires a positive Miroir label and rejects a Piraeus label. No test or production claim starts automatically.

```sh
kubectl -n argocd get applications | grep -E 'miroir|piraeus'
kubectl -n miroir get deployment,daemonset,pods -o wide
kubectl -n miroir logs deploy/miroir-controller -c controller --tail=30
kubectl get nodes -L node.vanillax.dev/piraeus,node.vanillax.dev/miroir
kubectl get miroirnodegroups,miroirnodes,miroirvolumes
kubectl get storageclass,volumesnapshotclass,csidriver,csinodes
kubectl -n longhorn-system get volumes.longhorn.io
python3 -B scripts/miroir-omni/verify.py
```

Require two healthy controllers on separate workers, zero desired agents and no Miroir volumes.
Check the old Application is absent. The AppSet preserves resources on deletion.
Compare retained Piraeus CRDs, internal records and the namespace backup with the encrypted archive.
Require zero LINSTOR resources, volume definitions, workload volumes, snapshots, attachments and driver registrations.
After explicit cleanup approval, remove only reviewed leftovers. Stop on new objects or changed ownership.
Preserve the shared snapshot controller. Verify Longhorn and [Omni backups](../../../docs/domains/storage/miroir-omni.md).

## 2. Activate one worker at a time

**Do not sync the final template in one operation.** Argo CD does not roll out Omni settings.
Use the merged revision. Prepare numbered copies in private memory. Use the protected registry file only on the management host.

```bash
bash scripts/miroir-rollout/verify.sh
bash scripts/miroir-rollout/check-hosts.sh
work=$(mktemp -d /dev/shm/miroir.XXXXXXXX)
phases=$work/phases
bash scripts/miroir-rollout/prepare.sh "$phases"
install -m 600 "$registry_patch" "$phases/patches/docker-hub-auth.yaml"
omnictl cluster template diff -f "$phases/0.yaml"
```

Require an empty phase 0 diff. Set `step` to the next number only after checking the previous result.
Stop on unrelated changes or any need to disrupt shared workloads. Review shutdown changes separately from storage activation.

| Phase | Worker | Effect |
| --- | --- | --- |
| 1, 2, 3, 4 | Gen12, Gen13, Dell, GPU worker respectively | Remove the old label. Keep modules and set kubelet shutdown windows to 120s and 60s. No agents. |
| 5 | hp-elite-gen12 | Enable the first agent. Initialize only WWN `0x55cd2e404b7176ff`, serial ending `W7800JGN`. |
| 6 | hp-elite-gen13 | Enable the second agent. Initialize only WWN `0x55cd2e404b5fa42c`, serial ending `Y1800JGN`. |
| 7 | mini-pc-dell-ultra-worker | Enable a diskless client and independent voter. No raw disk. |

Before each activation, check Talos disks, mounts, holders, LVM ownership, DRBD minors and listeners.
Verify each HP SATA device has 800166076416 bytes, the exact identity, no signatures and no users.
Check current disk health. Gen13 had one historical reallocation and one erase failure.
Require owner approval for both initializations. The label allows Miroir to write the configured disk immediately.
Keep the NUC's 400 GB S3700 mounted for Longhorn.

```sh
talosctl -n "$ip" get disks -o yaml
talosctl -n "$ip" mounts
talosctl -n "$ip" read /proc/partitions
talosctl -n "$ip" netstat -l
omnictl cluster template validate -f "$phases/$step.yaml"
omnictl cluster template diff -f "$phases/$step.yaml"
omnictl cluster template sync --dry-run -f "$phases/$step.yaml"
```

Run `omnictl cluster template sync -f "$phases/$step.yaml"` for that worker after review.
Check an empty diff, Ready status, effective labels, kubelet configuration, events, CSI registration and Longhorn health after each change.
Verify the signed module, disabled helper, TCP transport and thin pool support. Stop if any old label persists.

```sh
kubectl get --raw "/api/v1/nodes/$node/proxy/configz" | jq '.kubeletconfig | {shutdownGracePeriod, shutdownGracePeriodCriticalPods}'
kubectl get csinode "$node" -o json | jq '.spec.drivers[].name'
kubectl -n miroir get pods -o wide
kubectl get miroirnodes -o yaml
```

Inspect agent logs. Verify the 9810 listener belongs to the new agent. Allow replication ports starting at 7000.
Verify each HP's `vg-miroir-s3700/thinpool`, requested 720 GiB, free data and metadata before writing.
Remove the private phase copies after use. Keep the namespace, CRDs, key and agent labels while volumes exist.
For rollback before activation, review the previous phase diff. After initialization, preserve the pools.
Use [volume recovery](../../../docs/domains/storage/miroir-pilot.md#recover-one-volume) for data. Never enable the uninstall hook.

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
Retain the existing cold recovery results. Check the physical restore against independent hashes.
This proves file recovery only. Before any database migration, restore a disposable database and compare committed rows.

## 4. Benchmark and fault testing

Use [physical validation](../../../docs/domains/storage/miroir-bench.md#physical-validation) and the [health gates](../../../docs/domains/storage/miroir-health.md).
Test only disposable claims. Never interrupt production networking or restart shared hosts to simulate failures.
After review, add the remaining wired clients one at a time. Prepare the NUC, TrueNAS and HP SFF with 06-4, 06-5 and 06-7. The GPU worker already completed preparation.
Review each 07-4 through 07-7 activation after checking the host.
Require all seven agents before unrestricted portability. Check actual voters again. Adding the NUC can change voter selection on new volumes.
Leave Longhorn default. Require the [migration gates](../../../docs/domains/storage/miroir-migration.md) and owner approval for each batch.
