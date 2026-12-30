import json
import unittest
from unittest.mock import patch

from gate_flows import summarize
from helm_replay import cases, grade
from recall import compare


class LabTests(unittest.TestCase):
    def test_replay_preserves_quotes_and_detects_omissions(self):
        history = "abc chore(deps): update helm release test to v2.1.1 (#4)"
        diff = '-  version: "2.1.0"\n+  version: "2.1.1"'
        with patch("helm_replay.git", side_effect=[history, diff]):
            tasks, answers = cases("HEAD", 1)
        self.assertEqual(tasks["4"]["before"], 'version: "2.1.0"')
        self.assertEqual(grade(answers, {}), ["4"])
        self.assertEqual(grade(answers, {"4": 'version: "2.1.1"'}), [])

    def test_recall_alternates_and_rejects_sparse_results(self):
        calls = []

        def fetch(url, query, budget):
            calls.append(budget)
            return 1, set(range(int(query)))

        self.assertFalse(compare("", ["10", "8"], "low", fetch))
        self.assertEqual(calls, ["mid", "low", "low", "mid"])
        self.assertTrue(compare("", ["9"], "low", fetch))

    def test_gate_ignores_replies_and_flags_other_destinations(self):
        def event(ns="rustpit", reply=False, verdict="FORWARDED"):
            return json.dumps(
                {
                    "flow": dict(
                        source=dict(
                            namespace="rustpit",
                            labels=["k8s:app.kubernetes.io/name=rustpit-gate"],
                        ),
                        destination=dict(
                            namespace=ns, labels=["k8s:app.kubernetes.io/name=rustpit"]
                        ),
                        traffic_direction="EGRESS",
                        verdict=verdict,
                        is_reply=reply,
                        l4={"TCP": {"destination_port": 8080}},
                    )
                }
            )

        counts = summarize(
            [event(), event("private"), event(reply=True), event(verdict="DROPPED")]
        )
        self.assertEqual(sum(counts.values()), 3)
        self.assertEqual(sum(v for k, v in counts.items() if k[0] == "review"), 2)
