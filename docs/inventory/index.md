# Rack and inventory { #hardware-overview }

Open the [Homelab Guide](https://homelab.vanillax.me/#inventory) for the latest published device inventory.
Check the [source dates](https://homelab.vanillax.me/#inventory/sources) before you use a measurement. Each build includes a snapshot of the inventory.

[Find a device](https://homelab.vanillax.me/#inventory){ .md-button .md-button--primary }
[Compare disks](https://homelab.vanillax.me/#benchmarks/disk-bench){ .md-button }

[Source reports](#reports-and-procedures) · [Open the rack](https://homelab.vanillax.me/#rack) · [Trace a cable](https://homelab.vanillax.me/#network) · [Inspect disks](https://homelab.vanillax.me/#inventory/disks) · [Check power](https://homelab.vanillax.me/#inventory/power) · [All benchmarks](https://homelab.vanillax.me/#benchmarks)

## How machines join the cluster

![Omni requests a Proxmox VM through a provider. Talos runs inside the VM.](../assets/figures/virtual.svg)
![The Pi serves the network boot files. The machine loads Talos in RAM, joins Omni and installs Talos after template sync.](../assets/figures/bare-metal.svg)

Omni manages Talos on both paths. The [TrueNAS VM](../domains/hosts/bare-metal-talos.md#add-a-truenas-vm) also boots over the network.

Verify the running configuration before you change a host. Rack edits stay in your browser.

| Procedure | What it covers |
| --- | --- |
| [Disk map](../domains/storage/disk-map.md) | Which physical disk holds which data, and where new data goes. |
| [Manage hosts with Ansible](../domains/hosts/physical-hosts-ansible.md) | How to change a setting on a Proxmox host or the Pi. |
| [Bare-metal Talos workers](../domains/hosts/bare-metal-talos.md) | How to add a machine to the cluster without Proxmox. |
| [Power and cost metering](../domains/power/metering.md) | What each machine costs to run, and how to add a smart plug. |

## HP Elite Mini storage, 31 December 2026 { #hp-mini-storage }

Talos detected one Intel DC S3700 800 GB SATA SSD in each 2.5-inch bay.
Each SSD arrived with one unmounted GPT partition. Neither SSD holds Longhorn replicas.
The [disk map](../domains/storage/disk-map.md) lists the boot disks separately.

| Worker | Host model | Serial suffix | Power-on hours | SMART wear indicator (out of 100) | Reallocated sectors | Erase failures |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| `hp-elite-gen12` | Elite Mini 800 G9 | `…W7800JGN` | 83,491 | 96 | 0 | 0 |
| `hp-elite-gen13` | Elite Mini 600 G9 | `…Y1800JGN` | 85,799 | 99 | 1 | 1 |

Both drives passed the SMART health check. Each reported 100 for the power-loss capacitor test (SMART attribute 175).
Both drives passed their extended SMART tests.
On 1 January 2027, Talos wiped both SSDs for the Piraeus pilot.
Both satellites saw the expected WWNs and no remaining partition or filesystem signatures.
Gen13 still reported one reallocated sector and one erase failure after the wipe.
The 1 TB PNY CS900 from the shed is out of Gen12. The parts bin lists it as uninstalled.

### Piraeus pilot, 1 January 2027 { #piraeus-pilot }

Both HP Mini SATA bays hold Intel DC S3700 drives. Each previously backed a 745.02 GiB LINSTOR pool.
On 2 January UTC, both empty pilot pools were removed. The drives are reserved for [Miroir](../domains/storage/miroir-pilot.md).
Longhorn remains the default. The NUC keeps its 400 GB S3700.

The [disposable test](https://github.com/mitchross/talos-argocd-proxmox/pull/4698) passed on four workers.

1. The GPU worker wrote and synced a sample to a 1 GiB volume.
2. The Dell Ultra mounted the same volume, verified the first sample and added a second.
3. Gen12 read both samples. Gen13 read a separate volume restored from the snapshot.
4. Both SHA-256 checksums matched the original writes.

Both volumes had up-to-date copies on both Minis. DRBD reported protocol C, majority quorum and a separate diskless peer for each volume.
This test covered clean remounts and a local snapshot restore. Host loss and an independent backup restore remain untested.

## Dated source reports { #reports-and-procedures }

Use the reports to reproduce a measurement. Dates refer to collection, so a later hardware change can invalidate a comparison.
The November storage tests include the app's storage path. The December disk tests measure drives directly.

| Collection | Original report | Homelab Guide |
| --- | --- | --- |
| 25 Dec 2026 | [GPUs and versions](2026-12-25-gpu-and-versions.md) | [GPU host](https://homelab.vanillax.me/#host-gpu/specs) |
| 8 Dec 2026 | [Disk benchmark method and raw data](2026-12-08-disk-bench.md) | [Disk results](https://homelab.vanillax.me/#benchmarks/disk-bench) |
| 11 Nov 2026 | [ASUS NUC 13 Pro](2026-11-11-asus-nuc13.md) | [NUC specifications](https://homelab.vanillax.me/#host-asus-nuc13/specs) |
| 5 Nov 2026 | [Mini PCs, RAM and M.2 slots](2026-11-05-minis-and-slots.md) | [Devices](https://homelab.vanillax.me/#inventory) |
| 3 Nov 2026 | [Fleet inventory](2026-11-03-fleet-inventory.md) | [Devices](https://homelab.vanillax.me/#inventory) |

## Older snapshots

The Homelab Guide also uses these reports for specific measurements.

| Snapshot | Still useful for |
| --- | --- |
| [Storage benchmark, 11 November 2026](2026-11-11-storage-bench.md) | Commit, IOPS and MB/s for every storage class, and restore checks. |
| [Fleet inventory, 27 October 2026](2026-10-27-fleet-inventory.md) | Longhorn disks and requests per node. |
| [Full inventory, 15 October 2026](2026-10-15-full-inventory.md) | VM disk paths, Proxmox storage, SMART status per drive, and NAS pools. |
| [etcd on the Intel S3610, 11 October 2026](2026-10-11-etcd-on-s3610.md) | etcd disk latency on an enterprise SSD. |
| [Capacity and benchmarks, 20 September 2026](2026-09-20-capacity-and-benchmarks.md) | Disk speeds for the Proxmox hosts and Kubernetes volumes. |

The `homelab-rack-planner` importer in `rust/lab-data` reads dated reports and inventory assets by path.
Update the importer before you move or rename those files.
