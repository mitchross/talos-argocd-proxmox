# Piraeus pilot

Longhorn stays the default. Keep all existing PVCs, Kopiur policies, the NUC and USB devices unchanged.
Track the evidence in [#4515](https://github.com/mitchross/talos-argocd-proxmox/issues/4515) and [#4492](https://github.com/mitchross/talos-argocd-proxmox/issues/4492).

| Worker | Pilot role |
| --- | --- |
| HP Elite Gen12 and Gen13 | One 800 GB S3700 each, one synchronous copy per host |
| GPU worker and Dell Ultra | Diskless clients and candidates for a separate quorum vote |

## 1. Load DRBD and check the operator

Argo CD includes `pilot/` for the two HP pools and the opt-in storage and snapshot classes.
The `canary/` test creates two disposable 1 GiB claims and one snapshot in `piraeus-canary`.
The operator waits for the pilot label. Argo CD does not sync Omni.

1. After merge, preview the production template against live Omni. Stop if the diff includes changes beyond four worker labels and module patches.
2. Schedule the approved Omni sync. Watch for pending reboots. Check node and Longhorn health before any restart.
3. Verify the four labels. Check the DRBD extension, loaded modules and disabled usermode helper on each worker.
4. Check the webhook certificate, controller, four satellites and CSI node pods. Retry the Argo sync if retries expired before labeling.
5. Require four online satellites and four Ready CSI node pods. Check that the restart counts stay stable.
6. Require a Synced and Healthy Argo application. Confirm each satellite mounts only the ConfigMap at `/etc/lvm`.

```sh
kubectl get nodes -l node.vanillax.dev/piraeus=pilot
talosctl -n "$node" get extensions | grep drbd
talosctl -n "$node" read /proc/modules | grep -E '^(drbd|drbd_transport_tcp|dm_thin_pool) '
talosctl -n "$node" read /sys/module/drbd/parameters/usermode_helper
kubectl -n argocd get application infrastructure-piraeus-datastore
kubectl -n piraeus-datastore get certificate,pods -o wide
kubectl -n piraeus-datastore get daemonset linstor-csi-node
kubectl -n piraeus-datastore exec deploy/linstor-controller -- linstor node list
```

## 2. Verify the two pools

**LINSTOR can initialize the two disks in `pilot/pools.yaml`.** Verify both devices before enabling this application on a fresh cluster.
On a rebuild, preserve the existing `linstor_s3700/s3700` thin pool. LINSTOR can [register an existing pool](https://piraeus.io/docs/stable/reference/linstorsatelliteconfiguration/#specstoragepools) without wiping it.
Stop if the expected pool is missing or the WWN differs.

1. Match hostname, serial suffix and capacity against the [disk map](../../../docs/domains/storage/disk-map.md). Check SMART and compare WWNs with `pilot/pools.yaml`.
2. Check each by-id path inside its satellite. Expect the `linstor_s3700/s3700` thin pool after initialization.
3. For a replacement, exclude boot, mounted, claimed and Longhorn devices. Check holders and volume groups. Obtain explicit approval before wiping any disk.
4. Confirm one healthy `s3700` thin pool with free space on each HP. Require diskless pools only on the GPU and Dell.
5. Confirm `longhorn` remains the only default. Check the snapshot controller and both opt-in `piraeus-pilot` classes.

```sh
kubectl -n piraeus-datastore exec deploy/linstor-controller -- linstor storage-pool list
kubectl get storageclass,volumesnapshotclass
kubectl -n piraeus-datastore get csistoragecapacities \
  -o 'custom-columns=CLASS:.storageClassName,NODE:.nodeTopology.matchLabels.kubernetes\.io/hostname,CAPACITY:.capacity'
```

## 3. Prove remote access and snapshot restore

Check that CSI reports capacity on all four workers. The initial report can show zero while LINSTOR creates the pools.
Each worker reports the same shared capacity. Do not add the four values.
Run once per fresh set of claims. Remove the canary through Git with cleanup approval before changing the script or repeating the run.
Argo waves serialize clean Job exits. Each claim shares its first consumer's wave for delayed binding.

| Wave | Expected evidence |
| --- | --- |
| 4 | GPU writes and syncs 8 MiB on a disposable 1 GiB RWO volume. |
| 5 | Dell verifies the GPU checksum on the same PVC and adds another synced sample. |
| 6 | Gen12 verifies both samples locally. |
| 7 | CSI snapshots the unmounted source. Check `readyToUse`. |
| 8 | Gen13 reads a new PVC restored from the snapshot. Match both hashes against the original logs. |

```sh
kubectl -n piraeus-canary get jobs,pods,pvc,volumesnapshots -o wide
kubectl -n piraeus-canary logs job/probe-gpu
kubectl -n piraeus-canary logs job/probe-dell
kubectl -n piraeus-canary logs job/probe-gen12
kubectl -n piraeus-canary logs job/probe-restore
kubectl -n piraeus-datastore exec deploy/linstor-controller -- linstor resource list-volumes
```

Each remote writer holds its mount for 60 seconds after syncing. Watch attachments during the run. Record pod placement, attach times, diskless clients and two UpToDate HP copies.
Verify DRBD protocol C, majority quorum and an independent third vote per volume. Stop on any mismatch.

## Before moving workloads

- A local snapshot proves only the CSI restore path. Test Kopiur to RustFS and an isolated restore on a different worker.
  Use LINSTOR staging and a pilot-eligible mover. The existing clone selector intersects this pilot only on the GPU worker.
- Measure local and remote throughput and p99 sync latency. Check thin-pool data and metadata headroom.
- Get separate approval for failure tests. Verify fencing and recovery before enabling automatic failover.
  Two storage hosts cannot rebuild a lost copy elsewhere. Keep the NUC on Longhorn pending evacuation and a third tested SSD.

## Rollback

Before pools exist, revert the app through Git. Review pruning and remove Omni settings only after Piraeus exits.
After activation, preserve the operator and pools until all consumers, snapshots and volumes are accounted for.
With cleanup approval, remove the canary first. Its classes delete disposable data on claim and snapshot removal.
Confirm detach and cleanup before retiring classes or pools. Never wipe a pool as a rollback step.

[Upstream Talos setup](https://piraeus.io/docs/stable/how-to/talos/) · [Pool configuration](https://piraeus.io/docs/stable/reference/linstorsatelliteconfiguration/)
