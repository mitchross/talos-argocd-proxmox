"""Offline checks for the comparison job, evidence gate and sizing rules."""
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import capacity
import gate
from compare.compare import compare
from inventory import GIB, propose


class MigrationTests(unittest.TestCase):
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
        self.assertEqual((total, sum(quotas.values()), len(quotas)), (470, 217, 28))
        self.assertEqual((quotas["hermes"], quotas["artex"]), (97, 2))
        with self.assertRaisesRegex(ValueError, "exceed"):
            capacity.budget(matrix, slots, 720, 34)
        with self.assertRaisesRegex(ValueError, "Unscheduled"):
            capacity.budget(matrix, slots[1:], 720, 0)
        with patch.dict(slots[0], cron=slots[1]["cron"]), self.assertRaisesRegex(ValueError, "20 minutes"):
            capacity.budget(matrix, slots, 720, 0)
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "budget"
            capacity.render(directory, "deal-scout", quotas["deal-scout"], slots)
            for file in directory.iterdir():
                self.assertEqual(file.read_text(), (capacity.HERE / "deal-scout-budget" / file.name).read_text())

    def test_contents(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / "a", Path(tmp) / "b"
            a.mkdir()
            with closing(sqlite3.connect(a / "deals.db")) as db, db:
                db.execute("CREATE TABLE deals(id INTEGER)")
                db.execute("INSERT INTO deals VALUES(1)")
            shutil.copytree(a, b)
            compare(a, b)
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
            source: dict(spec=dict(volumeName="a", storageClassName="longhorn"), status=dict(phase="Bound")),
            target: dict(spec=dict(volumeName="b", storageClassName="miroir-standard"),
                         status=dict(phase="Bound"), metadata=dict(uid="a", creationTimestamp="1")),
            gate.NS + "-before-miroir": dict(status=dict(phase="Succeeded", pinned=True,
                                            snapshot=dict(identity=identity, kopiaSnapshotID="ok"))),
            target + "-restore": dict(spec=dict(policy=dict(onMissingSnapshot="Fail")),
                                      status=dict(claims={target: claim})),
            "compare-deal-scout": dict(status=dict(succeeded=1, completionTime="2")),
        }
        with patch.object(gate, "read", lambda _, name: records[name]):
            gate.check()
            for change in (dict(uid="b"), dict(phase="Empty"), dict(resolved=dict(kopiaSnapshotID="stale"))):
                with patch.dict(claim, change), self.assertRaises(SystemExit):
                    gate.check()
