import hashlib
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import unittest
from unittest.mock import patch

import recovery
import verify


class Check(unittest.TestCase):
    def setUp(self):
        self.store = {"configurationname": "s3", "configurationerror": ""}
        self.config = {"enabled": True, "interval": {"seconds": 21600}}
        self.state = {"status": 1, "error": "", "lastbackuptime": {"seconds": 101},
                      "lastbackupattempt": {"seconds": 101}}
        self.object = {"createdat": {"seconds": 100}, "size": 200, "snapshot": "FFFFFFFFFFFFFF9C.snapshot"}

    def check(self, now=200, point_only=False):
        rows = [json.dumps({"spec": spec}) for spec in (
            self.store, {"backupconfiguration": self.config}, self.state)]
        rows.append("\n".join(json.dumps({"spec": dict(self.object, createdat={"seconds": ts}),
                                         "metadata": {"id": f"{verify.CLUSTER}-{ts}"}})
                              for ts in (20, 100)))
        if point_only:
            del rows[1]
        with patch("subprocess.check_output", side_effect=rows):
            return verify.check(now, point_only=point_only)

    def test_latest_and_age(self):
        self.assertEqual(self.check()["age_seconds"], 100)
        for now in (90, 23501):
            with self.assertRaises(ValueError):
                self.check(now)

    def test_manual_and_schedule(self):
        self.config["interval"]["seconds"] = 3600
        with self.assertRaises(ValueError):
            self.check()
        point = self.check(21700, point_only=True)
        self.assertFalse(point["schedule_checked"])
        self.assertEqual(point["trigger"], "unknown")
        with self.assertRaises(ValueError):
            self.check(21701, point_only=True)

    def test_native_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, target, ns, claim = [str(uuid4()) for _ in range(4)]
            obj = Path(tmp) / source / self.object["snapshot"]
            obj.parent.mkdir()
            obj.write_bytes(b"x" * self.object["size"])
            args = SimpleNamespace(snapshot=obj, sha256=hashlib.sha256(obj.read_bytes()).hexdigest(),
                                   target="offline", namespace="a", pvc="b", isolated_node="test-cp",
                                   namespace_uid=ns, pvc_uid=claim)
            bootstrap = dict(clusteruuid=source, snapshot=obj.name)
            records = dict(etcdbackupoverallstatuses=self.store, etcdbackups=self.object,
                           machinesets=dict(bootstrapspec=bootstrap), clusterbootstrapstatuses=dict(bootstrapped=True),
                           clusterstatuses=dict(kubernetesapiready=True, controlplaneready=True))

            def omni(kind, *params):
                if kind == "clusteruuids":
                    return [{"spec": {"uuid": source if params[0] == verify.CLUSTER else target}}]
                return [{"spec": records[kind]}]

            def kube(kind, *_):
                if kind == "node":
                    return json.dumps({"status": {"conditions": [{"type": "Ready", "status": "True"}]}})
                return json.dumps({"metadata": {"uid": ns if kind == "namespace" else claim}})

            self.assertEqual(recovery.validate(args, omni, kube)["matching_uids"], 2)
            with patch.dict(bootstrap, snapshot="wrong"), self.assertRaisesRegex(ValueError, "source"):
                recovery.validate(args, omni, kube)
            with patch.object(args, "pvc_uid", ns), self.assertRaisesRegex(ValueError, "UID"):
                recovery.validate(args, omni, kube)
            obj.write_bytes(b"damaged")
            with self.assertRaisesRegex(ValueError, "digest"):
                recovery.validate(args, omni, kube)

    def test_hold(self):
        for data, field, bad in (
                (self.store, "configurationerror", "not initialized"),
                (self.config, "enabled", False), (self.state, "status", 2),
                (self.state, "lastbackupattempt", {"seconds": 102}),
                (self.object, "size", 0), (self.object, "snapshot", "")):
            with patch.dict(data, {field: bad}), self.assertRaises(ValueError):
                self.check()
