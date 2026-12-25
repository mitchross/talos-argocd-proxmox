"""Unit tests for NVIDIA + AMD sysfs parsing in gpu-thermals.py and GPU Overview JSON."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
MOD_PATH = ROOT / "monitoring/metrics/prometheus-stack/gpu-thermals.py"
DASH_PATH = ROOT / "monitoring/metrics/prometheus-stack/dashboards/ai/gpu-overview.json"

spec = importlib.util.spec_from_file_location("gpu_thermals", MOD_PATH)
gpu_thermals = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gpu_thermals)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _make_amd_device(
    root: Path,
    bus: str,
    *,
    vendor: str = "0x1002",
    device_id: str = "0x73bf",
    revision: str = "0xc3",
    pci_class: str = "0x030000",
    driver_name: str | None = "amdgpu",
) -> Path:
    dev = root / bus
    dev.mkdir(parents=True, exist_ok=True)
    _write(dev / "vendor", vendor + "\n")
    _write(dev / "device", device_id + "\n")
    _write(dev / "revision", revision + "\n")
    _write(dev / "class", pci_class + "\n")
    if driver_name:
        target = root / "_drivers" / driver_name
        target.mkdir(parents=True, exist_ok=True)
        (dev / "driver").symlink_to(target)
    return dev


def _parse_metrics(lines: list[str]) -> list[tuple[str, str, float]]:
    out = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        name_labels, value = line.rsplit(" ", 1)
        name, rest = name_labels.split("{", 1)
        labels = rest.rstrip("}")
        out.append((name, labels, float(value)))
    return out


class GpuThermalsAmdTests(unittest.TestCase):
    def test_unbound_and_audio_devices_are_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            pci = Path(tmp) / "pci"
            _make_amd_device(pci, "0000:02:00.0", driver_name=None)
            _make_amd_device(pci, "0000:02:00.1", pci_class="0x040300", driver_name="snd_hda_intel")
            self.assertEqual(list(gpu_thermals.amdgpu_metrics(sys_pci=pci)), [])

    def test_bound_rx6800_emits_all_ten_metrics(self):
        with tempfile.TemporaryDirectory() as tmp:
            pci = Path(tmp) / "pci"
            dev = _make_amd_device(pci, "0000:02:00.0")
            _write(dev / "gpu_busy_percent", "42\n")
            _write(dev / "mem_info_vram_used", "8589934592\n")
            _write(dev / "mem_info_vram_total", "17179869184\n")
            _write(dev / "pcie_replay_count", "3\n")
            _write(dev / "pp_dpm_sclk", "0: 500Mhz \n1: 1850Mhz *\n2: 2105Mhz \n")
            _write(dev / "pp_dpm_mclk", "0: 96Mhz \n3: 1000Mhz *\n")
            hwmon = dev / "hwmon" / "hwmon3"
            _write(hwmon / "power1_average", "112500000\n")
            _write(hwmon / "temp1_label", "edge\n")
            _write(hwmon / "temp1_input", "54000\n")
            _write(hwmon / "temp2_label", "junction\n")
            _write(hwmon / "temp2_input", "67000\n")
            _write(hwmon / "temp3_label", "mem\n")
            _write(hwmon / "temp3_input", "62000\n")

            parsed = dict(
                (name, (labels, val))
                for name, labels, val in _parse_metrics(list(gpu_thermals.amdgpu_metrics(sys_pci=pci)))
            )
            self.assertEqual(len(parsed), 10)
            expected_labels = 'gpu="amd0",pci_bus_id="0000:02:00.0",modelName="AMD Radeon RX 6800"'
            for metric, expected_val in (
                ("amdgpu_gpu_busy_percent", 42.0),
                ("amdgpu_vram_used_bytes", 8589934592.0),
                ("amdgpu_vram_total_bytes", 17179869184.0),
                ("amdgpu_pcie_replay_count", 3.0),
                ("amdgpu_sclk_hz", 1850_000_000.0),
                ("amdgpu_mclk_hz", 1000_000_000.0),
                ("amdgpu_power_usage_watts", 112.5),
                ("amdgpu_edge_temperature_celsius", 54.0),
                ("amdgpu_hotspot_temperature_celsius", 67.0),
                ("amdgpu_vram_temperature_celsius", 62.0),
            ):
                self.assertIn(metric, parsed)
                self.assertEqual(parsed[metric][0], expected_labels)
                self.assertAlmostEqual(parsed[metric][1], expected_val)

    def test_power_input_fallback_and_missing_mem_sensor(self):
        with tempfile.TemporaryDirectory() as tmp:
            pci = Path(tmp) / "pci"
            dev = _make_amd_device(pci, "0000:02:00.0", device_id="0x73bf", revision="0xc1")
            _write(dev / "gpu_busy_percent", "10\n")
            hwmon = dev / "hwmon" / "hwmon1"
            _write(hwmon / "power1_input", "35000000\n")
            _write(hwmon / "temp1_input", "41000\n")

            parsed = dict(
                (name, (labels, val))
                for name, labels, val in _parse_metrics(list(gpu_thermals.amdgpu_metrics(sys_pci=pci)))
            )
            self.assertIn("amdgpu_gpu_busy_percent", parsed)
            self.assertIn("amdgpu_power_usage_watts", parsed)
            self.assertAlmostEqual(parsed["amdgpu_power_usage_watts"][1], 35.0)
            self.assertIn("amdgpu_edge_temperature_celsius", parsed)
            self.assertAlmostEqual(parsed["amdgpu_edge_temperature_celsius"][1], 41.0)
            self.assertNotIn("amdgpu_vram_temperature_celsius", parsed)
            self.assertIn('modelName="AMD Radeon RX 6800 XT"', parsed["amdgpu_gpu_busy_percent"][0])


class GpuOverviewDashboardTests(unittest.TestCase):
    def test_dashboard_includes_all_amd_metrics_without_vector_zero(self):
        text = DASH_PATH.read_text()
        data = json.loads(text)
        self.assertIsNone(data["id"])
        self.assertFalse(data["editable"])
        self.assertNotIn("vector(0)", text)
        for metric in (
            "amdgpu_gpu_busy_percent",
            "amdgpu_vram_used_bytes",
            "amdgpu_vram_total_bytes",
            "amdgpu_power_usage_watts",
            "amdgpu_edge_temperature_celsius",
            "amdgpu_hotspot_temperature_celsius",
            "amdgpu_vram_temperature_celsius",
            "amdgpu_pcie_replay_count",
            "amdgpu_sclk_hz",
            "amdgpu_mclk_hz",
        ):
            self.assertIn(metric, text, f"missing {metric} in gpu-overview.json")
        for panel in data["panels"]:
            for target in panel.get("targets", []):
                self.assertEqual(target["datasource"], {"type": "prometheus", "uid": "prometheus"})


if __name__ == "__main__":
    unittest.main()
