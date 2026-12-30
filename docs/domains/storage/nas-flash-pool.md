# NAS flash pool: layout and buy list

This plan adds a mirrored SSD pool to TrueNAS for a second Longhorn replica.
The proposed mirror has not been installed. **Verify every bay number in iLO before buying disks.**

![The default longhorn class requests two live replicas on separate nodes. These copies belong to the same cluster.](../../assets/figures/replicas.svg)
![Several pods can mount a truenas-nfs share. All of them depend on access to the same NAS.](../../assets/figures/nfs-storage.svg)

[Check before buying](#check-before-buying) · [See the target layout](#target-layout)

## Why use a Longhorn replica? { #why-longhorn-on-the-nas-not-nfs }

An app that reads a share directly over NFS must wait when the NAS restarts.
A healthy Longhorn replica on another node can keep the data available. The app may still need to restart.

## Today

The NAS worker's `truenas-ssd` disk uses a consumer SSD mirror. It carries the `flash` tag, but scheduling is disabled.
The [eligible flash disks](disk-map.md#rule-no-disk-tag-with-only-one-disk) are on the GPU worker and ASUS NUC.
The proposed pool would add a placement option. A tag alone cannot guarantee placement.

## Check before buying

The bay count is **unverified**. Open iLO, go to System Information, then Storage. Confirm 8 bays and the bay number of each disk. Do this before step 2 of the buy list. Every bay number on this page, including bays 4, 5 and 6, rests on that check.

## Target layout

Bay numbers here are **unverified**. They assume an 8-bay cage.

| Bay | Today | Target |
|---|---|---|
| 1, 2 | boot-pool mirror | unchanged |
| unknown | 850 EVO + P3-512 (`vm-ssd` mirror) | replace with 400 GB PLP drives |
| free bay (unverified) | empty | buy 2, disk A: 960 GB PLP |
| 6-8 | `ai-pool` stripe | unchanged. Bay 6 or a free SAS2308 lane (phys 1, 2, 3) takes buy 2, disk B. |

The proposed `flash` pool would use one 2-way mirror of 960 GB, about 860 GiB usable. Keep it under 80% full. It would hold a zvol for a Longhorn disk `truenas-flash` on `truenas-worker-01`, tag `flash`. Verify capacity and replica placement before moving any app. A mirror can grow by another pair of disks.

## Buy list

| # | When | Drive | Count | Rules | Price ceiling |
|---|---|---|---|---|---|
| 1 | First | Intel DC S3710 400 GB `SSDSC2BA400G4` or S3700 400 GB `SSDSC2BA400G3` | 1 (a lot of 2 only at the lot price) | At least 400,088,457,216 bytes. 10% used or less, 0 reallocated. | Single: **$80**. Lot of 2: **$75** per drive, $150 total. |
| 2 | After the [storage tests](../../inventory/2026-11-11-storage-bench.md) and bay check | Intel D3-S4610 960 GB `SSDSC2KG960G8` or Samsung PM883 960 GB `MZ7LH960HAJR` | 2, same model | 10% used or less, 0 reallocated, seller SMART screenshot. | S4610: **$185** each. PM883: **$170** each. |

These ceilings are purchase limits. Check current prices and drive health before ordering. Prefer the S4610 when it costs within about $15 of the PM883. The S3700 is rated for 10 drive writes a day. The PM883 960 GB is rated for 1,366 TBW.

## Skip

- NVMe in PCIe slot 1: one free slot, and splitting it is unverified.
- Consumer or QLC SSDs: no power-loss protection (PLP).
- Drives of 1.92 TB or more: the need is about 190 GiB.
- SLOG or special vdev: an all-PLP mirror does not need one.
- A disk shelf or second HBA: wait for the bay check.

The DL360 runs on one 500 W PSU and the second bay is empty. With a Longhorn copy on the NAS, a PSU failure is one more node down. A second matching PSU is cheap insurance. It is not priced here.

## Not verified

- The bay count.
- The enclosure bays behind the SAS2308.
- S4610 endurance from the vendor. A retailer lists 3 DWPD.
- ZFS write amplification.
- That the new disk's byte count is at least the S3700's.

## Related

- [Disk map](disk-map.md) lists today's NAS disks.
- [Pick a StorageClass](storage-tiers.md) describes `longhorn-flash`.
- [Disk writes](disk-writes.md) lists the rules that limit SSD wear.
