"""Offline checks. No cluster, disk or Loki access."""
import contextlib
import io
import json
import runpy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

bench = runpy.run_path(str(Path(__file__).with_name("miroir-bench.py")))
NODES = ["lab-a", "lab-b", "lab-c"]
NS = {"metadata": {"uid": "ok", "labels": {"storage.vanillax.dev/disposable": "true"}}}
WORKERS = [{"metadata": {"name": name, "labels": {"kubernetes.io/hostname": name}}} for name in NODES]


class Benchmark(unittest.TestCase):
    def test_lab_only(self):
        check = bench["check_lab"]
        check(NS, WORKERS, NODES, "ok")
        for workers, uid in [(WORKERS, "wrong"), (WORKERS + [{"metadata": {"name": "prod"}}], "ok")]:
            with self.assertRaises(RuntimeError):
                check(NS, workers, NODES, uid)
        with self.assertRaises(RuntimeError):
            check({"metadata": {"uid": "ok"}}, WORKERS, NODES, "ok")

    def test_run(self):
        objects = {}
        actions = []

        def kubectl(argv, input, **kwargs):
            self.assertEqual(argv[:7], ["kubectl", "--kubeconfig", "test", "--context",
                                         "miroir-lab", "-n", "miroir-lab"])
            cmd, *args = argv[7:]
            actions.append(cmd)
            if cmd == "create":
                obj = json.loads(input)
                name = obj["metadata"]["generateName"] + str(len(actions))
                obj["metadata"].update(name=name, uid=name)
                objects[name] = obj
                return json.dumps(obj)
            if cmd == "get":
                kind, name = args[:2]
                driver = bench["DRIVERS"]["miroir-standard"]
                if kind == "pod":
                    return json.dumps(objects[name])
                result = {"nodes": {"items": WORKERS}, "namespace": NS, "sc": {"provisioner": driver},
                          "pvc": {"spec": {"volumeName": name}},
                          "pv": {"spec": {"csi": {"driver": driver, "volumeHandle": name}}},
                          "volumesnapshotclass": {"driver": driver},
                          "miroirvolumes.miroir.home-operations.com":
                              {"spec": {"replicas": [{"node": n, "diskless": n == "lab-c"} for n in NODES]}}}
                return json.dumps(result[kind])
            if cmd == "exec" and args[2] == "sha256sum":
                return "\n".join("f" * 64 + "  " + path for path in args[3:])
            if cmd == "delete":
                self.assertEqual(objects[args[1]]["kind"], "Pod")
            return ""

        output = io.StringIO()
        with patch("subprocess.check_output", kubectl), contextlib.redirect_stdout(output):
            bench["run"](type("Options", (), dict(kubeconfig="test", nodes=NODES, uid="ok",
                           storage_class="miroir-standard", snapshot_class="miroir-standard",
                           repeat=30, maintenance=False, fault=False)))
        rows = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(len(rows), 123)
        self.assertEqual(rows[-1]["phase"], "clone")
        self.assertEqual(rows[-3]["record"], "/data/ack-121")
        self.assertEqual(actions.count("delete"), 125)
        self.assertEqual(bench["pod"]("lab-c", "test")["containers"][0]["imagePullPolicy"], "Never")

    def test_timing(self):
        row = dict(old="1", uid="2", origin="a", node="b", handle="disk")
        events = [(i * 10**9, "a" if i < 2 else "b", f'{event} "^disk" (UID: "{1 if i < 2 else 2}")')
                  for i, event in enumerate(["operationExecutor.UnmountVolume started",
                                             "UnmountVolume.TearDown succeeded",
                                             "MountVolume.WaitForAttach entering",
                                             "MountVolume.MountDevice succeeded"])]
        self.assertEqual(bench["timings"](row, events), {"total": 3, "release": 1, "mount": 1})
        no_attach = events[:2] + events[3:]
        self.assertEqual(bench["timings"](dict(row, driver="miroir-standard"), no_attach), {"total": 3, "release": 1})
        with self.assertRaises(RuntimeError):
            bench["timings"](dict(row, driver="longhorn"), no_attach)
        retry = (2 * 10**9, "b", 'Error: MountVolume.MountDevice failed "^disk" (UID: "2") no quorum')
        self.assertEqual(bench["timings"](row, events + [retry])["quorum_waits"], 1)
        for bad in [events[:3], events + [events[-1]], events + [(2 * 10**9, "c", events[-1][2])]]:
            with self.assertRaises(RuntimeError):
                bench["timings"](row, bad)
        self.assertEqual(bench["stats"](range(1, 21)), dict(median=10.5, p95=19, worst=20))

    def test_missing_backup_evidence(self):
        metadata = dict(namespace="canary", name="test", creationTimestamp="2027-01-01T00:00:00Z")
        rows = list(bench["backup_rows"]([
            dict(kind="Snapshot", metadata=metadata, status=dict(phase="Failed")),
            dict(kind="Restore", metadata=metadata),
            dict(kind="Restore", metadata=metadata, status=dict(claims=dict(
                pvc=dict(uid="gone", phase="Populated", resolved=dict(kopiaSnapshotID="id")))))]))
        self.assertEqual(rows[0]["failure"], "Failed")
        self.assertIn("incomplete", rows[1])
        self.assertIn("failure", rows[2])

    def test_talos_log(self):
        with tempfile.TemporaryDirectory() as directory:
            msg = "MountVolume.MountDevice succeeded for kubernetes.io/csi/example"
            (Path(directory) / "lab-a.kubelet.jsonl").write_text(
                "10.88.0.3: " + json.dumps(dict(ts=1000.125, msg=msg)))
            self.assertEqual(bench["talos_events"](Path(directory)), [(1000125000, "lab-a", msg)])

    def test_stale_repair(self):
        leg = dict(lastProbedAt="2027-01-01T00:00:00Z", diskState="UpToDate", connected=True)
        volume = dict(spec=dict(replicas=[dict(node="a"), dict(node="b")]),
                      status=dict(phase="Ready", readyReplicas="2/2", perNode=dict(a=leg, b=leg)))
        self.assertTrue(bench["ready"](volume, 1))
        self.assertFalse(bench["ready"](volume, 2_000_000_000))
        leg["splitBrain"] = True
        with self.assertRaises(RuntimeError):
            bench["ready"](volume, 1)


if __name__ == "__main__":
    unittest.main()
