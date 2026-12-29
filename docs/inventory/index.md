# Rack and inventory { #hardware-overview }

Use the Homelab Guide to find a device, trace a cable or compare measured performance.
Use the dated reports below to check where the numbers came from.

[Open the rack](https://homelab.vanillax.me/#rack) · [Find a device](https://homelab.vanillax.me/#inventory) · [Trace a port](https://homelab.vanillax.me/#network) · [Compare benchmarks](https://homelab.vanillax.me/#benchmarks)

![Omni requests a Proxmox VM through a provider. Talos runs inside the VM.](../assets/figures/virtual.svg)
![The Pi serves the network boot files. The machine loads Talos in RAM, joins Omni and installs Talos after template sync.](../assets/figures/bare-metal.svg)

Omni manages Talos on both paths. The [TrueNAS VM](../domains/hosts/bare-metal-talos.md#add-a-truenas-vm) also boots over the network.

The public guide hides LAN addresses. Its [inventory sources](https://homelab.vanillax.me/#inventory/sources) describe a bundled dataset.
Check live state before making changes. Rack edits stay in your browser.

## Reports and procedures

| Page | What it answers |
| --- | --- |
| [Fleet inventory](2026-11-03-fleet-inventory.md) | Which machines exist, with their CPU, RAM, PCIe links, measured speed, and power use. |
| [GPUs and versions, 25 December 2026](2026-12-25-gpu-and-versions.md) | Which machine holds which graphics card, and the Talos, Kubernetes and Omni versions. |
| [Minis, RAM and M.2 slots](2026-11-05-minis-and-slots.md) | What is inside each mini PC, which M.2 slots are free, and what to buy. |
| [ASUS NUC 13 Pro, 11 November 2026](2026-11-11-asus-nuc13.md) | The newest mini PC: hardware facts and how it joined the cluster. |
| [Disk benchmark, 8 December 2026](2026-12-08-disk-bench.md) | Commit, IOPS and MB/s for each physical disk, measured where it is mounted. |
| [Disk map](../domains/storage/disk-map.md) | Which physical disk holds which data, and where new data goes. |
| [Manage hosts with Ansible](../domains/hosts/physical-hosts-ansible.md) | How to change a setting on a Proxmox host or the Pi. |
| [Bare-metal Talos workers](../domains/hosts/bare-metal-talos.md) | How to add a machine to the cluster without Proxmox. |
| [Power and cost metering](../domains/power/metering.md) | What each machine costs to run, and how to add a smart plug. |

Use the most recent measurement for the same machine, test and unit. Check the collection date before comparing results.

## Older snapshots

These pages stay in the repo because the Homelab Guide cites them as sources.
They are not in the sidebar. Read them only for the detail named here.

| Snapshot | Still useful for |
| --- | --- |
| [Storage benchmark, 11 November 2026](2026-11-11-storage-bench.md) | Commit, IOPS and MB/s for every storage class, and restore checks. |
| [Fleet inventory, 27 October 2026](2026-10-27-fleet-inventory.md) | Longhorn disks and requests per node. |
| [Full inventory, 15 October 2026](2026-10-15-full-inventory.md) | VM disk paths, Proxmox storage, SMART status per drive, and NAS pools. |
| [etcd on the Intel S3610, 11 October 2026](2026-10-11-etcd-on-s3610.md) | etcd disk latency on an enterprise SSD. |
| [Capacity and benchmarks, 20 September 2026](2026-09-20-capacity-and-benchmarks.md) | Disk speeds for the Proxmox hosts and Kubernetes volumes. |

The `homelab-rack-planner` importer in `rust/lab-data` reads dated reports and inventory assets by path.
Update the importer before you move or rename those files.
