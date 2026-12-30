# TrueNAS special-vdev stall runbook

When all NAS-backed apps time out together, check the TrueNAS metadata disks.
Use the checks first. The fixes can change dataset properties, move system files or permanently alter the pool.

[Check symptoms](#symptoms) · [Review prerequisites](#before-you-start) · [Roll back](#roll-back)

A special vdev is a set of SSDs in a ZFS pool that holds the pool's metadata, and
optionally small files. When those SSDs stall, every NFS metadata request waits for them.

## The NAS storage this covers

- BigTank is the pool of HGST 10 TB HDD mirrors.
- The `truenas-nfs` StorageClass (`csi.truenas.io`) mounts with
  `hard,nfsvers=4.1,tcp,rsize=1048576,wsize=1048576,noatime,nconnect=16`.
- Check each child dataset separately. The [StorageClass](https://github.com/mitchross/talos-argocd-proxmox/blob/main/infrastructure/storage/truenas-csi/storageclass.yaml) requests `sync=standard`.
  Older datasets can have `sync=disabled`.
- ARC, the ZFS RAM cache, has no size cap. A low idle ARC reading (about 5 GiB on a
  377 GiB box) is normal.

## Rules that prevent the stall

1. Keep the TrueNAS System Dataset on `boot-pool`, never on a data pool. If `.system` is
   on a data pool, a slow pool blocks `middlewared`, the TrueNAS API service. The API then
   goes up and down, the CSI driver reconnects again and again, and the box looks dead.
   Check with `midclt call systemdataset.config`. The `pool` field must be `boot-pool`.
2. Do not set `special_small_blocks` on datasets that write many small files, such as
   radar tiles or NVR clips. The property sends file data to the metadata vdev, and that
   vdev stalls under small-file writes. Check with
   `zfs get -r special_small_blocks <pool>/k8s`. Expect `0`.
3. Do not build a special vdev from consumer SSDs that have no DRAM or no power-loss
   protection (PLP). Under load they stall, and ZFS records `class=delay` events of up to
   about 55 s. A 3-way mirror does not help, because it adds redundancy, not sync-write
   speed. Use enterprise PLP SSDs, or use no special vdev.

## Symptoms

- App requests time out after about 55 s. Endpoints that answer from memory, such as
  `/healthz`, stay healthy.
- The `middlewared` API on port 443 goes up and down.
- New NFS mounts time out, and existing `hard` mounts hang.

## Before you start

Run the diagnostic commands on the NAS. They only read.

```bash
zpool events BigTank | grep delay               # correlate event times with the stall
zfs get -r special_small_blocks BigTank/k8s      # expect 0 everywhere
zpool iostat -vl BigTank 5                        # special-vdev latency (µs healthy)
midclt call systemdataset.config                  # System Dataset pool placement
```

Compare the event times with request failures. Stop `zpool iostat` with Ctrl+C after several samples.
A past event alone cannot identify the current fault.

!!! warning "Confirm the change with the storage owner"
    Record current values and inheritance. Confirm a usable backup and the exact pool and dataset names.
    If `zpool status BigTank` shows no `special` section, skip the special-device changes.

## Fix 1: stop sending file data to the special vdev

```bash
zfs set special_small_blocks=0 BigTank/k8s
zfs set special_small_blocks=0 BigTank/k8s/frigate
zfs set special_small_blocks=0 BigTank/k8s/kiwix
zfs get -r special_small_blocks BigTank/k8s
```

Expect the last command to list only values of `0`.

## Fix 2: move the System Dataset to the boot pool

```bash
midclt call systemdataset.config
midclt call systemdataset.update '{"pool":"boot-pool"}'
```

Expect `boot-pool` in the `pool` field when you run the first command again.

## Fix 3: remove a special mirror that stalls

!!! danger "Removing a mirror permanently changes the pool"
    Stop during a stall, on a degraded pool or if any top-level data vdev uses RAIDZ.
    Confirm the exact special mirror, available space, sector sizes and device removal support.
    Check the [OpenZFS removal requirements](https://openzfs.github.io/openzfs-docs/man/8/zpool-remove.8.html) for the installed release.
    Get separate approval for removal. Unplugging a special device can destroy the pool.

Run `zpool status -v BigTank`. Confirm all members are online. Record the layout and verify the backup independently.
Arrange any workload pause through a reviewed Git change. Wait for demand to fall before proceeding.

Run `zpool remove BigTank <special-mirror-id>` only for the approved top-level mirror listed under `special`.
Monitor `zpool status BigTank` until removal finishes. Check for errors and test reads before resuming workloads.

## Roll back

Restore the recorded property values and inheritance for fix 1. Restore the previous system dataset location for fix 2 if safe.
A completed removal has no simple rollback. Revert any temporary workload changes through Git.
Verify that NFS mounts work and app requests complete.

## Related

- [Storage architecture](storage-architecture.md)
- [NAS performance and RAM](nas-performance.md)
- [Disaster recovery](disaster-recovery.md)
