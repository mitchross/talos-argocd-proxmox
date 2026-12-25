# Cluster topology

`talos-prod-cluster-v2` runs one control plane and three workers as VMs on three
Proxmox hosts, four bare-metal workers (see
[bare-metal Talos workers](../../docs/domains/hosts/bare-metal-talos.md)), and one
worker VM on TrueNAS. Each host
is its own failure domain, named by the `topology.kubernetes.io/zone` label on its nodes.

| Host | IP | Zone | Guests |
|---|---|---|---|
| HP ProDesk SFF | 192.168.10.21 | `hp-sff` | control plane, general worker |
| Threadripper | 192.168.10.14 | `house` | GPU worker only |
| HP 600 G4 micro | 192.168.10.20 | `shed` | worker with the USB radios |
| HP Elite Mini 600 G9 (bare metal) | DHCP | `hp-elite` | `hp-elite-gen13`, no Proxmox |
| HP Elite Mini 800 G9 (bare metal) | DHCP | `hp-elite-gen12` | `hp-elite-gen12`, no Proxmox |
| Dell Pro Micro (bare metal) | DHCP | `mini-pc-dell-ultra` | `mini-pc-dell-ultra-worker`, no Proxmox |
| ASUS NUC 13 Pro (bare metal) | DHCP | `asus-nuc-gen13` | `asus-nuc-gen13`, no Proxmox |
| TrueNAS DL360 | 192.168.10.133 | `truenas` | `truenas-worker-01`, a TrueNAS VM |

There is one etcd member. The cluster is not HA: losing the HP SFF stops the
Kubernetes API until it returns.

## Storage controllers

**The X399 chipset on this host is failing. Never put a disk on it.**

Its internal PCIe bridge latches a fatal error within minutes of every boot, and
the correctable-error counters overflow in the same window:

```
uplink 00:01.1   CESta: BadTLP+ BadDLLP+ Rollover+ Timeout+
bridge 01:00.2   DevSta: CorrErr+ FatalErr+ UnsupReq+
```

All five of the chipset's downstream PCIe ports are dead (`LnkCap` x4 against
`LnkSta: Width x0`), which is why both onboard Intel NICs and the WiFi no longer
appear in `lspci` at all. One of its USB ports fails to enumerate. Everything
CPU-attached on this board works perfectly.

Disks on the chipset controller read at **51-66 MB/s with zero ATA errors** on a
`8GT/s x4` link that offers ~3.9 GB/s. A clean SATA link delivering a tenth of
its rate means the corruption is above SATA, where retries never surface as ATA
errors. Error counters miss this fault. Measure throughput.

### Where the disks belong

An ASMedia ASM1166 in an **M.2 socket**. M.2 on this board is CPU-attached with
PCIe 3.0 lanes, so it negotiates `8GT/s x2` (~1.97 GB/s) and never touches the
chipset. Measured across the same three SSDs and the same cables:

| Controller | PCIe link | Single disk | All three concurrent |
|---|---|---|---|
| Onboard X399 chipset | 8GT/s x4 | 51-66 MB/s | hung |
| Marvell 88SE9215 (PCIe card) | 5GT/s **x1** | 381 MB/s | 506 MB/s total |
| **ASM1166 (M.2 adapter)** | 8GT/s **x2** | **482-516 MB/s** | **1,526 MB/s total** |

Each disk holds ~510 MB/s while all three run. The SATA III link is now the
limit, not the controller.

Cheap 4-port PCIe SATA cards are hard-wired to PCIe 2.0 x1: `LnkCap` equals
`LnkSta`, so no slot improves them. Roughly 500 MB/s shared across every port,
which a single SATA SSD can saturate. Check before buying a slot card:

```bash
lspci -vv -s <bdf> | grep -E 'LnkCap:|LnkSta:'
```

### Cabling is a separate fault from the controller

The boot SSD carries 442 SATA CRC errors. These are link-layer errors, so the
fault is the cable or connector, not the flash. Replacing the cables stopped the
errors accumulating and ended the NCQ timeouts, whichever controller the disks
used. Both faults were real, and each needed its own fix. When two variables
change together, swap one at a time and measure. A configuration that looks like
a complete fix can hide a second fault.

## Why etcd is not on the Threadripper

The Threadripper hard-locks. It logs no panic or oops, writes nothing to disk,
and the journal stops mid-line. The boot disk sat on the failing X399 chipset
described above. When that link wedges, the root filesystem disappears instantly,
which matches this signature. Moving the disks off the chipset ended the ATA
errors, but the chipset still latches fatal PCIe errors every boot. That host
must not carry etcd or any single-replica data that cannot be rebuilt.

