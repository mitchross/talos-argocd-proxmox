"""Offline checks for the comparison job, evidence gate and sizing rules."""
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import batches
import capacity
import gate
import retirement
from checker.compare import compare, verify
from inventory import GIB, backup_bytes, propose, validation_target


class MigrationTests(unittest.TestCase):
    def test_backup_evidence(self):
        policy = dict(metadata=dict(namespace="ns", name="policy"),
                      status=dict(runOutcome=dict(cells=[dict(verdict="Succeeded", snapshot="s")]),
                                  lastSuccessfulSnapshot="now"))
        state = dict(phase="Succeeded", timing=dict(endTime="now"), snapshot=dict(kopiaSnapshotID="id"),
                     stats=dict(sizeBytes=0))
        uploads = {("ns", "s"): dict(spec=dict(policyRef=dict(name="policy")), status=state)}
        self.assertEqual(backup_bytes(policy, uploads), 0)
        state["stats"]["sizeBytes"] = 42
        self.assertEqual(backup_bytes(policy, uploads), 42)
        for bad in (dict(timing=dict(endTime="old")), dict(snapshot={}), dict(phase="Failed"), dict(stats={})):
            with patch.dict(state, bad):
                self.assertIsNone(backup_bytes(policy, uploads))
        self.assertIsNone(backup_bytes(policy, {}))

    def test_validation_target(self):
        pvc = dict(metadata=dict(namespace="miroir-canary", name="recovered",
                                 labels={"argocd.argoproj.io/instance": "infrastructure-miroir"}),
                   spec=dict(dataSourceRef=dict(apiGroup="kopiur.home-operations.com",
                                                kind="Restore", name="from-rustfs")))
        self.assertTrue(validation_target(pvc))
        with patch.dict(pvc["metadata"], namespace="production"):
            self.assertFalse(validation_target(pvc))
        with patch.dict(pvc["spec"], dataSourceRef={}):
            self.assertFalse(validation_target(pvc))

    def test_sizing(self):
        def plan(ns, name, mode="ReadWriteOnce", peak=GIB, exempt=True):
            return propose(ns, name, "longhorn", [mode], 10, peak, False, exempt)

        self.assertEqual(plan("app", "data")[:2], ("miroir-standard", 3))
        self.assertEqual(plan("app", "data", peak=None)[1], 10)
        self.assertEqual(plan("app", "data", exempt=False)[0], "HOLD")
        self.assertEqual(plan("radar-ng", "basemap-pmtiles", "ReadWriteMany")[0], "truenas-nfs")
        self.assertEqual(plan("unknown", "basemap-pmtiles", "ReadWriteMany")[0], "HOLD")

    def test_staging_limits(self):
        matrix = capacity.rows(capacity.MATRIX)
        slots = capacity.rows(capacity.SLOTS)
        total, quotas = capacity.budget(matrix, slots, 720, 0)
        self.assertEqual((total, sum(quotas.values()), len(quotas)), (500, 217, 28))
        self.assertEqual((quotas["hermes"], quotas["artex"]), (97, 2))
        with self.assertRaisesRegex(ValueError, "exceed"):
            capacity.budget(matrix, slots, 720, 4)
        self.assertEqual(capacity.limits(quotas, True), {"hp-elite-gen12": 134, "hp-elite-gen13": 120})
        capacity.budget(matrix, slots, 720, 86, True)
        with self.assertRaisesRegex(ValueError, "exceed"):
            capacity.budget(matrix, slots, 720, 87, True)
        with self.assertRaisesRegex(ValueError, "Unscheduled"):
            capacity.budget(matrix, slots[1:], 720, 0)
        with patch.dict(slots[0], cron=slots[1]["cron"]), self.assertRaisesRegex(ValueError, "20 minutes"):
            capacity.budget(matrix, slots, 720, 0)
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "budget"
            capacity.render(directory, "deal-scout", quotas["deal-scout"], slots, True)
            for file in directory.iterdir():
                self.assertEqual(file.read_text(), (capacity.HERE / "deal-scout-budget" / file.name).read_text())

    def test_batches(self):
        matrix, slots = capacity.rows(capacity.MATRIX), capacity.rows(capacity.SLOTS)
        report = list(batches.plan(matrix, slots, 720, 0, True))
        self.assertEqual(sum(b["claims"] for b in report), 62)
        self.assertEqual(sum(b["protected"] for b in report), 35)
        self.assertEqual(report[-1]["remaining_gib"], 86)
        self.assertEqual(sum(len(b["missing_usage"].split()) for b in report), 4)
        self.assertEqual([(b["batch"], b["backup_holds"]) for b in report if b["backup_holds"]],
                         [("06", "wyze-bridge/wyze-web-session")])
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            list(batches.plan(matrix + matrix[:1], slots, 720, 0, True))
        with patch.dict(matrix[0], namespace="new"), self.assertRaisesRegex(ValueError, "namespace"):
            list(batches.plan(matrix, slots, 720, 0, True))

    def test_split(self):
        import yaml

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            capacity.classes(root)
            docs = list(yaml.safe_load_all((root / "staging-classes.yaml").read_text()))
            live = capacity.HERE.parents[1] / "infrastructure/storage/miroir/pilot/staging-classes.yaml"
            self.assertEqual(docs, list(yaml.safe_load_all(live.read_text())))
            for doc, host in zip(docs, capacity.HOSTS, strict=True):
                term, = doc["allowedTopologies"][0]["matchLabelExpressions"]
                self.assertEqual(term, dict(key=capacity.TOPOLOGY, values=[host]))
                self.assertEqual(doc["metadata"]["name"], capacity.stage_name(host))
            directory = root / "hermes"
            capacity.render(directory, "hermes", 97, capacity.rows(capacity.SLOTS), True)
            hard = yaml.safe_load((directory / "quota.yaml").read_text())["spec"]["hard"]
            self.assertEqual(sum(int(n) for k, n in hard.items() if k.endswith("/persistentvolumeclaims")), 1)
            prefix = "miroir-staging-gen12.storageclass.storage.k8s.io/"
            self.assertEqual(hard[prefix + "requests.storage"], "97Gi")
            patches = yaml.safe_load((directory / "kustomization.yaml").read_text())["patches"]
            spec = yaml.safe_load(patches[-1]["patch"])["spec"]
            self.assertEqual(spec["staging"]["storageClassName"], "miroir-staging-gen12")
            self.assertEqual(spec["mover"]["nodeSelector"][capacity.TOPOLOGY], "hp-elite-gen12")

    def test_retirement(self):
        self.assertTrue(retirement.refers({"volumeClaimTemplates": [{"spec": {"storageClassName": "old"}}]}, {"old"}))
        self.assertTrue(retirement.refers({"staging": {"storageClassName": "longhorn-kopiur-staging-local"}}, set()))
        self.assertTrue(retirement.refers({"attacher": "driver.longhorn.io"}, set()))
        self.assertFalse(retirement.refers({"storageClassName": "miroir-standard"}, set()))

    def test_contents(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / "a", Path(tmp) / "b"
            a.mkdir()
            with closing(sqlite3.connect(a / "deals.db")) as db, db:
                db.execute("CREATE TABLE deals(id INTEGER)")
                db.execute("INSERT INTO deals VALUES(1)")
            shutil.copytree(a, b)
            compare(a, b)
            with self.assertRaisesRegex(ValueError, "byte count"):
                verify(b, 0)
            size = (b / "deals.db").stat().st_size
            with patch("checker.compare.manifest", return_value={Path("deals.db"): (1000, 1000, 0o600, "hash")}):
                verify(b, size)
            with self.assertRaises(ValueError):
                compare(a, a)
            (b / "deals.db-wal").write_bytes(b"dirty")
            with self.assertRaisesRegex(ValueError, "Checkpoint"):
                compare(a, b)
            (b / "deals.db-wal").unlink()
            with closing(sqlite3.connect(b / "deals.db")) as db, db:
                db.execute("INSERT INTO deals VALUES(2)")
            with self.assertRaisesRegex(ValueError, "mismatch"):
                compare(a, b)

    def test_gate(self):
        target, source = gate.TARGET, gate.SOURCE
        claim = dict(uid="a", phase="Populated", resolved=dict(kopiaSnapshotID="ok"))
        identity = dict(hostname=gate.NS, username=source, sourcePath="/pvc/" + source)
        records = {
            gate.NS: dict(spec=dict(replicas=0), status={}),
            source + "-daily": dict(spec=dict(schedule=dict(suspend=True))),
            source + "-restore": dict(spec=dict(policy=dict(onMissingSnapshot="Fail"))),
            source: dict(metadata=dict(uid="old"), spec=dict(volumeName="a", storageClassName="longhorn"), status=dict(phase="Bound")),
            target: dict(spec=dict(volumeName="b", storageClassName="miroir-standard"),
                         status=dict(phase="Bound"), metadata=dict(uid="a", creationTimestamp="2026-12-25T01:02:00Z")),
            gate.NS + "-before-miroir": dict(metadata=dict(creationTimestamp="2026-12-25T01:01:00Z"),
                                            status=dict(phase="Succeeded", pinned=True, stats=dict(sizeBytes=123),
                                            snapshot=dict(identity=identity, kopiaSnapshotID="ok"))),
            target + "-restore": dict(spec=dict(policy=dict(onMissingSnapshot="Fail"),
                                                 source=dict(snapshotRef=dict(name=gate.NS + "-before-miroir"))),
                                      status=dict(claims={target: claim})),
            "compare-deal-scout": dict(metadata=dict(creationTimestamp="2026-12-25T01:02:01Z"),
                                       status=dict(succeeded=1, completionTime="2026-12-25T01:03:00Z")),
        }
        replica = dict(diskState="UpToDate", connected=True, splitBrain=False)
        status = dict(phase="Ready", readyReplicas="2/2", perNode=dict.fromkeys(capacity.HOSTS, replica))
        pods = []
        with (patch.object(gate, "read", lambda _, name: records[name]),
              patch.object(gate, "get", return_value=dict(items=pods, status=status))):
            gate.check("old", "2026-12-25T01:00:00Z")
            with patch.dict(replica, connected=False):
                with self.assertRaisesRegex(SystemExit, "Unhealthy replica"):
                    gate.check("old", "2026-12-25T01:00:00Z")
            pods.append(dict(status=dict(phase="Pending"),
                             spec=dict(volumes=[dict(persistentVolumeClaim=dict(claimName=source))])))
            with self.assertRaisesRegex(SystemExit, "pod still"):
                gate.check("old", "2026-12-25T01:00:00Z")
            pods.clear()
            records[gate.REHEARSAL] = records[target]
            records[gate.SCHEDULED] = records[gate.NS + "-before-miroir"]
            records["verify-deal-scout-backup"] = records["compare-deal-scout"]
            restore = dict(spec=dict(policy=dict(onMissingSnapshot="Fail"),
                                     source=dict(snapshotRef=dict(name=gate.SCHEDULED))),
                           status=dict(claims={gate.REHEARSAL: claim}))
            with (patch.dict(records[gate.NS]["status"], readyReplicas=1),
                  patch.dict(records[source + "-daily"]["spec"]["schedule"], suspend=False),
                  patch.object(gate, "read", lambda kind, name: restore if kind == "restore" else records[name])):
                gate.check("old")
                with patch.dict(claim, uid="stale"):
                    with self.assertRaisesRegex(SystemExit, "Stale"):
                        gate.check("old")
            for stats in ({}, {"sizeBytes": 0}):
                with patch.dict(records[gate.NS + "-before-miroir"]["status"], stats=stats):
                    with self.assertRaisesRegex(SystemExit, "empty upload"):
                        gate.check("old", "2026-12-25T01:00:00Z")
            with self.assertRaisesRegex(SystemExit, "Longhorn claim"):
                gate.check("recreated", "2026-12-25T01:00:00Z")
            with self.assertRaisesRegex(SystemExit, "Stale"):
                gate.check("old", "2026-12-25T01:02:00Z")
            for change in (dict(uid="b"), dict(phase="Empty"), dict(resolved=dict(kopiaSnapshotID="stale"))):
                with patch.dict(claim, change), self.assertRaises(SystemExit):
                    gate.check("old", "2026-12-25T01:00:00Z")
