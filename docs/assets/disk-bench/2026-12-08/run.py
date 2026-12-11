#!/usr/bin/env python3
"""Disk bench 2026-12-08: fio profiles A-E x3 on every lab disk, one lane per physical box."""
import json, subprocess, threading, time, datetime, sys, os

RUN = "disk-bench-20261208"
IMAGE = "ghcr.io/mitchross/fio:3.39@sha256:192fc725ba37bd168e396db02e1e4f8f545bdaceb5ef3f88c377d57b48b4100e"
NS = "storage-bench"
OUT = os.environ.get("OUT") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "results.jsonl")
RUNS = int(os.environ.get("RUNS", "3"))
PROFILES = os.environ.get("PROFILES", "c-bulkwrite d-bulkread b-randread a-commit e-smallfiles").split()
ONLY = os.environ.get("ONLY")  # comma list of target ids, for smoke tests
NAS = "truenas_admin@192.168.10.133"
NAS_DISKS = "sda sdb sdc sdd sde sdf sdg sdh sdi sdj sdk sdl".split()

JOBS = {
 "a-commit": "[global]\nfilename={d}/fio.dat\nsize=8g\n[a-commit]\nrw=randwrite\nbs=4k\niodepth=1\nfsync=1\nruntime=30\ntime_based=1\n",
 "b-randread": "[global]\nfilename={d}/fio.dat\nsize=8g\nioengine=libaio\ndirect=1\n[b-randread]\nrw=randread\nbs=4k\niodepth=32\nruntime=30\ntime_based=1\n",
 "c-bulkwrite": "[global]\nfilename={d}/fio.dat\nsize=8g\nioengine=libaio\ndirect=1\n[c-bulkwrite]\nrw=write\nbs=1m\niodepth=8\nend_fsync=1\nruntime=170\n",
 "d-bulkread": "[global]\nfilename={d}/fio.dat\nsize=8g\nioengine=libaio\ndirect=1\n[d-bulkread]\nrw=read\nbs=1m\niodepth=8\nruntime=170\n",
 "e-smallfiles": "[global]\ndirectory={d}/small\n[e-smallfiles]\nnrfiles=20000\nfilesize=16k\nrw=write\nbs=16k\ncreate_on_open=1\nfsync_on_close=1\nopenfiles=64\nruntime=170\n",
}