It keeps the GPU worker because the RTX 3090 and the RX 6800 are physically in it. A GPU node
is also the cheapest to lose, because its workloads are stateless inference
services that reschedule.

Set up remote kernel logging before you trust any diagnosis of that host. See
[Capturing a lockup](#capturing-a-lockup).

## Sizing

| VM | vCPU | RAM | Host RAM | Disks |
|---|---|---|---|---|
| `hp-sff-control-plane` | 4 | 12 GiB | 62 GiB | 100 GiB on its own SSD (`hp-sff-cp-vmstore`) |
| `hp-sff-worker` | 6 | 32 GiB | (same host) | 128 GiB boot + 690 GiB Longhorn + 920 GiB Longhorn (`hp-sff-ssd2-vmstore`) |
| `threadripper-gpu-worker` | 30 | 100 GiB | 125 GiB | 16 GiB boot + 434 GiB EPHEMERAL + 450 GiB models + 440 GiB flash + 800 GiB bulk; RTX 3090 + RX 6800 |
| `hp-micro-worker` | 4 | 12 GiB | 15 GiB | 128 GiB boot + 850 GiB Longhorn (unschedulable) |

The GPU's boot and EPHEMERAL disks total the existing 450 GiB NVMe0 allocation.
The 800 GiB bulk disk lives on `tr-sda-vmstore`, thick LVM on the PNY boot SSD's
`pve` volume group. The Proxmox installer puts a `local-lvm` thin pool there
instead, so a reinstalled host needs that storage recreated first. See the
[disk map rebuild prerequisites](../../docs/domains/storage/disk-map.md#rebuild-prerequisites).
Measured `/var` usage was 253 GiB, leaving about 181 GiB before filesystem
overhead. The control-plane template reserves 32 GiB ETCD and 64 GiB EPHEMERAL
on its existing 100 GiB disk. This isolates capacity, with no promised I/O gain.
These sizes apply to replacement VMs. Disk rollback requires reprovisioning, not shrinking.
CPU and RAM change by cold resize; see [Operating rules](#operating-rules).

Two ceilings matter:

- **The GPU VM stops at 100 GiB.** PCIe passthrough pins the entire guest
  allocation in host RAM. A 120 GiB guest on this 125 GiB host drove the
  hypervisor into OOM and hard-locked it. Do not raise this.
- **The GPU VM stops at 30 of 32 threads.** At 32 it can starve the host itself.

The control plane gets its own SSD on the HP SFF (`hp-sff-cp-vmstore`, thick
LVM), deliberately not `hp-prodesk-vmstore`. That disk carries Proxmox root and
around 27 Longhorn replicas, and etcd is fsync-latency-bound, so it must not
queue behind replica traffic. `hp-prodesk-vmstore` also has only single-digit
GiB free, and its 690 GiB Longhorn LV is XFS, which cannot be shrunk in place.

Keep that VG thick. An lvmthin pool's metadata commits collapse fsync
throughput, and etcd depends on fsync throughput.

The `hp-elite-gen13` Longhorn disk is the 512 GB Intel 660p. SMART reported 74% wear
when it was commissioned, with zero media/data-integrity errors; watch its wear
and error counters and replace it before exhaustion.

## GPU passthrough

The `threadripper-gpu-worker` MachineClass requests `gpu-1` and `gpu-2`.
These are Proxmox PCI resource mapping names, not CUDA device indices. Each
mapping must identify one NVIDIA GPU, including its audio function when using
an all-functions PCI path. Never include the AMD root complex (`00:00`). It
has no IOMMU group and blocks VM startup.

Updating the class covers future allocations. The operator manages existing VM
hardware in Proxmox. Preserve the VM and its disks. Talos already loads
all four NVIDIA modules and uses interface-independent DHCP, so a second card
needs no extra module entry or pinned network-interface configuration.

After the operator boots the VM, confirm the node is Ready and Kubernetes
reports `nvidia.com/gpu: 2`. Check both cards through `nvidia-smi` in the
`nvidia-powerlimit` DaemonSet. A one-card workload correctly sees only its own
allocated card. [3090 LLM optimization](../../docs/domains/ai-gpu/3090-llm-optimization.md)
has the capacity figures and the re-check commands.

## Storage

Longhorn runs **one replica per volume**. It spreads volumes across disks; it
does not mirror between them. Losing a worker's disk loses every volume whose
only replica sat there, and recovery is from the off-host kopiur/Kopia backups
described in `docs/disaster-recovery.md`.

**Evict a node's Longhorn replicas before you delete
or rebuild its VM.** Set `allowScheduling: false` and `evictionRequested: true`
on the disk in its `nodes.longhorn.io` resource, wait for the rebuilds to land
elsewhere, and only then touch the VM. A detached volume cannot be evicted,
because Longhorn needs a running engine to rebuild. Attach it first or accept the
loss.

The HP micro's 850 GiB disk is registered but left unschedulable on purpose. A
replica there puts app data behind the shed's wireless bridge.

## Capturing a lockup

A host that hard-locks writes nothing to its own disk, so local logs are
useless after the fact. Put these three things in place *before* the next freeze:

- **Remote log forwarding** to the collector on the rpi5
  (`netconsole-receiver.service`, UDP 192.168.10.15:6666, writing to
  `/var/log/netconsole/`). On the Threadripper this is `journal-forward.service`,
  a journal-to-UDP streamer.
- **`SyncIntervalSec=1s` in journald.** The 5-minute default loses up to five
  minutes of local logs on a hard freeze.
- **A hardware watchdog** (`sp5100_tco` plus systemd `RuntimeWatchdogSec=60`) so
  a wedged kernel resets itself in about a minute instead of sitting dead until
  someone walks over to the machine. Skip it if Proxmox HA's `watchdog-mux` is
  running, because it claims `/dev/watchdog` exclusively.

**Kernel netconsole does not work on a Proxmox host with bridged VM networking.**
netpoll refuses a bridge whose ports include the per-VM firewall veths
(`fwprNNNp0`), and it refuses the physical NIC because it is a bridge slave.
Both attempts abort with `Netpoll setup failed`. True netconsole keeps sending
after userspace dies, unlike journal forwarding. It needs a NIC that belongs to
no bridge. The Threadripper's ConnectX-3 has a free second port (`nic1`)
reserved for this. It needs a cable.

## Moving a machine between hosts

Pointing a machine set at a different MachineClass does **not** move anything.
Omni counts the running machine as satisfying the allocation
(`machines: total 1, healthy 1, requested 1`, `ready: true`) and never
replaces it. The class only governs the *next* machine provisioned.

To actually relocate a worker: scale its machine set to 0 and back to 1, or
delete the machine. Evict its Longhorn replicas first. See [Storage](#storage).

**Never** relocate the control plane that way. With a single etcd member,
removing it destroys cluster state. Instead:

1. `talosctl -n <cp> etcd snapshot <file>` and copy it off the host.
2. Point the `ControlPlane` block at the new MachineClass and sync. Nothing
   happens yet. This only changes where the next machine comes from.
3. Raise `size` to 2 and sync. Omni provisions a second control plane from the
   new class and joins it to etcd. Check that the new host has RAM for it.
4. Wait for both members to be healthy before going further. etcd now needs
   both to hold quorum, so this window is the risky part. Keep it short.
5. Remove the **old** machine explicitly rather than scaling back to 1 and
   trusting Omni to pick the right one.

## Versions

Talos and Kubernetes are coupled. Omni validates the pair and refuses the sync
with `invalid kubernetes version "X": is not compatible with talos
version "Y"`. Talos 1.15.0 allows Kubernetes 1.33.0 to 1.38.0. Check what a
Talos release allows before you plan a bump:

```bash
omnictl get talosversion <version> -o yaml   # lists every compatible k8s version
```

## Operating rules

- Applying a MachineClass changes **future** allocations only. It does not
  resize, rename, or replace an existing Omni machine.
- To adopt new CPU/RAM values on a running VM, cold-resize it in Proxmox
  (`qm shutdown` / `qm set` / `qm start`). This preserves the provider-owned
  Longhorn disks. A full replacement destroys them.
- Keep `siderolabs/nfs-utils` off GPU worker nodes. Use the CSI NFS path.
- The provider attaches additional Longhorn disks at VM creation time.
  You cannot add them to an existing machine without replacing it.
- The Cilium L2 policy must allow the current control-plane node to announce
  VIPs.
- USB devices come from the machine class `usb_devices:` list (Proxmox Resource
  Mappings). Each mapping must exist on the host that will run the VM.
- Size a VM against the RAM its host has **now**. Moving DIMMs between machines
  leaves the guest config behind: a worker configured for more memory than its
  host holds does not fail loudly. It starves the node until kubelet stops
  posting status, the Talos API stops answering, and CNI and CSI DaemonSets sit
  `Pending`.
- `qm shutdown` needs the QEMU guest agent, which is not always running in these
  Talos guests. Prefer `talosctl -n <node> shutdown`. If the Talos API is also
  down, drain the node first. A hard `qm stop` marks every Longhorn replica on
  it failed, and single-replica volumes then need auto-salvage to recover.
