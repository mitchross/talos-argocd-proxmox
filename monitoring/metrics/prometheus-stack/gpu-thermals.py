"""Read GA102 temperature registers for the RTX 3090. See GPU-MONITORING.md."""

import mmap
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path


def register(resource, offset):
    page, index = divmod(offset, mmap.PAGESIZE)
    with mmap.mmap(resource.fileno(), mmap.PAGESIZE, prot=mmap.PROT_READ,
                   offset=page * mmap.PAGESIZE) as mapping:
        with memoryview(mapping).cast("I") as words:
            return words[index // 4]


def metrics():
    for info in Path("/proc/driver/nvidia/gpus").glob("*/information"):
        bus = info.parent.name
        device = Path("/sys/bus/pci/devices") / bus
        try:
            if device.joinpath("vendor").read_text().strip() != "0x10de":
                continue
            if device.joinpath("device").read_text().strip() != "0x2204":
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
