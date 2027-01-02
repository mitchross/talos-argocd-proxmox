# Miroir deployment runbook

**Keep Longhorn online and default.** Use the official Talos 1.15.0 image and signed DRBD 9.3.5 extension.
The owner accepted [DRBD #171](../../../docs/domains/storage/miroir-drbd.md). Both copies can become inaccessible after a quorum change.
Stop writers if both copies report Outdated. Preserve both disks. Never force promotion.
Verify independent recovery before each production cutover. Keep [#4717](https://github.com/mitchross/talos-argocd-proxmox/pull/4717) experimental.

## Physical deployment on 2 January 2027 UTC

[PR #4721](https://github.com/mitchross/talos-argocd-proxmox/pull/4721) synced. The archived Piraeus CRDs and namespace were removed.
All seven worker steps completed individually. Both HPs reported 720 GiB thin pools. All three CSI registrations matched the node names.
[PR #4722](https://github.com/mitchross/talos-argocd-proxmox/pull/4722) passed the [120 handovers and recovery checks](../../../docs/domains/storage/miroir-bench.md#physical-results).
[PR #4723](https://github.com/mitchross/talos-argocd-proxmox/pull/4723) recovered the same RustFS object to a new replicated Miroir claim on Gen12.
Both HP clone readers and the independent restore matched both original hashes. The Gen12 backup uploaded 16,777,367 bytes and removed its temporary clone.
Continue with [physical failover and client activation](#6-target-gen12-storage-only). Sections 1–5 record earlier steps.
Never repeat disk initialization on an existing pool.

## 1. Verify the handover

The [original pilot](https://github.com/mitchross/talos-argocd-proxmox/tree/adf609e7c24baf99d447e8dc5b4e1772428bea79/infrastructure/storage/piraeus-datastore) used two disposable PVCs and one snapshot.
PRs #4716 and #4718 removed the claims, snapshot and pool definitions. Both empty HP pools were released.
The operator recreated CSI pods during #4719. [#4720](https://github.com/mitchross/talos-argocd-proxmox/pull/4720) removed the reconciler and webhook.
The four workers then reported no DRBD minors or 9810 listeners. Never replay the retired pool definitions.

Argo CD deploys the controller pair, monitoring, three groups, five non-default storage classes and one snapshot class.
The agent requires a positive Miroir label and rejects a Piraeus label. The initial handover had no tests. The current overlay adds only disposable test claims.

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
2. Confirm that all five storage classes and the snapshot class use `miroir.home-operations.com`. None should be default.
3. Verify the two disposable namespaces are unused before first sync. Check the reviewed order below.
4. Watch Gen13 and Dell during the 60-second holds. Gen13 writes `gen13.bin` and Dell writes `dell.bin`.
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
2. After the remount and CSI checks, wave 9 requests the upload. The mover runs as UID 1000 on an HP.
3. Require a successful Kopiur Snapshot, a Kopia snapshot ID and nonzero bytes. Verify Miroir staging and clone cleanup.
4. The read-only Job waits for success, a Kopia ID and size. Waves 10–12 restore that exact snapshot and fail if missing.
5. Require a separate Longhorn PVC on Dell and compare both original hashes. Failure or an empty claim stops the pilot.

```sh
kubectl -n miroir-canary get snapshots.kopiur.home-operations.com miroir-upload
kubectl -n miroir-canary get restores.kopiur.home-operations.com from-rustfs
python3 infrastructure/storage/miroir/check.py --rustfs
```

Wave 13 starts the disposable daily schedule with an immediate run. Verify a distinct scheduled upload and staging cleanup.
Retain the existing cold recovery results. Check the physical restore against independent hashes.
This proves file recovery only. Before any database migration, restore a disposable database and compare committed rows.

## 4. Benchmark and fault testing

Use [physical validation](../../../docs/domains/storage/miroir-bench.md#physical-validation) and the [health gates](../../../docs/domains/storage/miroir-health.md).
Wave 31 preloads the image. Waves 32–152 mount a different disposable claim, verify prior writes and extend the checksum ledger.
Wave 153 exits once with status 42 after syncing the ledger digest. The replacement Dell pod must remount and verify it.
Report this as a consumer failure. It does not prove storage node loss, fencing or network recovery.
Keep fio disabled. Never interrupt production networking or restart shared hosts to simulate failures.
After review, add the remaining wired clients one at a time. Prepare the NUC, TrueNAS and HP SFF with 06-4, 06-5 and 06-7. The GPU worker already completed preparation.
Review each 07-4 through 07-7 activation after checking the host.
Require all seven agents before unrestricted portability. Check actual voters again. Adding the NUC can change voter selection on new volumes.
Leave Longhorn default. Require the [migration gates](../../../docs/domains/storage/miroir-migration.md) and owner approval for each batch.

## 5. Check placement and replicated recovery

Keep all original Jobs and volumes. These checks add no production claims.
Confirm both HPs have spare capacity. Reserve two more GiB per HP and one temporary GiB on Gen12.
Check that the current snapshot exists on both HPs and the original RustFS upload has a nonempty Kopia ID.

1. Wave 154 uses the two restricted staging classes to clone the existing CSI snapshot on each HP.
   Each reader mounts its local claim read-only. The first consumer and claim must share a wave.
2. Wave 155 selects the original manual upload with `onMissingSnapshot: Fail`.
   Wave 156 restores to a fresh replicated Miroir claim on Gen12 and reads both files.
3. Wave 157 requests a new upload. A one-run mover selector targets Gen12 using the existing flexible staging class.
   The regular schedule stays unchanged. Wait for actual Kopiur success and temporary clone removal even if Argo shows Healthy.
4. Check both original hashes, each local replica, the restored PVC UID, the exact backup ID and the actual mover node.
   Use Loki when Kubernetes has already removed completed pods. Use the original Job time windows.

```sh
kubectl -n miroir-canary get jobs,pods,pvc -o wide
kubectl -n miroir-canary get snapshots.kopiur.home-operations.com miroir-gen12
kubectl -n miroir-canary get restores.kopiur.home-operations.com from-rustfs-replicated
python3 -B infrastructure/storage/miroir/check.py --loki https://loki.vanillax.me --replicated
```

Verify the Gen12 mover and clone independently from the Job and volume records while the upload runs.
The direct CSI checks exercise both restricted classes. The Kopiur check exercises mover placement with the flexible class.
Require a matching restricted class and mover together before relying on the split budget.
Preserve the results. Remove test claims only through separately approved cleanup.

## 6. Target Gen12 storage only

Use this drill only before production claims exist on Miroir.
Keep Gen12 powered on. A cordon blocks new scheduling while existing workloads and Longhorn continue running.
Do not drain, delete a pod manually, disconnect a cable, change disks or force a writer.
The first two disposable Jobs wait for an operator to remove their scheduling gates.
Argo CD can report Progressing until all six readers and writers finish.

1. Require a recent independent etcd backup. Check actual Longhorn health, kernel peers and active Miroir workloads.
   Require exactly the six disposable claims from sections 3–5, all idle, and no foreign DRBD resources.
   Check both HP copies, Dell quorum and the two independent restore results.
2. Prepare numbered templates as in section 2. Require an empty diff for phase 7.
   Inspect the dry run for `7-maintenance.yaml`. Only the Gen12 worker label may change.
3. Run `python3 -B scripts/miroir-rollout/release-probe.py preflight`.
   Cordon Gen12. Confirm the agent observed the cordon at `/run/miroir/cordoned`.
   Sync `7-maintenance.yaml`. The agent selector excludes Gen12. The group leaves the existing MiroirNode and volumes in place.
4. Require the Gen12 Miroir agent to exit and all Gen12 DRBD minors to close.
   Require Gen13 and Dell to report quorum with Gen12 disconnected. Confirm no unrelated workload restarted.
   Run `python3 -B scripts/miroir-rollout/release-probe.py survivor --release`.
   Record the successful Gen13 mount, both original hashes, the new synced 16 MiB digest and dirty block counts.
5. Restore phase 7 immediately, including on a failed test. Check the reverse diff first.
   Require fresh kernel reports, both copies current and no out-of-sync blocks.
   Restore scheduling only after agent and CSI readiness. Never uncordon a worker cordoned by another operator.
6. Run `python3 -B scripts/miroir-rollout/release-probe.py rejoin --release`.
   Verify that Gen12 reads all three digests. Keep the Longhorn and existing backup policies unchanged.
   This exercises loss of one physical storage participant. Power loss and unplanned host failure remain separate cases.

## 7. Activate diskless clients

Check the stock signed extension, patch diff and dry run before each step.
Require a single worker change. Never sync the final template directly.
Confirm no unexpected restart, Ready status and a clean diff after every step.

| Phase | Worker | Action |
| --- | --- | --- |
| 8, 9, 10 | NUC, TrueNAS worker, HP SFF respectively | Load DRBD and set the shutdown windows. The GPU worker completed phase 4. |
| 11, 12, 13, 14 | NUC, TrueNAS worker, GPU worker, HP SFF respectively | Select the diskless agent and verify the remote reader in that order. |

Check the 120s/60s shutdown settings and disabled DRBD helper. Require a matching CSI registration and three matching hashes on each reader.
Only the two HP minis may advertise the S3700 pool. Keep the NUC Longhorn disk intact.
Do not add the shed, control plane or management workstation. Confirm actual votes again for each new volume.
Retire the one-time Jobs in a reviewed cleanup before any future rebuild.
