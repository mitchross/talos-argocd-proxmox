# GPU monitoring with DCGM Exporter

## Overview

NVIDIA's DCGM Exporter feeds GPU metrics into the Prometheus/Grafana stack.

## RTX 3090 sensors

DCGM returns zero for memory temperature on these cards. The ServiceMonitor drops that series for this model.
The GPU Overview dashboard uses `rtx3090_vram_temperature_celsius` and `rtx3090_hotspot_temperature_celsius`.
The legend shows the last, mean and maximum readings over the selected range.

The gpu-thermals DaemonSet reads two registers through read-only PCI sysfs mappings on NVIDIA 10de:2204 only.
It uses the NVIDIA device minor as the GPU label. It requests no GPU, host mount or Linux capability.
The offsets are unofficial. See the [VRAM](https://github.com/olealgoritme/gddr6/blob/586c77ac61ae06a2992bc8e86b9def95c8151e96/lib/src/gddr6.c)
and [hotspot](https://github.com/jjziets/gddr6_temps/blob/4f21c2f6ec7ef9f5d22111810fdf8a33fe410448/nvml_direct_access.c) implementations.

After sync, check for one series per metric per visible card. Compare PCI addresses with DCGM.
Missing readings leave gaps. If no card returns data, the scrape fails.
Check the exporter logs and visibility of /proc/driver/nvidia/gpus and /sys/bus/pci/devices.

## AMD GPU sensors (sysfs)

`gpu-thermals.py` also reads standard read-only `amdgpu` sysfs and `hwmon` files for any AMD display device (`0x1002`, class `0x03xxxx`) bound to the `amdgpu` kernel driver.
Cards not yet bound to `amdgpu` are skipped quietly with zero errors, and no extra DaemonSet, host mount, or Linux capability is needed.

| Metric | Source |
|--------|--------|
| `amdgpu_gpu_busy_percent` | `gpu_busy_percent` |
| `amdgpu_vram_used_bytes` / `amdgpu_vram_total_bytes` | `mem_info_vram_used` / `mem_info_vram_total` |
| `amdgpu_pcie_replay_count` | `pcie_replay_count` |
| `amdgpu_sclk_hz` / `amdgpu_mclk_hz` | Active `*` entry in `pp_dpm_sclk` / `pp_dpm_mclk` |
| `amdgpu_power_usage_watts` | `hwmon/hwmon*/power1_average` (fallback `power1_input`) |
| `amdgpu_edge_temperature_celsius` / `amdgpu_hotspot_temperature_celsius` / `amdgpu_vram_temperature_celsius` | `hwmon/hwmon*/temp*_label` (`edge`, `junction`, `mem`) |

Each series carries `gpu="amdN"`, `pci_bus_id`, and `modelName` (e.g. `AMD Radeon RX 6800` for Navi 21 `0x73bf` rev `0xc3`).
`GPU Overview` unions NVIDIA DCGM and AMD sysfs metrics without `vector(0)` so cards appear automatically once bound.
Pod ownership and cumulative energy remain NVIDIA DCGM-only (sysfs exposes card-level metrics and instantaneous power).

## Components added

### 1. DCGM Exporter (`dcgm-exporter.yaml`)

A DaemonSet in the `prometheus-stack` namespace. It runs on GPU nodes only and listens on port 9400. It exports GPU utilization, memory, temperature, power and related metrics.

### 2. ServiceMonitor (`custom-servicemonitors.yaml`)

`dcgm-exporter-metrics` scrapes the DCGM Exporter service every 15s.

### 3. GPU alerts (`gpu-alerts.yaml`)
- High/Critical GPU utilization (90%/95%)
- High/Critical memory usage (85%/95%)
- High/Critical temperature (80°C/90°C)
- High power draw (>400W)
- GPU down/unavailable alerts
- Low clock speed warnings

### 4. Grafana dashboard (`dashboards/ai/gpu-overview.json`)

Dashboard UID `gpu-overview`, in the Grafana folder AI. It shows per-card utilization, VRAM, temperature, power against the 200 W cap, clocks,
PCIe link retries, and which pod holds each card.

The DCGM charts show the GPU number and the first eight digits of the physical card UUID.
The retry panel sums the 24-hour increases by full UUID and shows only cards reporting now.
The separate VRAM and hotspot sensors report GPU numbers without UUIDs.

### 5. nvidia_gpu_exporter trial (`monitoring/metrics/nvidia-gpu-exporter/`)

A lighter exporter running next to DCGM. It adds VRAM per process (`nvidia_smi_compute_app_used_memory_bytes`) and XID error counters. Its upstream Grafana dashboards are disabled in favor of `GPU Overview`. If it proves itself, remove `dcgm-exporter.yaml` and move `gpu-overview.json` and the alerts to `nvidia_smi_*` metrics.

## Key metrics

| Metric | Description |
|--------|-------------|
| `DCGM_FI_DEV_GPU_UTIL` | GPU utilization percentage |
| `DCGM_FI_DEV_FB_USED` | GPU memory used (bytes) |
| `DCGM_FI_DEV_FB_TOTAL` | GPU memory total (bytes) |
| `DCGM_FI_DEV_GPU_TEMP` | GPU temperature (°C) |
| `DCGM_FI_DEV_POWER_USAGE` | Power consumption (watts) |
| `DCGM_FI_DEV_SM_CLOCK` | Streaming Multiprocessor clock (MHz) |
| `DCGM_FI_DEV_MEM_CLOCK` | Memory clock (MHz) |

## Quick commands

### Check GPU metrics
```bash
# Port forward to DCGM exporter
kubectl port-forward -n prometheus-stack svc/dcgm-exporter 9400:9400

# View raw metrics
curl localhost:9400/metrics | grep DCGM_FI_DEV
```

### Access Grafana dashboard
1. Open Grafana
2. Navigate to **Dashboards**
3. Open the AI folder, then GPU Overview
4. Or use the direct URL: `/d/gpu-overview`

### Deploy changes
```bash
# Deploy monitoring stack with GPU monitoring
kubectl apply -k monitoring/metrics/prometheus-stack/
```

### Troubleshooting
```bash
# Check DCGM exporter status
kubectl get pods -n prometheus-stack -l app.kubernetes.io/name=dcgm-exporter

# View DCGM logs
kubectl logs -n prometheus-stack -l app.kubernetes.io/name=dcgm-exporter

# Check if metrics are being scraped
kubectl exec -n prometheus-stack deployment/kube-prometheus-stack-prometheus -- \
  promtool query instant 'up{job="dcgm-exporter-metrics"}'
```

## Notes
- DCGM requires privileged containers and GPU nodes. The `prometheus-stack` namespace is already set up for this.
- Prometheus scrapes metrics every 15 seconds.
- The dashboard refreshes every 30 seconds.
- Alert thresholds suit typical GPU workloads.
- DCGM supports NVIDIA GPUs only. 