lock = threading.Lock()
def emit(**kw):
    kw["utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    with lock, open(OUT, "a") as f:
        f.write(json.dumps(kw) + "\n")
    if kw["kind"] != "fio":
        print(json.dumps({k: v for k, v in kw.items() if k != "fio"})[:300], flush=True)

def sh(args, inp=None, timeout=60):
    p = subprocess.run(args, input=inp, capture_output=True, text=True, timeout=timeout)
    if p.returncode:
        raise RuntimeError(f"{args[:4]} rc={p.returncode}: {p.stderr[-400:]}{p.stdout[-200:]}")
    return p.stdout

# ---- executors: run a shell snippet where the scratch dir lives ----
class Ssh:
    def __init__(s, dest, sudo=False): s.dest, s.sudo = dest, sudo
    def run(s, cmd, inp=None, timeout=60):
        pre = "sudo -n " if s.sudo else ""
        return sh(["ssh", "-o", "BatchMode=yes", s.dest, f"{pre}sh -c {json.dumps(cmd)}"], inp, timeout)

class Pod:
    def __init__(s, name): s.name = name
    def run(s, cmd, inp=None, timeout=60):
        return sh(["kubectl", "-n", NS, "exec", "-i", s.name, "--", "sh", "-c", cmd], inp, timeout)

def pod_manifest(name, node, hostpath):
    vol = ({"name": "d", "hostPath": {"path": hostpath, "type": "DirectoryOrCreate"}} if hostpath
           else {"name": "d", "emptyDir": {"sizeLimit": "20Gi"}})
    return {"apiVersion": "v1", "kind": "Pod",
            "metadata": {"name": name, "namespace": NS, "labels": {"app": RUN}},
            "spec": {"nodeName": node, "restartPolicy": "Never", "terminationGracePeriodSeconds": 5,
                     "tolerations": [{"operator": "Exists"}],
                     "containers": [{"name": "fio", "image": IMAGE, "command": ["sleep", "infinity"],
                                     "securityContext": {"runAsUser": 0},
                                     "resources": {"requests": {"cpu": "2", "memory": "2Gi"},
                                                   "limits": {"cpu": "2", "memory": "2Gi"}},
                                     "volumeMounts": [{"name": "d", "mountPath": "/data"}]}],
                     "volumes": [vol]}}

# ---- safety ----
def longhorn_faulted():
    j = json.loads(sh(["kubectl", "-n", "longhorn-system", "get", "volumes.longhorn.io", "-o", "json"]))
    return sorted(v["metadata"]["name"] for v in j["items"] if v.get("status", {}).get("robustness") == "faulted")

BASE_FAULTED = None
def safety(lane, temps_from=None):
    f = longhorn_faulted()
    if set(f) - set(BASE_FAULTED):
        raise RuntimeError(f"new faulted Longhorn volume: {set(f)-set(BASE_FAULTED)}")
    temps = {}
    if temps_from:
        ex, disks = temps_from
        for d in disks:
            try:
                j = json.loads(ex.run(f"smartctl -A -j /dev/{d} || true", timeout=20))
                temps[d] = j.get("temperature", {}).get("current")
            except Exception:
                temps[d] = None
        hot = {d: t for d, t in temps.items() if t is not None and t >= 60}
        if hot:
            raise RuntimeError(f"disk at 60 C or more: {hot}")
    return temps

def nas_health():
    out = Ssh(NAS, sudo=True).run("zpool status -x").strip()
    if out != "all pools are healthy":
        raise RuntimeError("pool health: " + out)

# ---- one target ----
def bench(lane, t):
    tid = t["id"]; ex = t["ex"]; d = t["dir"]
    emit(kind="target-start", lane=lane, target=tid, **t["meta"])
    try:
        if t.get("setup"): t["setup"]()
        ex.run(f"mkdir -p {d} && rm -rf {d}/small {d}/fio.dat && df -k {d} | tail -1", timeout=60)
        for p in PROFILES:
            for i in range(1, RUNS + 1):
                temps = safety(lane, t.get("temps"))
                if t.get("nas"): nas_health()
                if p == "e-smallfiles":
                    ex.run(f"rm -rf {d}/small && mkdir -p {d}/small", timeout=120)
                start = time.time()
                try:
                    raw = ex.run("timeout 180 fio --output-format=json -", JOBS[p].format(d=d), timeout=240)
                    j = json.loads(raw[raw.index("{"):])
                    emit(kind="fio", lane=lane, target=tid, profile=p, run=i, wall_s=round(time.time() - start, 1),
                         temps_before=temps, fio_version=j.get("fio version"), job=j["jobs"][0])
                except Exception as e:
                    emit(kind="run-error", lane=lane, target=tid, profile=p, run=i,
                         wall_s=round(time.time() - start, 1), error=str(e)[:300])
                    break  # later runs of this profile are skipped, as on Nov 11
        emit(kind="target-done", lane=lane, target=tid)
    except Exception as e:
        emit(kind="target-error", lane=lane, target=tid, error=str(e)[:500])
        raise
    finally:
        try: ex.run(f"rm -rf {d}/small {d}/fio.dat; rmdir {d} 2>/dev/null; true", timeout=300)
        except Exception as e: emit(kind="cleanup-error", lane=lane, target=tid, error=str(e)[:300])
        if t.get("teardown"):
            try: t["teardown"]()
            except Exception as e: emit(kind="cleanup-error", lane=lane, target=tid, error=str(e)[:300])

# ---- targets ----
def pod_target(tid, node, hostpath, meta, temps=None):
    name = f"{RUN}-{tid}"
    def setup():
        sh(["kubectl", "apply", "-f", "-"], json.dumps(pod_manifest(name, node, hostpath)))
        sh(["kubectl", "-n", NS, "wait", "--for=condition=Ready", f"pod/{name}", "--timeout=300s"], timeout=320)
    def teardown():
        sh(["kubectl", "-n", NS, "delete", "pod", name, "--wait=true", "--timeout=120s"], timeout=150)
    return dict(id=tid, ex=Pod(name), dir=(f"/data/{RUN}" if hostpath else "/data"), setup=setup, teardown=teardown,
                temps=temps, meta=dict(node=node, path=hostpath or "emptyDir (/var)", via="pod", **meta))

def host_target(tid, ip, meta, temps_disks):
    ex = Ssh(f"root@{ip}")
    return dict(id=tid, ex=ex, dir=f"/var/tmp/{RUN}", temps=(ex, temps_disks),
                meta=dict(host=ip, path=f"/var/tmp/{RUN} (host root ext4)", via="ssh", **meta))

def nas_target(pool, meta):
    ds = f"{pool}/{RUN}"; ex = Ssh(NAS, sudo=True)
    def setup():
        if subprocess.run(["ssh", NAS, f"zfs list -H {ds}"], capture_output=True).returncode == 0:
            raise RuntimeError("refusing existing dataset " + ds)
        cfg = dict(name=ds, type="FILESYSTEM", compression="OFF", atime="OFF", sync="STANDARD",
                   recordsize="128K", quota=12 * 2**30)
        sh(["ssh", NAS, "midclt call pool.dataset.create " + json.dumps(json.dumps(cfg))])
        ex.run(f"zfs set primarycache=metadata secondarycache=none {ds}")
        emit(kind="dataset-created", target=pool, props=ex.run(f"zfs get -Hp compression,sync,recordsize,primarycache,quota,direct {ds}"))
    def teardown():
        sh(["ssh", NAS, "midclt call pool.dataset.delete " + json.dumps(json.dumps(ds))], timeout=120)
        emit(kind="dataset-deleted", target=pool)
    return dict(id=f"nas-{pool}", ex=ex, dir=f"/mnt/{ds}", setup=setup, teardown=teardown, nas=True,
                temps=(ex, NAS_DISKS), meta=dict(host="192.168.10.133", path=f"/mnt/{ds}", via="ssh", pool=pool, **meta))

H14 = Ssh("root@192.168.10.14"); H20 = Ssh("root@192.168.10.20"); H21 = Ssh("root@192.168.10.21")
GPU = "talos-prod-cluster-v2-gpu-workers-jxfkdr"; SFF = "talos-prod-cluster-v2-hp-sff-workers-h76ncc"
MICRO = "talos-prod-cluster-v2-hp-micro-workers-pstbbd"
LANES = {
 "threadripper": [
   pod_target("gpu-ssd-flash", GPU, "/var/mnt/longhorn-ssd-flash", dict(disk="2x HPE MK000480GWCEV mdadm mirror", cls="enterprise PLP"), (H14, ["sdb", "sdc"])),
   pod_target("gpu-bulk", GPU, "/var/mnt/longhorn-gpu-bulk", dict(disk="PNY CS900 1TB (…1BD)", cls="consumer SATA"), (H14, ["sda"])),
   # The VG names are swapped: nvme1-vmstore (model cache) lives on host nvme0n1.
   pod_target("gpu-ai-model-cache", GPU, "/var/mnt/ai-model-cache", dict(disk="EDILOCA EN605 512GB nvme1", cls="consumer NVMe"), (H14, ["nvme0n1"])),
   pod_target("gpu-emptydir", GPU, None, dict(disk="EDILOCA EN605 512GB nvme0", cls="consumer NVMe"), (H14, ["nvme1n1"])),
   host_target("pve14-root", "192.168.10.14", dict(disk="PNY CS900 1TB (…1BD)", cls="consumer SATA"), ["sda"]),
 ],
 "hp-sff": [
   pod_target("sff-hp-sff-ssd", SFF, "/var/mnt/longhorn-hp-sff-ssd", dict(disk="PNY CS900 1TB (…01C1)", cls="consumer SATA"), (H21, ["sda", "sdc"])),
   pod_target("sff-hp-sff-ssd2", SFF, "/var/mnt/longhorn-hp-sff-ssd2", dict(disk="PNY CS900 1TB (…01C5)", cls="consumer SATA"), (H21, ["sda", "sdc"])),
   host_target("pve21-root", "192.168.10.21", dict(disk="PNY CS900 1TB (…01C1)", cls="consumer SATA"), ["sda", "sdc"]),
 ],
 "hp-micro": [
   pod_target("micro-hp-micro-ssd", MICRO, "/var/mnt/longhorn-hp-micro-ssd", dict(disk="PNY CS900 1TB (…01C6)", cls="consumer SATA"), (H20, ["sda"])),
   pod_target("micro-emptydir", MICRO, None, dict(disk="SK hynix BC501 256GB", cls="consumer NVMe"), (H20, ["nvme0n1"])),
   host_target("pve20-root", "192.168.10.20", dict(disk="SK hynix BC501 256GB", cls="consumer NVMe"), ["nvme0n1"]),
 ],
 "asus-nuc": [
   pod_target("nuc-asus-nuc-ssd", "asus-nuc-gen13", "/var/mnt/longhorn-asus-nuc-ssd", dict(disk="Intel DC S3700 400GB", cls="enterprise PLP")),
   pod_target("nuc-emptydir", "asus-nuc-gen13", None, dict(disk="Kingston OM8TAP4512K1 512GB", cls="consumer NVMe")),
 ],
 "dell-ultra": [
   pod_target("dell-dell-ultra-ssd", "mini-pc-dell-ultra-worker", "/var/mnt/longhorn-dell-ultra-ssd", dict(disk="APPLE SSD SM0256", cls="consumer SATA")),
   pod_target("dell-emptydir", "mini-pc-dell-ultra-worker", None, dict(disk="KIOXIA BG7 256GB", cls="consumer NVMe")),
 ],
 "gen12": [pod_target("gen12-emptydir", "hp-elite-gen12", None, dict(disk="Samsung MZVL2256 256GB", cls="consumer NVMe"))],
 "gen13": [pod_target("gen13-emptydir", "hp-elite-gen13", None, dict(disk="WD PC SN530 256GB", cls="consumer NVMe")),
            pod_target("gen13-660p", "hp-elite-gen13", "/var/mnt/longhorn-hp-elite-nvme", dict(disk="Intel 660p 512GB (worn QLC)", cls="consumer QLC NVMe"))],
 "nas": [
   nas_target("vm-ssd", dict(disk="mirror: Samsung 850 EVO 500GB + P3-512", cls="consumer SATA")),
   nas_target("ai-pool", dict(disk="stripe: 3 consumer SATA SSDs", cls="consumer SATA")),
   nas_target("BigTank", dict(disk="2x mirror of HGST/Seagate 10TB HDD", cls="HDD")),
   nas_target("Backup10T", dict(disk="1x 10TB HDD", cls="HDD")),
   pod_target("tn01-truenas-ssd", "truenas-worker-01", "/var/mnt/longhorn-truenas-ssd", dict(disk="vm-ssd zvol (850 EVO + P3-512 mirror)", cls="consumer SATA"), (Ssh(NAS, sudo=True), NAS_DISKS)),
 ],
}

def lane_run(name, targets):
    for t in targets:
        if ONLY and t["id"] not in ONLY.split(","): continue
        try: bench(name, t)
        except Exception as e:
            emit(kind="lane-stopped", lane=name, error=str(e)[:300]); return

if __name__ == "__main__":
    BASE_FAULTED = longhorn_faulted()
    emit(kind="preflight", runs=RUNS, profiles=PROFILES, image=IMAGE, faulted_baseline=BASE_FAULTED, only=ONLY)
    ths = [threading.Thread(target=lane_run, args=(n, ts)) for n, ts in LANES.items()]
    for th in ths: th.start()
    for th in ths: th.join()
    emit(kind="all-done")
