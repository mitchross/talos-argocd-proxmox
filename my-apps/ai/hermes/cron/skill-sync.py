#!/usr/bin/env python3
"""Reconcile library skills with main without using the agent's working tree."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import uuid

HOME = Path(os.environ.get("HERMES_HOME", "/opt/data"))
PROJECT = "mitchross/talos-argocd-proxmox"
REMOTE = f"https://github.com/{PROJECT}.git"
APP = Path("my-apps/ai/hermes")
LIB = APP / "skills/library"
BUNDLED = Path("/opt/hermes/skills")
SCANNER = HOME / "tools/bin/gitleaks-8.28.0"
STATE = HOME / ".skill-sync"


class Hold(Exception):
    pass


def run(cwd, *args):
    return subprocess.run(args, cwd=cwd, capture_output=True, check=True, timeout=90).stdout.decode().strip()


def atomic(path, text, executable=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(text.encode())
        os.fchmod(f.fileno(), 0o755 if executable else 0o600)
    os.replace(f.name, path)


def names(root):
    return {p.parent.relative_to(root) for p in root.rglob("SKILL.md")
            if all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", part)
                   for part in p.parent.relative_to(root).parts) and p.parent != root}


def excluded(repo):
    live = HOME / "skills"
    shared = HOME / "workspace/home/.agents/skills"
    hub = json.loads((live / ".hub/lock.json").read_text())["installed"]
    skip = set(hub) | {Path(v["install_path"]).name for v in hub.values() if v.get("install_path")}
    skip.update(line.split(":")[0] for line in (live / ".bundled_manifest").read_text().splitlines())
    skip.update(x.name for x in names(BUNDLED))
    skip.update(x.name for x in shared.iterdir())
    skip.update(x["name"] for x in json.loads((repo / APP / "skills/snapshot.json").read_text())["skills"])
    for row in (repo / APP / "scripts/external-skills.txt").read_text().splitlines():
        if row.strip() and not row.startswith("#"):
            parts = row.split()
            skip.add(parts[4] if len(parts) > 4 else Path(parts[2]).name)
    return skip


def snapshot(root):
    files = {}
    if root.resolve() != root:
        raise Hold("linked skill")
    for p in root.rglob("*"):
        rel = p.relative_to(root)
        if "__pycache__" in rel.parts or p.suffix == ".pyc":
            continue
        if p.is_symlink() or any(part.startswith(".") for part in rel.parts):
            raise Hold("hidden or linked path")
        if p.is_dir():
            continue
        if (not p.is_file() or p.stat().st_nlink != 1 or p.stat().st_size > 1_000_000
                or (p.name != "LICENSE" and p.suffix not in {".md", ".py", ".sh", ".js", ".mjs", ".yaml", ".json", ".txt"})
                or (p.name == "SKILL.md" and len(rel.parts) > 1)):
            raise Hold("unsupported file")
        data = p.read_bytes()
        if b"\0" in data:
            raise Hold("binary file")
        files[str(rel)] = [data.decode(), bool(p.stat().st_mode & 0o100)]
    if files and "SKILL.md" not in files:
        raise Hold("incomplete skill")
    return files


def fingerprint(files):
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


def initial_base(repo, key, live, main):
    approvals = repo / APP / "skills/initial-sync.json"
    approved = json.loads(approvals.read_text()).get(str(key)) if approvals.exists() else None
    if not approved or not main:
        raise Hold("no shared baseline")
    backup = STATE / "backups" / f"{key}.json"
    original = json.loads(backup.read_text()) if backup.exists() else live
    if approved != {"live": fingerprint(original), "main": fingerprint(main)}:
        raise Hold("initial sync review is stale")
    # After an interrupted install, accept only individual files from the two reviewed copies.
    if live.keys() != original.keys() or any(v not in (original[n], main.get(n)) for n, v in live.items()):
        raise Hold("live files changed during initial sync")
    if not backup.exists():
        atomic(backup, json.dumps(original))
    return original


def merge(base, live, main):
    if base.keys() - live.keys() or base.keys() - main.keys():
        raise Hold("deletion needs review")
    result = main.copy()
    for name, value in live.items():
        old, git = base.get(name), main.get(name)
        if value == old or value == git:
            continue
        if git == old:
            result[name] = value
            continue
        if old is None:
            raise Hold("both added the same file")
        with tempfile.TemporaryDirectory() as tmp:
            for label, entry in zip(("live", "base", "main"), (value, old, git)):
                (Path(tmp) / label).write_text(entry[0])
            merged = subprocess.run(["git", "merge-file", "-p", "live", "base", "main"],
                                    cwd=tmp, capture_output=True, timeout=10)
            if merged.returncode:
                raise Hold("overlapping edits")
            result[name] = [merged.stdout.decode(), git[1] if value[1] == old[1] else value[1]]
    return result


def write_files(root, files):
    for name, (text, executable) in files.items():
        atomic(root / name, text, executable)


def pr(repo, branch):
    rows = json.loads(run(repo, "gh", "pr", "list", "--repo", PROJECT, "--head", branch,
                          "--base", "main", "--state", "all", "--json", "state,headRefOid,mergeCommit"))
    return rows[0] if rows else {}


def publish(repo, sha, key, files, pending, save):
    folder = repo / LIB / key
    write_files(folder, files)
    try:
        run(repo, SCANNER, "dir", "--redact", "--ignore-gitleaks-allow", folder)
    except (OSError, subprocess.SubprocessError):
        raise Hold("Gitleaks blocked publication or could not run") from None
    run(repo, "git", "read-tree", sha)
    run(repo, "git", "add", "-f", "--", LIB / key)
    tree = run(repo, "git", "write-tree")
    parents = ["-p", sha]
    # Keep updates fast-forward even when main advanced since the last proposal.
    if pending.get("tip"):
        parents.extend(["-p", pending["tip"]])
    title = f"docs(hermes): sync {key} from Hermes"
    tip = run(repo, "git", "commit-tree", tree, *parents, "-m", title)
    branch = pending["branch"]
    run(repo, "git", "push", REMOTE, f"{tip}:refs/heads/{branch}")
    pending["tip"] = tip
    save()
    print(f"{key}: pushed {branch}")


def reconcile(repo, sha, key, preexisting):
    path = STATE / f"{key}.json"
    state = json.loads(path.read_text()) if path.exists() else {}
    live_dir = HOME / "skills" / key
    live, main = snapshot(live_dir), snapshot(repo / LIB / key)

    def save():
        atomic(path, json.dumps(state))

    if live == main and not state.get("pending"):
        if state.get("base") != main:
            state.update(base=main)
            save()
        return
    if "base" not in state:
        state["base"] = initial_base(repo, key, live, main) if live and (main or preexisting) else {}
    base = state["base"]
    pending = state.get("pending")
    if pending:
        if not re.fullmatch(rf"hermes/skills/{re.escape(str(key))}-[a-f0-9]{{10}}", pending["branch"]):
            raise Hold("invalid sync branch")
        info = pr(repo, pending["branch"]) if pending.get("tip") else {}
        if info.get("state") == "MERGED":
            run(repo, "git", "merge-base", "--is-ancestor", info["mergeCommit"]["oid"], sha)
            base = pending["live"]
            state.clear()
            state["base"] = base
            save()
            pending = None
        elif info.get("state") == "CLOSED":
            if live == main:
                state.clear()
                state["base"] = main
                save()
                return
            raise Hold("PR closed without merging")
        elif info and info["headRefOid"] != pending.get("tip"):
            raise Hold("reviewer edited branch")
    result = merge(base, live, main)
    if result == main:
        if pending and pending.get("tip"):
            raise Hold("review stale PR")
        if live != main:
            if snapshot(live_dir) != live:
                raise Hold("changed during sync")
            write_files(live_dir, {n: v for n, v in main.items() if live.get(n) != v})
            print(f"{key}: installed from main")
        state.clear()
        state["base"] = main
        save()
        return
    if not pending:
        pending = state["pending"] = {"branch": f"hermes/skills/{key}-{uuid.uuid4().hex[:10]}"}
        info = {}
        save()
    if pending.get("result") != result or pending.get("live") != live:
        pending.update(result=result, live=live)
        publish(repo, sha, key, result, pending, save)
    if not info:
        print(run(repo, "gh", "pr", "create", "--repo", PROJECT, "--base", "main",
                  "--head", pending["branch"], "--title", f"docs(hermes): sync {key} from Hermes",
                  "--body", "Hermes changed this skill on the volume. Review the content before merging. "
                  "Gitleaks passed. The hourly job installs approved changes and preserves later edits."))


def sync(repo):
    source = HOME / "workspace" / PROJECT.split("/")[1]
    run(source, "git", "fetch", "origin")
    sha = run(source, "git", "rev-parse", "origin/main")
    run(repo, "git", "clone", "--shared", "--no-checkout", source, ".")
    run(repo, "git", "restore", "--source", sha, "--worktree", APP / "skills", APP / "scripts/external-skills.txt")
    tracked = names(repo / LIB)
    skip = excluded(repo)
    shared = HOME / "workspace/home/.agents/skills"
    live = names(HOME / "skills")
    inventory = STATE / "initial"
    if not inventory.exists():
        atomic(inventory, "\n".join(sorted(map(str, live))))
    initial = set(inventory.read_text().splitlines())
    problems = []
    for key in sorted(tracked | live):
        if key.name in {"homelab-ops", "hermes-change-placement"} or (key not in tracked and key.name in skip):
            continue
        # A tracked library copy must not reinstall a skill retired by home-pull.
        replacement = shared / key.name / "SKILL.md"
        if replacement.is_file() and replacement.resolve() == replacement and replacement.stat().st_size:
            continue
        # Share the skill manager's basename lock during the read-modify-write.
        digest = hashlib.sha256(key.name.encode()).hexdigest()
        lock = HOME / "skills/.locks" / f"{digest}.lock"
        lock.parent.mkdir(exist_ok=True)
        try:
            with lock.open("a") as handle:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                reconcile(repo, sha, key, str(key) in initial)
        except Hold as e:
            problems.append(f"{key}: {e}")
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            reason = Path(e.cmd[0]).name if isinstance(e, subprocess.CalledProcessError) else type(e).__name__
            problems.append(f"{key}: {reason} failed")
    return problems


def main():
    STATE.mkdir(mode=0o700, exist_ok=True)
    with (STATE / "lock").open("a") as lock, tempfile.TemporaryDirectory() as tmp:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            problems = sync(Path(tmp))
        except Exception:
            atomic(STATE / "alerts", "Skill inventory or Git fetch failed")
            raise
        report = "\n".join(problems)
        alerts = STATE / "alerts"
        if not alerts.exists() or alerts.read_text() != report:
            atomic(alerts, report)
            if report:
                print(report)


if __name__ == "__main__":
    main()
