"""Replay a narrow coding task from the parent of each merged Helm bump."""

import argparse
import json
import re
import subprocess
from pathlib import Path


def git(*args):
    return subprocess.check_output(["git", *args], text=True)


def cases(ref, limit):
    log = git("log", "--first-parent", "--format=%H %s", ref)
    tasks, answers = {}, {}
    for line in log.splitlines():
        match = re.fullmatch(
            r"(\w+) chore\(deps\): update helm release ([\w.-]+) to v?([\d.]+) \(#(\d+)\)",
            line,
        )
        if not match:
            continue
        sha, chart, version, pr = match.groups()
        patch = git("diff", "-U0", sha + "^", sha, "--", "*/kustomization.yaml")
        changed = [
            s
            for s in patch.splitlines()
            if s.startswith(("+", "-")) and not s.startswith(("+++", "---"))
        ]
        if len(changed) != 2:
            continue
        old, new = [s[1:] for s in changed]
        if not re.fullmatch(r"""\s*version: *["']?v?[0-9.]+["']?""", old):
            continue
        if not re.fullmatch(
            r"""\s*version: *["']?v?""" + re.escape(version) + """["']?""", new
        ):
            continue
        tasks[pr] = dict(chart=chart, target="v" + version, before=old.strip())
        answers[pr] = new.strip()
        if len(tasks) == limit:
            return tasks, answers
    raise ValueError(
        f"Only {len(tasks)} usable PRs. Check history depth or lower --limit."
    )


def grade(answers, predictions):
    if not isinstance(predictions, dict) or predictions.keys() - answers.keys():
        raise ValueError("Expected an object keyed by the requested PR numbers")
    return [pr for pr, expected in answers.items() if predictions.get(pr) != expected]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref", default="41f6953ae9f99a02ab698e413b30561c03bc8494")
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--grade", type=Path)
    args = parser.parse_args()
    tasks, answers = cases(args.ref, args.limit)
    if args.grade:
        missed = grade(answers, json.loads(args.grade.read_text()))
        print(
            f"{len(tasks) - len(missed)}/{len(tasks)} exact matches. Missed PRs:",
            *missed,
        )
    else:
        print(
            "Update each Helm version to the target, preserving the old line's quotes and v prefix."
        )
        print(
            "Return only a JSON object mapping PR numbers to replacement lines without indentation."
        )
        print(json.dumps(tasks))
