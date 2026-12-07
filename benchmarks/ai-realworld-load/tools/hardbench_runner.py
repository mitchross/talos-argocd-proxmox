#!/usr/bin/env python3
"""hardbench trusted test runner, started by hardbench_grade.run_tests in the work tree. Stdlib only.

It reads the result path from stdin before any task code is imported, so the path is never in argv or the env.
It runs `unittest` discovery, creates the result file only after the run (O_EXCL, so a pre-made file is an error)
and exits without running atexit hooks. Stdout is for humans; the grader trusts only the result file.
This raises the bar for a cooperative model's accidents and shortcuts; it is not a defence against an adversary.
"""
import json
import os
import sys
import unittest


class Recorder(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.passed = []

    def addSuccess(self, test):
        super().addSuccess(test)
        self.passed.append(test.id())


def main():
    target = sys.stdin.readline().rstrip("\n")
    nonce = sys.stdin.readline().rstrip("\n")
    sys.stdin.close()
    tree = os.getcwd()
    sys.path.insert(0, tree)
    sys.dont_write_bytecode = True
    suite = unittest.defaultTestLoader.discover(tree)
    result = unittest.TextTestRunner(stream=sys.stdout, verbosity=1, resultclass=Recorder).run(suite)
    sys.stdout.flush()
    data = {"nonce": nonce, "ran": result.testsRun, "passed": sorted(result.passed),
            "failed": sorted(t.id() for t, _ in result.failures), "errors": sorted(t.id() for t, _ in result.errors),
            "skipped": len(result.skipped), "unexpected_successes": len(result.unexpectedSuccesses),
            "expected_failures": len(result.expectedFailures)}
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.write(fd, json.dumps(data).encode())
    os.close(fd)
    os._exit(0)


if __name__ == "__main__":
    main()
