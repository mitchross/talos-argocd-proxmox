# Disk benchmarks { #disk-benchmark-every-disk-one-method-december-8 }

Which disk is faster? On the GPU worker, the answer changes with the write pattern.
Compare the HPE mirror with the EN605 system disk in the December 8 test.
Use commits per second for frequent small writes and megabytes per second for large file transfers.

[Open disk results](https://homelab.vanillax.me/#benchmarks/disk-bench){ .md-button .md-button--primary }

![The HPE mirror recorded 3,552 commits per second. The EN605 system disk recorded 2,072.](../assets/figures/disk-commits.svg)
![The EN605 system disk wrote 1,977 MB/s in bulk. The HPE mirror wrote 525 MB/s.](../assets/figures/disk-bulk.svg)

[See every result](#results) · [Check the method](#method) · [Compare storage paths](https://homelab.vanillax.me/#benchmarks/storage-path) · [All source reports](index.md#reports-and-procedures)

## Method

The main test ran from 00:51 to 02:03 UTC on December 9, 2026 (December 8 locally).
The Intel 660p and Intel S3610 tests followed on December 9 and 10. The BC501 reruns finished on December 11.

[Raw results](../assets/disk-bench/2026-12-08/results.jsonl) · [Medians](../assets/disk-bench/2026-12-08/summary.json) · [Test driver](../assets/disk-bench/2026-12-08/run.py) · [S3610 driver](../assets/disk-bench/2026-12-08/s3610.py) · [Cooldown wrapper](../assets/disk-bench/2026-12-08/cool.py)

The [November 11 benchmark](2026-11-11-storage-bench.md) measured storage classes (Longhorn, NFS).
This page measures each physical disk where it is mounted, with no Longhorn or network hop.

- The same five fio 3.39 profiles as November 11 (`my-apps/system/storage-bench/fio/`). Each
  profile runs three times on an 8 GiB scratch file. The tables show the median.

| # | Profile | fio | Answers |
|---|---|---|---|
| A | Database commit | 4k random write, iodepth 1, `fsync` after each, 30 s | commits per second, p50/p99 |
| B | Random read | 4k random read, iodepth 32, direct, 30 s | read IOPS on a cache miss |
| C | Bulk write | 1M sequential write, iodepth 8, direct, 8 GiB, `end_fsync` | MB/s |
| D | Bulk read | 1M sequential read, iodepth 8, direct, 8 GiB | MB/s |
| E | Small files | 20,000 × 16 KiB files, `fsync` on close, 64 open | files per second |

- **Talos nodes:** one pod per disk in `storage-bench` (`ghcr.io/mitchross/fio:3.39`, 0.5-2 CPU,
  1-2 GiB). A disk with a Talos mount gets a hostPath scratch folder on that mount. The node's
  system disk gets an `emptyDir`, which sits on `/var`.
- **Proxmox hosts:** fio over SSH in `/var/tmp` on the host root (ext4 on LVM).
- **NAS:** one scratch dataset per pool, made with `midclt`: compression off, `sync=standard`,
  `primarycache=metadata`, 12 GiB quota. Each dataset was deleted after its run.
- **etcd disk (S3610):** fio over SSH on a 20 GiB scratch LV in the `hp-sff-cp` volume group, next
  to the control-plane VM disk, then removed. A watchdog read the etcd WAL fsync p99 (1-minute
  window) every 5 s and stopped fio above 25 ms. Each run started only after p99 was under 10 ms.
- Lanes ran in parallel, one per physical box. Two targets on the same disk never ran at once.
- Each run has a 180 s cap. A run over the cap ends that profile, so its later runs are missing.
  Before each run the driver stopped on a new faulted Longhorn volume or a disk at 60 °C.
  Disk temperatures were read on Proxmox hosts and the NAS only. The bare-metal minis have no
  temperature check.

## Results

| Target | Disk | Where | A fsync/s (p50 / p99 ms) | B read IOPS | C write MB/s | D read MB/s | E files/s |
|---|---|---|---|---|---|---|---|
| GPU worker `ssd-flash` | 2× HPE MK000480GWCEV, mdadm mirror (PLP) | pod, `/var/mnt/longhorn-ssd-flash` | 3,552 (0.2 / 0.6) | 63,043 | 525 | 622 | 1,158 |
| GPU worker `gpu-bulk` | PNY CS900 1 TB (`…1BD`) | pod, `/var/mnt/longhorn-gpu-bulk` | 545 (1.7 / 3.7) | 53,047 | 144 | 499 | 298 |
| GPU worker model cache | EDILOCA EN605 512 GB (`nvme1`) | pod, `/var/mnt/ai-model-cache` | 1,441 (0.4 / 4.2) | 56,322 (Dec 11) | 1,594 (Dec 11, n=1) | 612 | 688 |
| GPU worker `/var` | EDILOCA EN605 512 GB (`nvme0`) | pod, `emptyDir` | 2,072 (0.4 / 1.0) | 65,051 | 1,977 | 633 | 669 |
| Threadripper `.14` root | PNY CS900 1 TB (`…1BD`) | host, `/var/tmp` | 375 (1.9 / 30.0) | 47,793 | 233 | 473 | 266 |
| hp-sff `hp-sff-ssd` | PNY CS900 1 TB (`…01C1`) | pod, `/var/mnt/longhorn-hp-sff-ssd` | 535 (1.7 / 4.8) | 59,842 | 120 | 479 | 318 |
| hp-sff `hp-sff-ssd2` | PNY CS900 1 TB (`…01C5`) | pod, `/var/mnt/longhorn-hp-sff-ssd2` | 559 (1.7 / 4.7) | 59,134 | 238 | 496 | 330 |
| HP SFF `.21` root | PNY CS900 1 TB (`…01C1`) | host, `/var/tmp` | 423 (1.9 / 7.6) | 65,079 | 91 | 476 | 317 |
| Shed `hp-micro-ssd` | PNY CS900 1 TB (`…01C6`) | pod, `/var/mnt/longhorn-hp-micro-ssd` | 764 (1.5 / 2.9) | 65,864 | 479 | 516 | 428 |
| Shed `/var` | SK hynix BC501 256 GB | pod, `emptyDir` | 1,369 (0.5 / 4.5) | 104,627 | 425 | 1,081 | 652 |
| Shed `.20` root | SK hynix BC501 256 GB | host, `/var/tmp` | 1,490 (0.7 / 2.3) | 117,798 | 420 | 1,085 | 1,091 |
| asus-nuc-gen13 `asus-nuc-ssd` | Intel DC S3700 400 GB (PLP) | pod, `/var/mnt/longhorn-asus-nuc-ssd` | 4,105 (0.2 / 0.6) | 74,132 | 462 | 501 | 1,021 |
| asus-nuc-gen13 `/var` | Kingston OM8TAP4512K1 512 GB | pod, `emptyDir` | 1,104 (0.8 / 2.2) | 267,006 | 3,695 | 5,777 | 814 |
| dell-ultra `dell-ultra-ssd` | APPLE SSD SM0256 (AHCI over PCIe) | pod, `/var/mnt/longhorn-dell-ultra-ssd` | 159 (6.8 / 8.6) | 160,828 | 1,308 | 2,226 | 139 |
| dell-ultra `/var` | KIOXIA BG7 256 GB | pod, `emptyDir` | 2,768 (0.3 / 0.7) | 247,053 | 4,341 | 6,325 | 1,114 |
| hp-elite-gen12 `/var` | Samsung MZVL2256 256 GB | pod, `emptyDir` | 203 (4.9 / 5.9) | 292,943 | 2,658 | 6,349 | 183 |
| hp-elite-gen13 `/var` | WD PC SN530 256 GB | pod, `emptyDir` | 2,276 (0.3 / 1.1) | 126,936 | 302 | 2,033 | 1,036 |
| hp-elite-gen13 `hp-elite-nvme` | Intel 660p 512 GB (QLC, past rated writes) | pod, `/var/mnt/longhorn-hp-elite-nvme` | 1,307 (0.4 / 14.7) | 49,479 | 61 | 1,647 | 545 |
| HP SFF `.21` etcd disk | Intel DC S3610 400 GB (PLP) | host, scratch LV in `hp-sff-cp` | 5,935 (0.1 / 0.7) | 84,555 | 394 (n=1), see limits | 532 (n=1) | 1,619 |
| truenas-worker-01 `truenas-ssd` | `vm-ssd` zvol (850 EVO + P3-512 mirror) | pod, `/var/mnt/longhorn-truenas-ssd` | 108 (8.0 / 27.9) | 115,645 (NAS ARC) | over 180 s | 8,438 (NAS ARC) | over 180 s |
| NAS `vm-ssd` | Samsung 850 EVO 500 GB + P3-512, mirror | host, scratch dataset | 102 (3.3 / 139.5) | 1,312 | 20 | 352 | over 180 s |
| NAS `ai-pool` | 3 consumer SATA SSDs, stripe | host, scratch dataset | 313 (2.6 / 14.4) | 1,598 | 351 | 506 | 357 |
| NAS `BigTank` | 4× 10 TB HDD, two mirrors | host, scratch dataset | 75 (6.8 / 46.9) | 131 | 161 | 186 | over 180 s |
| NAS `Backup10T` | 1× 10 TB HDD | host, scratch dataset | 187 (0.4 / 0.7), see limits | 146 | 179 | 216 | 638 |

Not measured: the NAS boot pool, and the free NAS bays.

## What the numbers say

- **Power-loss protection sets the commit rate.** The S3610 (5,935/s), the S3700 (4,105/s) and
  the HPE mirror (3,552/s) commit at 0.1-0.2 ms. The consumer SATA PNYs do 375-764/s. The Apple SSD and the
  Samsung in gen12 do about 160-200/s, even though they read at 2-6 GB/s.
- **The NAS pools are slow for random reads with the cache off.** With `primarycache=metadata`,
  random 4k reads reach 1,300-1,600 IOPS on the SSD pools and about 140 on the HDD pools. Every
  pod-side read is faster, because the NAS RAM cache (ARC) usually absorbs those reads.
- **`vm-ssd` is the weakest pool for writes.** It writes 20 MB/s in bulk and has a 140 ms commit
  p99. The worker VM on it could not write 8 GiB in 180 s. This matches #3935, where the
  `truenas-ssd` disk was taken out of scheduling.
- **The GPU worker's model-cache NVMe slowed down for about one minute on December 8.** Its bulk
  write ran at 204 MB/s and two random-read runs at 6,889 and 8,299 IOPS. The third run did
  63,935. A December 11 retest gave 1,594 MB/s and 54,000-61,000 IOPS over 14 runs
  ([raw](../assets/disk-bench/2026-12-08/model-cache-retest-2026-12-11.txt)). The row shows the
  retest. No other I/O, heat or SMART error explains the slowdown. The likely cause is background
  work in the DRAM-less drive. Its `nvme1-vmstore` pool sits on host `nvme0n1`.
- **A bulk write on the etcd disk hurts etcd at once.** Every 8 GiB write raised the etcd WAL
  fsync p99 from about 5 ms to 116-127 ms within 20 s, and the watchdog stopped it. The commit,
  random-read and small-file profiles stayed under the limit. Keep bulk writers off this disk.
- **The worn 660p still reads well but writes slowly.** It reads at 1.6 GB/s, but bulk writes
  fall to 61 MB/s once its cache fills. This supports replacing it first.
- **The PNY CS900s are uniform.** All four do 47,000-66,000 read IOPS and about 470-520 MB/s
  reads. Bulk writes vary from 91 to 479 MB/s with how full each drive's cache is.

## Limits

- One evening, three runs per profile. Production load stayed on, so busy disks read low.
- Bulk-write MB/s on consumer NVMe (2-4 GB/s) is the SLC cache speed. 8 GiB does not fill it.
- **Backup10T commits are suspect.** 0.4 ms per `fsync` is faster than one HDD can seek. The
  drive's write cache probably absorbs the flush. Do not use this row to place a database.
- **The shed's BC501 heats itself.** On December 8 it reached 60-61 °C and the driver stopped
  its lane after the bulk profiles. On December 11 the A, B and E profiles ran again. One 30 s
  read run took it from 28 °C to 52 °C at a cold idle, so the heat comes from the drive, not the
  shed. The `.20` root rerun (`cool.py`) waited for the drive to fall under 45 °C before each run.
  The `/var` rerun had no wait and started runs at up to 57 °C. The drive warns at 81 °C.
- The worker-VM rows include the NAS ARC for reads, so they are not disk speeds.
- S3610 bulk write and bulk read are single runs. Every other bulk-write attempt, and the second
  bulk-read run while fio rebuilt the file, tripped the etcd watchdog.
- The driver read only temperatures from SMART, not full SMART before and after.
