import json
import unittest
from unittest.mock import patch

import verify


class Check(unittest.TestCase):
    def setUp(self):
        self.store = {"configurationname": "s3", "configurationerror": ""}
        self.config = {"enabled": True, "interval": {"seconds": 3600}}
        self.state = {"status": 1, "error": "", "lastbackuptime": {"seconds": 101},
                      "lastbackupattempt": {"seconds": 101}}
        self.object = {"createdat": {"seconds": 100}, "size": 200, "snapshot": "FFFFFFFFFFFFFF9C.snapshot"}

    def check(self, now=200):
        rows = [json.dumps({"spec": spec}) for spec in (
            self.store, {"backupconfiguration": self.config}, self.state)]
        rows.append("\n".join(json.dumps({"spec": dict(self.object, createdat={"seconds": ts}),
                                         "metadata": {"id": f"{verify.CLUSTER}-{ts}"}})
                              for ts in (20, 100)))
        with patch("subprocess.check_output", side_effect=rows):
            return verify.check(now)

    def test_latest_and_age(self):
        self.assertEqual(self.check()["age_seconds"], 100)
        for now in (90, 5501):
            with self.assertRaises(ValueError):
                self.check(now)

    def test_hold(self):
        for data, field, bad in (
                (self.store, "configurationerror", "not initialized"),
                (self.config, "enabled", False), (self.state, "status", 2),
                (self.state, "lastbackupattempt", {"seconds": 102}),
                (self.object, "size", 0), (self.object, "snapshot", "")):
            with patch.dict(data, {field: bad}), self.assertRaises(ValueError):
                self.check()
