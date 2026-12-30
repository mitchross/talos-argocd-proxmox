# GPUs and software versions, December 25, 2026 { #gpus-and-versions-december-25-2026 }

This report separates the desktop RTX 3090 from the two GPUs in the cluster on December 25.
Use [the model catalog](../domains/ai-gpu/model-catalog.md) for active routes. Check the [fleet report](2026-11-03-fleet-inventory.md) for earlier CPU and memory measurements.

[GPU host in the Homelab Guide](https://homelab.vanillax.me/#host-gpu/specs) · [All source reports](index.md#reports-and-procedures)

The report uses read-only measurements from `lspci`, `qm config` and the PCI mappings on the Proxmox host,
`nvidia-smi` on the desktop, and the Kubernetes and Omni APIs.

## Graphics cards

The Threadripper and the desktop each hold one RTX 3090. The RX 6800 is in the Threadripper.

| Machine | Card | PCIe link | Used by |
|---|---|---|---|
| Threadripper `.14` | NVIDIA RTX 3090, 24 GB | Gen3 x8, slot can do x16 | VM 100, mapping `gpu-1`: Muse Glimmer 1.5 on `llama-server` |
| Threadripper `.14` | AMD RX 6800, 16 GB | Gen3 x8 | VM 100, mapping `gpu-2-amd`: no workload |
| Desktop (7800X3D, 64 GB) | NVIDIA RTX 3090, 24 GB | Not read | Not part of the cluster |

The RX 6800 has its own PCIe switch, so `lspci` shows Gen4 x16 on the GPU itself. Read the link of
the card's upstream port (`09:00.0`) for the real speed.

**What this means for the cluster:**

- One app can use an NVIDIA card at a time. Models that need two cards cannot run: Qwen4 on vLLM,
  Muse Unbound and Strata. See the [GPU scale-swap runbook](../domains/ai-gpu/gpu-scale-swap.md).
- Kubernetes does not offer the RX 6800 to pods. The node loads the `amdgpu` driver from its Talos
  extension and the card has a `/dev/dri` render device, but no AMD device plugin runs.

## Versions

All nine nodes run the same versions.

| Part | Version |
|---|---|
| Talos | 1.15.0 |
| Kubernetes | 1.38.0 |
| Kernel | 7.3.10-talos |
| containerd | 2.3.9 |
| Omni | 1.15.2 |
| NVIDIA driver, GPU worker | 595.112.13 |
| `amdgpu` extension, GPU worker | 20261124-v1.15.0 |
