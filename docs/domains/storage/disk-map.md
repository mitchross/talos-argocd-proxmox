# Disk map: which disk holds what

Which drive holds a Longhorn replica? Start with the node that stores it.
A virtual machine adds a layer between Talos and the drive.

![A Longhorn replica sits on a Talos mount backed by a VM disk and a Proxmox storage pool.](../../assets/figures/vm-disk.svg)
![On bare metal, the Talos mount uses the local drive without a VM or a Proxmox storage pool.](../../assets/figures/local-disk.svg)

[Disk inventory](https://homelab.vanillax.me/#inventory/disks) · [Choose a disk](#where-should-new-data-go) · [Check the live layout](#check-the-live-layout) · [Find a Proxmox host](#proxmox-hosts)

Use the [live layout checks](#check-the-live-layout) before you move a replica. Disk tags and scheduling can change independently. The [device inventory](https://homelab.vanillax.me/#inventory)
lists the machines and their RAM. The [full inventory](../../inventory/2026-10-15-full-inventory.md)
has dated capacities and health observations.

## How the layers fit

Use the tables to follow one replica through these layers.

- A Proxmox storage is a named pool of space on one host drive. You create it by hand on
  the host, once. Omni, the tool that creates the Talos VMs, only selects it by name
  (`storage_selector` in `omni/machine-classes/`). See
  [rebuild prerequisites](#rebuild-prerequisites).
- VM disks come from `additional_disks` in the machine class. Omni creates them when it
  creates the VM. A change to the class does not add a disk to a running VM.
- Talos mounts come from `UserVolumeConfig` patches in
  `omni/cluster-template/cluster-template-prod-v2.yaml`. Each patch selects its disk by
  exact size, so every data disk on a node has a different size.
- Longhorn disks register from the `node.longhorn.io/default-disks-config` annotation in
  the same template. Longhorn reads that annotation **once**, when the node first joins.
  On an existing node, also add the disk to the Longhorn node object (see
  [adding a disk](#adding-a-disk-to-a-running-node)).
- Bare-metal workers have no Proxmox layers. Talos runs directly on the drive.

Consumer SSDs wear out from writes. Enterprise SSDs with power-loss protection (PLP)
survive far more writes. The tables mark the class of each drive, so you can put heavy
writers on the right one.

## Rule: no disk tag with only one disk

Every Longhorn disk tag that a StorageClass selects must sit on at least two disks on two
different nodes. With only one disk, Longhorn has nowhere to move a copy, so a drain of
that node waits until someone adds the tag by hand.

On 1 January 2027, only `ssd-flash` on the GPU worker accepted new `flash` replicas.
Both `asus-nuc-ssd` and `truenas-ssd` had scheduling disabled.
Do not assume two eligible disks from tags. Check live scheduling before provisioning.
Both `longhorn-kopiur-staging-local` and `longhorn-scratch` select `clone-ok` on `ssd-flash` and `hp-sff-ssd2`. Per-disk tags such as `gpu-bulk`
name one disk on purpose. Only the scratch `storage-bench` classes select them.

When you add a tag to a live disk, also add it to that node's `default-disks-config` in the
Omni cluster template. Longhorn reads the annotation only when a node first registers, so
a replaced node gets only the tags written there.

## Proxmox hosts

### Threadripper `.14`, GPU worker (VM 100)

| Physical drive | Class | Proxmox storage | VM disk | Talos mount | Longhorn disk | Holds |
|---|---|---|---|---|---|---|
| PNY CS900 1 TB (`sda`) | consumer SATA | host root + `tr-sda-vmstore` (thick LVM) | `scsi4` 800 GiB | `/var/mnt/longhorn-gpu-bulk` | `gpu-bulk` (tag `gpu-bulk`) | ordinary app volumes for GPU-node pods (photon, project-nomad, small databases) |
| 2× HPE MK000480GWCEV 480 GB (`sdb`+`sdc`, mdadm mirror) | **enterprise, PLP** | `ssd-ent` (thick LVM) | `scsi3` 440 GiB | `/var/mnt/longhorn-ssd-flash` | `ssd-flash` (tags `flash`, `clone-ok`) | heavy writers (`longhorn-flash` class: radar-ng, product-bench) and **every kopiur backup clone** |
| EDILOCA EN605 512 GB (`nvme0`) | consumer NVMe | `nvme0-vmstore` (thin) | `scsi0` 16 GiB + `scsi1` 434 GiB | Talos boot + `EPHEMERAL` (`/var`) | `talos-ephemeral` (scheduling **off**) | container images, logs, `emptyDir` |
| EDILOCA EN605 512 GB (`nvme1`) | consumer NVMe | `nvme1-vmstore` (thin) | `scsi2` 450 GiB | `/var/mnt/ai-model-cache` | — | vLLM model cache (`ai-model-cache-local` PV) |

### HP SFF `.21`, control plane (VM 101) + worker

| Physical drive | Class | Proxmox storage | VM disk | Talos mount | Longhorn disk | Holds |
|---|---|---|---|---|---|---|
| Intel DC S3610 400 GB (serial `BTHC650308T8400VGN`) | **enterprise, PLP** | `hp-sff-cp-vmstore` (VG `hp-sff-cp`, thick LVM) | `scsi0` 100 GiB (control plane) | `STATE` + `ETCD` (`/var/lib/etcd`) + `EPHEMERAL` | — | **etcd only.** Never add Longhorn here: it is the only control plane. |
| PNY CS900 1 TB (serial `…01C1`) | consumer SATA | host root + `hp-prodesk-vmstore` (thick LVM) | 128 GiB + 690 GiB (worker) | `/var` + `/var/mnt/longhorn-hp-sff-ssd` | `hp-sff-ssd` (node tag `wired-storage`) | ordinary volumes, second copies |
| PNY CS900 1 TB (serial `…01C5`) | consumer SATA | `hp-sff-ssd2-vmstore` (VG `hp-sff-ssd2`, thick LVM) | 920 GiB (worker) | `/var/mnt/longhorn-hp-sff-ssd2` | `hp-sff-ssd2` (tags `hp-sff-ssd2`, `clone-ok`; `wired-storage`) | ordinary volumes, second copies, backup clones |

The `sdX` letters on this host change when a drive is added. Identify drives by their `/dev/disk/by-id/` serials, not by `sdX`.

### HP Micro `.20`, shed worker (Wi-Fi link)

| Physical drive | Class | Proxmox storage | VM disk | Talos mount | Longhorn disk | Holds |
|---|---|---|---|---|---|---|
| SK hynix BC501 256 GB (`nvme0`) | consumer NVMe | host root + `local-lvm` | 128 GiB | `/var` | — | Talos system |

The PNY CS900 1 TB (serial `…01C6`) moved from the shed to Gen12. It is now uninstalled and listed in the parts bin.
It held no replicas. Longhorn still lists `hp-micro-ssd`, which is not ready and has scheduling off.
Proxmox still lists `hp-ssd-vmstore`, which is inactive. The `hp-micro-worker` machine class still
requests an 850 GiB disk on `hp-ssd-vmstore`. Remove that request before you recreate this VM.

## Bare-metal workers (no Proxmox)

These mini PCs boot from the network into Omni through
[booter](https://github.com/mitchross/talos-argocd-proxmox/blob/main/omni/pi-services/booter/README.md),
which runs on the Raspberry Pi. Talos installs on the NVMe drive that the template selects
with `install.diskSelector` on `disk.serial`. `hp-elite-gen13` and
`mini-pc-dell-ultra-worker` also have a Longhorn disk. Gen12 has no Longhorn disk.

Each HP Mini reserves one 800 GB SATA SSD for [Miroir](miroir-pilot.md).
The [Piraeus pilot](../../inventory/index.md#piraeus-pilot) released both drives on 2 January 2027 UTC.
Check actual thin pool allocation after activation. Dell supplies a diskless vote during initial validation.

| Node | Physical drive | Class | Talos mount | Longhorn disk | Holds |
|---|---|---|---|---|---|
| `mini-pc-dell-ultra-worker` (Dell Pro Micro) | KIOXIA BG7 256 GB NVMe (serial `3GTCT3A8Z438`) | consumer NVMe | system + `/var` | — | Talos system, images, logs, `emptyDir` |
| `mini-pc-dell-ultra-worker` | APPLE SSD SM0256 256 GB SATA (no serial; matched by model) | consumer SATA | `/var/mnt/longhorn-dell-ultra-ssd` | `dell-ultra-ssd` (`wired-storage`) | ordinary volumes |
| `hp-elite-gen12` (HP Elite Mini 800 G9) | Samsung MZVL2256 256 GB NVMe (serial `S63XNA0TC92107`) | consumer NVMe | system + `/var` | — | Talos system, images, logs, `emptyDir` |
| `hp-elite-gen12` | Intel DC S3700 800 GB SATA (serial `…W7800JGN`), 2.5" bay | **enterprise, PLP** | — | — | Reserved for Miroir, whole disk for the `s3700` LVM thin pool. |
| `asus-nuc-gen13` (ASUS NUC 13 Pro) | Kingston OM8TAP4512K1-A00, 512 GB M.2 2280 NVMe (477 GiB), serial `50026B73848B87DD` | — | system + `/var` | — | Talos only |
| same | Intel DC S3700 400 GB SATA (**enterprise, PLP**), serial `BTTV32010018400HGN`, 2.5" bottom-cover bay | — | `/var/mnt/longhorn-asus-nuc-ssd` | `asus-nuc-ssd` (tags `flash`, `asus-nuc-ssd`; `wired-storage`) | Mounted. Scheduling disabled with zero scheduled replicas on 1 January 2027. Keep it outside the [Miroir data pools](miroir-pilot.md). |
| `hp-elite-gen13` (HP Elite Mini 600 G9) | WD SN530 256 GB NVMe (serial `22245M458316`) | consumer NVMe | system + `/var` | — | Talos system, images, logs, `emptyDir` |
| `hp-elite-gen13` | Intel 660p 512 GB NVMe (serial `BTNH9154019K512A`) | consumer **QLC**, past its rated writes | `/var/mnt/longhorn-hp-elite-nvme` | `hp-elite-nvme` (scheduling **off**, no disk tags, node tag `wired-storage`) | nothing new: the worn drive is retired from scheduling. The disk entry stays so Longhorn keeps the path. **Replace this drive first.** |
| `hp-elite-gen13` | Intel DC S3700 800 GB SATA (serial `…Y1800JGN`), 2.5" bay | **enterprise, PLP** | — | — | Reserved for Miroir, whole disk for the `s3700` LVM thin pool. |

## TrueNAS VM worker (`truenas-worker-01`)

The VM `talosnas1` runs on the NAS. Both of its disks are volumes on the `vm-ssd` pool, a mirror of two consumer SATA SSDs.

| Physical drive | Class | TrueNAS volume | VM disk | Talos mount | Longhorn disk | Holds |
|---|---|---|---|---|---|---|
| `vm-ssd` mirror: Samsung 850 EVO 500 GB + P3-512 (both consumer, no PLP) | consumer | `vm-ssd/talosnas1-system` 60 GiB | `vda` | system + `/var` | `talos-ephemeral` (scheduling **off**) | Talos system, images, logs, `emptyDir` |
| same mirror | consumer | `vm-ssd/talosnas1-longhorn` 230 GiB | `vdb` | `/var/mnt/longhorn-truenas-ssd` | `truenas-ssd` (scheduling **off**, disk tags `flash` and `truenas-ssd`, node tag `wired-storage`) | No new replicas. The consumer mirror can stall during database rebuilds. |

## TrueNAS `.133`

TrueNAS uses separate 10 GbE ports for the NAS and the worker VM.
All four bare-metal mini PCs and the HP SFF connect at 2.5 GbE.
Compare [host links](../networking/topology.md#how-the-machines-connect) with [measured NAS performance](../../nas-performance.md).

| Pool | Disks | Redundancy | Good for | Not for |
|---|---|---|---|---|
| **BigTank** | 4× HGST 10 TB HDD as two mirrors | survives one disk per mirror | bulk and read-mostly files: media, immich library, the kopiur repo (RustFS) | databases, anything that creates or `fsync`s many small files |
| **ai-pool** | 3 consumer SATA SSDs, striped | **none**. One dead disk loses the pool | model files that can be re-downloaded | anything you can't re-create |
| **Backup10T** | 1× Seagate 10 TB HDD | none | replicated copies of BigTank datasets | primary data |
| **vm-ssd** | Samsung 850 EVO 500 GB + P3-512 SATA SSDs (consumer, no PLP) as a mirror | survives one disk. Sync writes run at the P3's speed, about 2.6 ms | the disks of the worker VM `truenas-worker-01` | anything else |

The NAS also has a mirrored boot pool (T-FORCE 512 GB and HPE 480 GB).
On 2026-12-11 ai-pool kept only Qwen4, its MTP weights and Huihui abliterated, all in `ai-pool/vllm`.
ComfyUI's files moved to `BigTank/General/AI Models/comfyui-archive-2026-12-11`. Copy them back before you start ComfyUI.

[NAS flash pool](nas-flash-pool.md) plans the free bays, a `vm-ssd` mirror and a 960 GB `flash` mirror.

ARC, the ZFS RAM cache, caches reads across all pools. The October 15 sample held
83.3 GiB. The cache size varies with workload and uptime. File creation and `fsync` still
go to the disks. Measured from a pod, NFS created about 50 small files per second and did
about 110 `fsync` writes per second. A local Longhorn volume did about 490 and 460.

## Where should new data go?

| The data is… | Put it on | Why |
|---|---|---|
| A database (Postgres, MySQL, SQLite, Redis with persistence) | `longhorn` (two copies) | databases wait on every write; NFS makes each one slow |
| A database that needs enterprise flash | `longhorn-flash-ha` | two copies on the two `flash` disks; a reboot of either node needs no copy |
| A heavy writer (ClickHouse, Kafka, tile renderers) | `longhorn-flash` | only the enterprise drive can take that write volume |
| Bulk, read-mostly files (media, downloads, archives, photo libraries) | `truenas-nfs` | lots of space, no SSD wear, served from the NAS RAM cache |
| A cache that rebuilds itself | `longhorn-scratch`, as a generic ephemeral volume | one copy, made fresh with each pod; never back it up ([scratch caches](storage-tiers.md#scratch-caches)) |
| Anything that runs Docker/overlay storage or an embedded search engine | `longhorn` | overlay filesystems and search-index locking don't work well on NFS |

Size each PVC to what the app uses plus headroom. Do not make it large "to be safe".
Longhorn reserves the full requested size on a disk, so oversized volumes use up a disk's
reservations long before the disk is physically full.
[Pick a StorageClass](storage-tiers.md) describes each class.

## Rebuild prerequisites

A cluster rebuild keeps the Proxmox hosts, so their storages survive. A Proxmox
reinstall on a host does not keep them. After you **reinstall Proxmox** on a host,
recreate its storages before Omni creates VMs there. If you do not, Omni fails with
"no matching storage".

On the Threadripper, the Proxmox installer creates a `local-lvm` thin pool on the PNY boot
SSD (`sda`, VG `pve`). Replace it with thick LVM:

```bash
# On 192.168.10.14 as root. Removes the empty installer thin pool; check `lvs` first.
pvesm remove local-lvm
lvremove -y pve/data
pvesm add lvm tr-sda-vmstore --vgname pve --content images
pvesm status | grep tr-sda-vmstore     # expected: active
```

Every other storage name that the machine classes select must also exist with that exact
name: `nvme0-vmstore`, `nvme1-vmstore`, `ssd-ent`, `hp-sff-cp-vmstore`,
`hp-prodesk-vmstore`, `hp-sff-ssd2-vmstore`, `hp-ssd-vmstore` and `local-lvm`. Check each
host with `pvesm status`.

## Adding a disk to a running node

1. Create the Proxmox storage on the host, as in the section above. Add the disk to
   `additional_disks` in the machine class, so a rebuilt VM gets it.
2. Attach the disk to the running VM. The class change alone does not attach it.
   `qm set <vmid> --scsiN <storage>:<GiB>,aio=io_uring,cache=none,discard=on,iothread=1,ssd=1`
3. Add a `UserVolumeConfig` and the Longhorn disk entry to the node's section of the
   cluster template, **at the end of that section**. Patch IDs are numbered by position,
   so an entry in the middle renames the existing patches. VM disks report no serial.
   Select the disk by a minimum size that no existing disk on the node meets, for example
   `disk.size >= 900u * GB`. Run `omnictl cluster template diff`, then `sync`.
4. Register the disk on the live Longhorn node. The annotation applies only to new nodes.
   ```bash
   kubectl -n longhorn-system edit nodes.longhorn.io <node>   # add it under spec.disks
   ```
5. Confirm that Talos lists the volume for its weekly trim, which needs no configuration:
   `talosctl -n <node> get volumetrimschedules`.

## Moving a volume to another disk on the same node

!!! danger "A replica move can lose the only copy"
    Check the [live layout](#check-the-live-layout) and verify a usable backup first.
    Confirm the source and target disk IDs. Get approval for this volume only.
    The example targets `gpu-bulk`. Stop if another disk is the intended target.

To move a one-copy volume, add a second copy on the target disk, wait until the volume
is healthy, then remove the old copy. Two settings block this when both disks are on the
same node:

- Longhorn is set to never keep two copies of a volume on one node
  (`replica-soft-anti-affinity: false`). It refuses the second copy with
  "tags not fulfilled". Allow two copies on one node for that one volume during the move.
- When the copy count goes back to 1, Longhorn chooses which copy to delete, and it can
  choose the copy on the target disk. Delete the **old** copy yourself first, then lower
  the count.

```bash
V=$(kubectl -n <ns> get pvc <pvc> -o jsonpath='{.spec.volumeName}')
kubectl -n longhorn-system patch volumes.longhorn.io $V --type merge \
  -p '{"spec":{"diskSelector":["gpu-bulk"],"replicaSoftAntiAffinity":"enabled","numberOfReplicas":2}}'
kubectl -n longhorn-system get volumes.longhorn.io $V -o jsonpath='{.status.robustness}'   # wait for: healthy
kubectl -n longhorn-system get replicas.longhorn.io -l longhornvolume=$V                  # note the OLD copy's name
```

Confirm that the target replica is healthy and on the intended disk. Stop if either copy is rebuilding.
Verify the old replica name again before deletion.

```bash
kubectl -n longhorn-system delete replicas.longhorn.io <old-copy>
kubectl -n longhorn-system patch volumes.longhorn.io $V --type merge \
  -p '{"spec":{"numberOfReplicas":1,"replicaSoftAntiAffinity":"ignored"}}'
```

Check that the remaining replica is healthy on the target disk. Verify the data in the app before you resume writes.

## Check the live layout

```bash
# Longhorn disks, tags and scheduling permission
kubectl -n longhorn-system get nodes.longhorn.io -o json | jq -r '.items[] as $n
  | $n.spec.disks | to_entries[] | "\($n.metadata.name) \(.key) tags=\(.value.tags) sched=\(.value.allowScheduling)"'

# Disks as Talos sees them on one node (through Omni)
talosctl -n <node> get disks
talosctl -n <node> get discoveredvolumes

# Proxmox side
ssh root@<host> 'pvesm status; lvs; qm config <vmid> | grep ^scsi'
```

## Related

- [NAS flash pool](nas-flash-pool.md) is the plan and buy list for new NAS SSDs.
- [Pick a StorageClass](storage-tiers.md) describes each class.
- [Disk writes](disk-writes.md) lists the rules that limit SSD wear.
- [Storage architecture](../../storage-architecture.md) covers placement, copy counts and the backup summary.
- [NAS performance and RAM](../../nas-performance.md) has the NAS measurements.
