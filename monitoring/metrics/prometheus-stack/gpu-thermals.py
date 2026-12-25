"""Read GA102 temperature registers and amdgpu sysfs telemetry. See GPU-MONITORING.md."""

import mmap
import re
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

NAVI21_MODELS = {
    ("0x73bf", "0xc3"): "AMD Radeon RX 6800",
    ("0x73bf", "0xc1"): "AMD Radeon RX 6800 XT",
    ("0x73bf", "0xc0"): "AMD Radeon RX 6900 XT",
}
ACTIVE_CLOCK_RE = re.compile(r"(\d+)\s*Mhz\s*\*", re.IGNORECASE)
TEMP_LABEL_METRICS = {
    "edge": "amdgpu_edge_temperature_celsius",
    "junction": "amdgpu_hotspot_temperature_celsius",
    "mem": "amdgpu_vram_temperature_celsius",
}


def register(resource, offset):
    page, index = divmod(offset, mmap.PAGESIZE)
    with mmap.mmap(resource.fileno(), mmap.PAGESIZE, prot=mmap.PROT_READ,
                   offset=page * mmap.PAGESIZE) as mapping:
        with memoryview(mapping).cast("I") as words:
            return words[index // 4]


def _escape_label(value):
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _read_text(path):
    try:
        return path.read_text().strip()
    except OSError:
        return None


def _amdgpu_model_name(device):
    product = _read_text(device / "product_name")
    if product:
        return product
    dev_id = (_read_text(device / "device") or "").lower()
    rev = (_read_text(device / "revision") or "").lower()
    return NAVI21_MODELS.get((dev_id, rev), f"AMD Radeon {dev_id or 'unknown'}")


def _read_active_clock_hz(path):
    text = _read_text(path)
    if not text:
        return None
    match = ACTIVE_CLOCK_RE.search(text)
    if not match:
        return None
    return int(match.group(1)) * 1_000_000


def nvidia_metrics(nvidia_proc=Path("/proc/driver/nvidia/gpus"),
                   sys_pci=Path("/sys/bus/pci/devices")):
    for info in nvidia_proc.glob("*/information"):
        bus = info.parent.name
        device = sys_pci / bus
        try:
            if _read_text(device / "vendor") != "0x10de":
                continue
            if _read_text(device / "device") != "0x2204":
                continue
            fields = dict(line.split(":", 1) for line in info.read_text().splitlines() if ":" in line)
            gpu = int(fields["Device Minor"])
            with (device / "resource0").open("rb", buffering=0) as resource:
                vram = (register(resource, 0xE2A8) & 0xFFF) >> 5
                hotspot = (register(resource, 0x2046C) >> 8) & 0xFF
            for sensor, temp in (("vram", vram), ("hotspot", hotspot)):
                if 0 < temp < 127:
                    yield f'rtx3090_{sensor}_temperature_celsius{{gpu="{gpu}",pci_bus_id="{bus}"}} {temp}\n'
        except (OSError, KeyError, ValueError) as error:
            print(bus, error, file=sys.stderr)


def amdgpu_metrics(sys_pci=Path("/sys/bus/pci/devices")):
    if not sys_pci.is_dir():
        return
    idx = 0
    for device in sorted(sys_pci.iterdir()):
        if (_read_text(device / "vendor") or "").lower() != "0x1002":
            continue
        if not (_read_text(device / "class") or "").lower().startswith("0x03"):
            continue
        driver = device / "driver"
        try:
            if not driver.is_symlink() or driver.resolve().name != "amdgpu":
                continue
        except OSError:
            continue

        model = _escape_label(_amdgpu_model_name(device))
        bus = _escape_label(device.name)
        labels = f'gpu="amd{idx}",pci_bus_id="{bus}",modelName="{model}"'
        idx += 1

        for filename, metric in (
            ("gpu_busy_percent", "amdgpu_gpu_busy_percent"),
            ("mem_info_vram_used", "amdgpu_vram_used_bytes"),
            ("mem_info_vram_total", "amdgpu_vram_total_bytes"),
            ("pcie_replay_count", "amdgpu_pcie_replay_count"),
        ):
            raw = _read_text(device / filename)
            if raw is not None:
                try:
                    yield f"{metric}{{{labels}}} {int(raw)}\n"
                except ValueError:
                    pass

        for filename, metric in (
            ("pp_dpm_sclk", "amdgpu_sclk_hz"),
            ("pp_dpm_mclk", "amdgpu_mclk_hz"),
        ):
            hz = _read_active_clock_hz(device / filename)
            if hz is not None:
                yield f"{metric}{{{labels}}} {hz}\n"

        hwmon_dirs = sorted((device / "hwmon").glob("hwmon*")) if (device / "hwmon").is_dir() else []
        if not hwmon_dirs:
            continue
        hwmon = hwmon_dirs[0]

        for power_file in ("power1_average", "power1_input"):
            raw = _read_text(hwmon / power_file)
            if raw is not None:
                try:
                    yield f"amdgpu_power_usage_watts{{{labels}}} {int(raw) / 1_000_000.0:.3f}\n"
                    break
                except ValueError:
                    pass

        label_files = sorted(hwmon.glob("temp*_label"))
        if label_files:
            for label_file in label_files:
                sensor = (_read_text(label_file) or "").lower()
                metric = TEMP_LABEL_METRICS.get(sensor)
                if not metric:
                    continue
                input_file = hwmon / label_file.name.replace("_label", "_input")
                raw = _read_text(input_file)
                if raw is None:
                    continue
                try:
                    temp = int(raw) / 1000.0
                except ValueError:
                    continue
                if 0 < temp < 150:
                    yield f"{metric}{{{labels}}} {temp:.3f}\n"
        else:
            raw = _read_text(hwmon / "temp1_input")
            if raw is not None:
                try:
                    temp = int(raw) / 1000.0
                    if 0 < temp < 150:
                        yield f"amdgpu_edge_temperature_celsius{{{labels}}} {temp:.3f}\n"
                except ValueError:
                    pass


def metrics(nvidia_proc=Path("/proc/driver/nvidia/gpus"),
            sys_pci=Path("/sys/bus/pci/devices")):
    yield from nvidia_metrics(nvidia_proc=nvidia_proc, sys_pci=sys_pci)
    yield from amdgpu_metrics(sys_pci=sys_pci)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/metrics":
            self.send_error(404)
            return
        body = "".join(metrics()).encode()
        self.send_response(200 if body else 503)
        self.send_header("Content-Type", "text/plain; version=0.0.4")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_request(self, code="-", size="-"):
        if code != 200:
            super().log_request(code, size)


if __name__ == "__main__":
    HTTPServer(("", 9401), Handler).serve_forever()
