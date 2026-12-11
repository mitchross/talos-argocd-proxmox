#!/usr/bin/env python3
"""S3610 (etcd disk) bench on a scratch LV on .21, with an etcd WAL fsync p99 watchdog."""
import json, os, subprocess, threading, time, urllib.parse
os.environ.setdefault("OUT", os.path.join(os.path.dirname(os.path.abspath(__file__)), "s3610-results-2.jsonl"))
import run

LV, VG, MNT = "disk-bench", "hp-sff-cp", "/mnt/disk-bench"
LIMIT_S = 0.025
H21 = run.Ssh("root@192.168.10.21")
Q = "histogram_quantile(0.99,sum(rate(etcd_disk_wal_fsync_duration_seconds_bucket[1m]))by(le))"
URL = ("/api/v1/namespaces/prometheus-stack/services/http:kube-prometheus-stack-prometheus:9090/proxy/api/v1/query?query="
       + urllib.parse.quote(Q))

def p99():
    j = json.loads(run.sh(["kubectl", "get", "--raw", URL], timeout=15))
    r = j["data"]["result"]
    return float(r[0]["value"][1]) if r else None

stop = threading.Event()
def watchdog():
    peak = 0.0
    while not stop.is_set():
        try:
            v = p99()
            if v is not None:
                peak = max(peak, v)
                if v > LIMIT_S:
                    subprocess.run(["ssh", "root@192.168.10.21", "pkill -x fio"], capture_output=True)
                    run.emit(kind="etcd-abort", target="sff-s3610", p99_s=v)
        except Exception as e:
            run.emit(kind="watchdog-error", error=str(e)[:200])
        if stop.wait(5): break
    run.emit(kind="etcd-peak", target="sff-s3610", p99_s=peak)

def setup():
    if subprocess.run(["ssh", "root@192.168.10.21", f"lvs {VG}/{LV}"], capture_output=True).returncode == 0:
        raise RuntimeError("refusing existing LV " + LV)
    H21.run(f"lvcreate -q -y -L 20G -n {LV} {VG} && mkfs.ext4 -q /dev/{VG}/{LV} && mkdir -p {MNT} && mount /dev/{VG}/{LV} {MNT}", timeout=180)
    run.emit(kind="lv-created", target="sff-s3610", lvs=H21.run(f"lvs {VG}"))

def teardown():
    H21.run(f"umount {MNT} && rmdir {MNT} && lvremove -q -y {VG}/{LV}", timeout=120)
    run.emit(kind="lv-removed", target="sff-s3610", lvs=H21.run(f"lvs {VG}"))

_safety = run.safety
def gated_safety(lane, temps_from=None):
    # Start a run only after etcd has recovered from the previous one.
    for _ in range(60):
        v = p99()
        if v is not None and v < 0.010: break
        time.sleep(10)
    else:
        raise RuntimeError(f"etcd p99 stayed above 10 ms: {v}")
    time.sleep(30)
    return _safety(lane, temps_from)
run.safety = gated_safety

if __name__ == "__main__":
    run.BASE_FAULTED = run.longhorn_faulted()
    run.emit(kind="preflight", etcd_p99_s=p99(), limit_s=LIMIT_S)
    t = dict(id="sff-s3610", ex=H21, dir=MNT + "/bench", setup=setup, teardown=teardown,
             temps=(H21, ["disk/by-id/ata-INTEL_SSDSC2BX400G4R_BTHC650308T8400VGN"]),
             meta=dict(host="192.168.10.21", path=f"{MNT} (scratch LV in {VG}, ext4)", via="ssh",
                       disk="Intel DC S3610 400GB (etcd disk)", cls="enterprise PLP"))
    w = threading.Thread(target=watchdog); w.start()
    try:
        run.bench("hp-sff", t)
    finally:
        stop.set(); w.join()
        run.emit(kind="all-done", etcd_p99_after_s=p99())
