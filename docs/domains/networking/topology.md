# Network topology

Why can a node read files from TrueNAS while two pods on different nodes cannot reach each other?
Follow each packet to see which connection to test.

![Cilium wraps a cross-node pod packet in a VXLAN packet between node IPs. The switch sees the outer node addresses.](../../assets/figures/tunnel.svg)
![A node reaches a TrueNAS LAN address directly for NFS, without the cross-node pod tunnel.](../../assets/figures/nfs.svg)

[Open the switch diagram](https://homelab.vanillax.me/#network) · [Find an address](#ip-addresses) · [Troubleshoot a connection](#troubleshooting)

## How pod traffic crosses nodes

| Symptom | First check |
|---|---|
| The same name opens different apps at home and away | Compare [DNS answers](technitium-vanillax-me-migration.md#check-that-it-works) and the selected Gateway. |
| A pod can resolve a name but cannot connect | Check the [namespace rules](policy.md) and destination port. |
| Pods communicate on one node only | Compare the two node addresses and check the tunnel below. |
| A node cannot mount an NFS share | Check the NAS address and [storage path](#storage-access-from-pods). |

Suppose a Longhorn replica runs on another node. Cilium, the cluster network plugin, puts the pod packet inside a second packet.
The outer packet carries the two node addresses. Cilium on the receiving node removes that wrapper and delivers the inner packet.

The [Cilium configuration](https://github.com/mitchross/talos-argocd-proxmox/blob/main/infrastructure/networking/cilium/values.yaml)
selects this tunnel with `routingMode: tunnel` and `tunnelProtocol: vxlan`.
The switch and router need no routes to individual pods.

A node that mounts a TrueNAS share uses the Network File System (NFS) protocol.
It sends the request directly to the NAS address on the local network (LAN).
A successful read tests that path alone.

## How the machines connect

The Talos nodes share the `192.168.10.0/24` LAN. Only the shed uses a Wi-Fi bridge.

![Each bare-metal mini PC connects to the switch at 2.5 GbE. TrueNAS connects at 10 GbE.](../../assets/figures/wired.svg)
![A Wi-Fi bridge links the LAN to the shed host. The worker runs inside a VM behind the bridge.](../../assets/figures/bridge.svg)

Keep the VXLAN tunnel. The shed bridge learns the worker's address through ARP, the protocol that maps IP addresses to hardware addresses.
It drops incoming frames for addresses it has not learned. A pod behind the worker has no entry of its own.

<details markdown="1">
<summary>Compare hosts, Talos roles and network links</summary>

Talos runs on three Proxmox hosts, four bare-metal mini PCs and a TrueNAS VM.
All four mini PCs negotiated **2.5 GbE full duplex** on December 29, 2026.
Prometheus reported 312,500,000 bytes/s on each mini PC's active interface (`node_network_speed_bytes`).
The `node_network_info` metric reported full duplex on those interfaces.
Application throughput also depends on the rest of the path.

| Physical host | Talos role | Network link |
| --- | --- | --- |
| HP SFF `.21` (Proxmox) | One control-plane VM and one worker VM. The worker has the `wired-storage` Longhorn tag | Wired 2.5 GbE. Both VMs fail with the same chassis |
| Threadripper `.14` (Proxmox) | One GPU worker VM with an RTX 3090 and an RX 6800 passed through | Wired 10 GbE |
| Dell Pro Micro (bare metal) | Worker `mini-pc-dell-ultra-worker` | Wired 2.5 GbE on `enp128s20f0u8`, no Proxmox |
| HP Elite Mini 800 G9 (bare metal) | Worker `hp-elite-gen12`, holds the Zigbee stick | Wired 2.5 GbE on `enp0s20f0u6`, no Proxmox |
| HP Elite Mini 600 G9 (bare metal) | Worker `hp-elite-gen13` | Wired 2.5 GbE on `enp0s20f0u6`, no Proxmox |
| ASUS NUC 13 Pro `.188` (bare metal) | Worker `asus-nuc-gen13` | Wired 2.5 GbE on `enp86s0` (Intel i226-V), no Proxmox |
| Shed HP micro `.20` (Proxmox) | One worker VM with the USB radios and the taint `node.vanillax.dev/link=wifi` | 1 GbE to an ASUS RT-AX86U, then a Wi-Fi media bridge |
| Pi 5 `.15` | Omni, Technitium and booter (PXE). Outside Kubernetes | Separate management and DNS host |
| TrueNAS `.133` | NAS and RustFS. Also hosts the worker VM `truenas-worker-01` | 10 GbE on `eno49` for the NAS. The VM uses the second 10 GbE port, `eno50`. NAS downtime stalls the apps that use it and stops the VM |

</details>

[Look up a host](https://homelab.vanillax.me/#inventory) · [Find a disk](../storage/disk-map.md) · [Check power and cost](../power/metering.md)

The bare-metal minis PXE-boot into Omni through booter on the Pi. Firewalla DHCP
sends PXE clients to the Pi with option 66 `192.168.10.15` and option 67 `snp.efi`.
See [bare-metal Talos workers](../hosts/bare-metal-talos.md) and the
[booter README](https://github.com/mitchross/talos-argocd-proxmox/blob/main/omni/pi-services/booter/README.md).

## IP addresses

DHCP assigns addresses to Talos nodes. Run `kubectl get nodes -o wide` on the operator workstation.
Read each node address in the `INTERNAL-IP` column. The table lists fixed LAN addresses and the LoadBalancer pool.

For an app name, [trace the DNS answer](technitium-vanillax-me-migration.md).
The same name can lead to different Gateways.

| Device | IP | Purpose |
|--------|-----|---------|
| Router and gateway (Firewalla) | 192.168.10.1 | Default route and client DNS |
| Threadripper Proxmox | 192.168.10.14 | Hypervisor for the GPU worker |
| HP micro Proxmox | 192.168.10.20 | Shed hypervisor behind the media bridge, with the USB radios |
| HP SFF Proxmox | 192.168.10.21 | CPU-only hypervisor (wired). Hosts the control plane |
| Technitium and Omni (Pi 5) | 192.168.10.15 | Split DNS for `vanillax.me`, self-hosted Omni, booter PXE server |
| ASUS RT-AX86U | 192.168.10.70 | Media bridge (Wi-Fi to Ethernet) for the shed |
| TrueNAS | 192.168.10.133 | NAS (NFS, SMB, RustFS S3), 10G |
| Wyze Bridge | 192.168.10.46 | RTSP camera streams |
| LoadBalancer pool | 192.168.10.32-63 (/27) | Cilium L2 announcements |

These interfaces carry the main LAN addresses for the Threadripper host and TrueNAS.

| Machine | Interface | Address | Speed |
|---------|-----------|---------|-------|
| Threadripper Proxmox | bridge `vmbr0` on NIC `nic0` | 192.168.10.14/24 | 10 GbE |
| TrueNAS | `eno49` for the NAS, `eno50` for the worker VM | 192.168.10.133/24 (NAS) | 10 GbE each |

## Talos network settings

The [Omni cluster template](https://github.com/mitchross/talos-argocd-proxmox/blob/main/omni/cluster-template/cluster-template-prod-v2.yaml)
restricts the address that each worker reports to Kubernetes. It selects the main LAN even when a worker has multiple interfaces.

```yaml
apiVersion: v1alpha1
kind: KubeNodeConfig
nodeIP:
  validSubnets:
  - 192.168.10.0/24
```

## Storage access from pods

A pod can also open its own connection to a LAN service. Check which Cilium NetworkPolicy selects the pod.
The [shared exceptions](policy.md#private-network-exceptions) include TrueNAS ports for NFS, SMB, the TrueNAS CSI API and RustFS S3.
A working node mount cannot confirm access from a pod.

## Expected shed-node downtime

The shed HP micro worker runs on solar and battery power. It becomes unavailable
during its power and sleep cycle, and that is intended.

The scheduled power cycle can leave this node `NotReady` or interrupt its metrics. Do not act only to bring the node back online. Check the current power
state and the affected workloads before you diagnose a fault.

Investigate normally when you see an unexpected network or power symptom, or when a
workload that depends on the node fails.

## Troubleshooting

### Pods cannot reach storage

Run these checks from a LAN machine with NFS client tools.
A ping reply confirms ICMP reachability. An export list confirms that the server answers the export query.
Neither check verifies a mount or a pod's permissions. Check the [pod policy verdict](policy.md#verify-a-change) separately.

```bash
# Test connectivity to TrueNAS
ping 192.168.10.133

# List the NFS exports
showmount -e 192.168.10.133
```

### Nodes are Ready, but pods cannot cross nodes

After a clean rebuild, every node can be `Ready` while Longhorn managers crashloop
and new PVCs stay `Pending`. `Ready` proves only that the nodes can reach Kubernetes.
It does not prove that pods can reach pods on other nodes.

Replace `<cilium-pod>` with the Cilium agent on the affected node. Run the probe from the operator workstation.

```bash
kubectl exec -n kube-system <cilium-pod> -- cilium-health status --probe
```

If you see `Node 1/1` and `Endpoints 0/1`, the node probe passed and the endpoint probe failed.
Check the tunnel and Cilium agent logs. On a VM, also check the virtio checksum settings.
The probe alone cannot identify the cause.

Keep both offload guards in the Talos `EthernetConfig` of every VM machine set. Bare-metal
nodes do not need them, and they have no `eth0`. A VM whose NIC has another name, such as
`ens3` on the TrueNAS worker, uses that name:

```yaml
apiVersion: v1alpha1
kind: EthernetConfig
name: eth0
features:
  tx-checksum-ip-generic: false
  tx-udp_tnl-csum-segmentation: false
```

A template sync that changes nothing does nothing, because Omni already considers the
config current. Talos applies the settings again only when the config really changes.
The nodes do not visibly reboot for this change.

The fix works when Cilium reports every node and endpoint reachable and all Longhorn
managers return to `2/2 Running`. Let the existing CrashLoop backoff expire. Do not
keep restarting Longhorn, change MTU, or redesign the bridge for this symptom.

### NFS reads are slow

Check the node, host and mount separately. The Talos template sets the node defaults.
Compare them with the active mount before you attribute a slow read to the network.

| Layer | Setting | Value |
|-------|---------|-------|
| VFS readahead | udev rule `ATTR{read_ahead_kb}` | 131072 KiB (128 MiB) |
| NFS readahead | `siderolabs/nfsrahead` extension | Installed on all nodes |
| RPC concurrency | `sunrpc.tcp_slot_table_entries` | 128 |
| TCP congestion | `net.ipv4.tcp_congestion_control` | bbr |
| TCP buffers | `net.core.rmem_max` / `wmem_max` | 64MB |
| NIC ring buffers | Proxmox + TrueNAS | 8192 (max) |
| NFS mount options | Per-PV CSI mountOptions | `nconnect=16,rsize=1M,wsize=1M` |

Choose a pod with a shell, `grep` and an NFS mount. Replace `<ns>` and `<pod>` with its namespace and name.
Run the checks from the operator workstation. Match the device number in `/proc/self/mountinfo` to the readahead output.

```bash
kubectl exec -n <ns> <pod> -- cat /proc/self/mountinfo

# Compare each device with the udev target of 131072 KiB.
kubectl exec -n <ns> <pod> -- sh -c 'grep . /sys/class/bdi/0:*/read_ahead_kb'

# Verify sunrpc slots are 128 (not 2)
kubectl exec -n <ns> <pod> -- cat /proc/sys/sunrpc/tcp_slot_table_entries

# Full NFS mount stats (connections, slots, RTT)
kubectl exec -n <ns> <pod> -- cat /proc/self/mountstats
```

Then measure each layer:

```bash
# Test raw wire speed (target ~9.4 Gbps)
iperf3 -c 192.168.10.133

# Test NFS throughput from inside a pod
kubectl exec -n <ns> <pod> -- dd if=/mnt/nfs/testfile of=/dev/null bs=1M status=progress

# Test NFS throughput from Proxmox host (bypasses VM layer)
mount -t nfs -o nfsvers=4.1,nconnect=16,rsize=1048576,wsize=1048576 192.168.10.133:/mnt/BigTank/k8s/llama-cpp /mnt/nfstest
dd if=/mnt/nfstest/testfile of=/dev/null bs=1M status=progress
```

Reference throughput, read from a 4GB file held in the TrueNAS ARC cache:

| Layer | Speed |
|-------|-------|
| iperf3 (wire) | 9.4 Gb/s |
| Proxmox host to NFS | 2.7 GB/s application read. This exceeds a 10 GbE wire, so do not treat it as wire throughput. Separate cache effects from the test method first. |
| Talos VM to NFS (untuned) | ~128 MB/s |

For deeper checks, run `scripts/debug-nfs-server.sh` on TrueNAS and
`scripts/debug-nfs-client.sh` on Proxmox.
