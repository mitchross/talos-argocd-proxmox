import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


WRAPPER = Path(__file__).resolve().parents[1] / "helm-ci.sh"
ASSET = "https://github.com/publisher/charts/releases/download/chart-1.2.3/chart-1.2.3.tgz"
EXPIRED = f"Error: failed to fetch {ASSET} : 618 jwt:expired"
PULL = [
    "pull", "--untar", "--untardir", "/tmp/charts",
    "--repo", "https://charts.example.com", "chart", "--version", "1.2.3",
]


class HelmCITest(unittest.TestCase):
    def run_helm(self, args, first_error="", retry_error=""):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            helm = directory / "helm"
            helm.write_text(
                """#!/usr/bin/env python3
import json
import os
from pathlib import Path
import sys

log = Path(os.environ["HELM_TEST_LOG"])
error = os.environ["RETRY_ERROR" if log.exists() else "FIRST_ERROR"]
with log.open("a") as output:
    print(json.dumps(sys.argv[1:]), file=output)
if error:
    print(error, file=sys.stderr)
    sys.exit(1)
print("helm output")
"""
            )
            helm.chmod(0o755)
            log = directory / "calls.jsonl"
            result = subprocess.run(
                [WRAPPER, *args],
                env={
                    **os.environ,
                    "PATH": f"{tmp}{os.pathsep}{os.environ['PATH']}",
                    "HELM_TEST_LOG": str(log),
                    "FIRST_ERROR": first_error,
                    "RETRY_ERROR": retry_error,
                },
                capture_output=True,
                text=True,
                timeout=10,
            )
            return result, [json.loads(line) for line in log.read_text().splitlines()]

    def test_successful_pull_uses_original_arguments(self):
        result, calls = self.run_helm(PULL)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "helm output\n")
        self.assertEqual(calls, [PULL])

    def test_retries_pinned_release_with_new_query(self):
        result, calls = self.run_helm(PULL, first_error=EXPIRED)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0], PULL)
        self.assertEqual(calls[1][:-1], PULL[:4])
        self.assertTrue(calls[1][-1].startswith(f"{ASSET}?cluster-ci="))

    def test_retry_failure_fails_the_pull(self):
        result, calls = self.run_helm(PULL, first_error=EXPIRED, retry_error=EXPIRED)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(len(calls), 2)
        self.assertIn(EXPIRED, result.stderr)

    def test_other_failures_are_not_retried(self):
        for args, error in (
            (PULL, EXPIRED.replace("618 jwt:expired", "404 Not Found")),
            (PULL, EXPIRED.replace("github.com", "charts.example.com")),
            (["template", "chart"], EXPIRED),
            (["pull", "--untar", "--untardir", "/tmp/charts", "oci://example.com/chart"], EXPIRED),
        ):
            with self.subTest(args=args, error=error):
                result, calls = self.run_helm(args, first_error=error)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(calls, [args])
                self.assertEqual(result.stderr, f"{error}\n")
