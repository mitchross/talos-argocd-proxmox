"""Read-only sample and Grafana URL contract."""
import json
from pathlib import Path
import runpy
import unittest
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[2]
nas = runpy.run_path(str(ROOT / "scripts/truenas-health.py"))


class TrueNAS(unittest.TestCase):
    def test_unknown_and_overdue(self):
        self.assertEqual(nas["self_tests"]({})["long"], "unknown")
        data = {"power_on_time": {"hours": 1200}, "scsi_self_test_0": {
            "code": {"string": "Background long"}, "result": {"value": 0},
            "power_on_time": {"hours": 100}}}
        self.assertEqual(nas["self_tests"](data)["long"], "1100h overdue")
        data["scsi_self_test_0"]["result"] = {"value": 3, "string": "Failed"}
        self.assertEqual(nas["self_tests"](data)["long"], "Failed")

    def test_url_matches_dashboard(self):
        path = ROOT / "monitoring/metrics/prometheus-stack/dashboards/cluster/truenas-health.json"
        board = json.loads(path.read_text())
        report = dict(at="now", services={}, sessions=0, failed_jobs=[], pools={}, tests={},
                      datasets={"BigTank/rustfs": dict(usedbysnapshots=2**30, usedbyrefreservation=0)})
        previous = dict(at="yesterday", datasets={"BigTank/rustfs": dict(usedbysnapshots=0)})
        url = urlsplit(nas["dashboard"](report, previous))
        self.assertEqual(url.path.split("/")[2], board["uid"])
        fields = parse_qs(url.query, keep_blank_values=True)
        self.assertEqual(set(fields), {"var-" + v["name"] for v in board["templating"]["list"]})
        self.assertIn("+1.00", fields["var-space"][0])
