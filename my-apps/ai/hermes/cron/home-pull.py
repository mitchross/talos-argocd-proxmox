#!/usr/bin/env python3
"""Refresh Home links and keep local copies from masking shared skills."""
import fcntl
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def archive_overrides(home_repo: Path, hermes_home: Path) -> int:
    shared = home_repo / ".agents/skills"
    live = hermes_home / "skills"
    if not shared.is_dir() or not live.is_dir() or live.is_symlink():
        return 0
    saved = hermes_home / ".skill-sync/home-overrides"
    if saved.resolve() != saved or (live / ".locks").is_symlink():
        raise RuntimeError("linked backup or lock directory")
    count = 0
    for root, dirs, files in os.walk(live):
        dirs[:] = [name for name in dirs if not name.startswith(".")]
        if "SKILL.md" not in files:
            continue
        dirs.clear()
        folder = Path(root)
        if folder == live or folder.name in {"homelab-ops", "hermes-change-placement"}:
            continue
        replacement = shared / folder.name / "SKILL.md"
        if not replacement.is_file() or replacement.resolve() != replacement or not replacement.stat().st_size:
            continue
        # Use the same per-skill lock as the native editor and library sync.
        lock = live / ".locks" / (hashlib.sha256(folder.name.encode()).hexdigest() + ".lock")
        lock.parent.mkdir(exist_ok=True)
        with lock.open("a") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                continue
            if not (folder / "SKILL.md").is_file() or not replacement.is_file():
                continue
            saved.mkdir(parents=True, exist_ok=True, mode=0o700)
            backup = Path(tempfile.mkdtemp(dir=saved)) / folder.relative_to(live)
            backup.parent.mkdir(parents=True, exist_ok=True)
            folder.rename(backup)
            count += 1
    return count


def sync_symlinks(home_repo: Path, hermes_home: Path) -> tuple[int, int]:
    src = home_repo / ".agents/skills"
    if not src.is_dir():
        return 0, 0
    term_agents = hermes_home / "home/.agents"
    term_agents.mkdir(parents=True, exist_ok=True)
    agents_link = term_agents / "skills"
    if agents_link.is_symlink():
        if agents_link.resolve() != src.resolve():
            agents_link.unlink()
            agents_link.symlink_to(src)
    elif not agents_link.exists():
        agents_link.symlink_to(src)

    claude_skills = hermes_home / ".claude/skills"
    claude_skills.mkdir(parents=True, exist_ok=True)
    linked = 0
    for skill_dir in sorted(src.iterdir()):
        if not skill_dir.is_dir() or not (skill_dir / "SKILL.md").is_file():
            continue
        dst = claude_skills / skill_dir.name
        if dst.is_symlink():
            if dst.resolve() != skill_dir.resolve():
                dst.unlink()
                dst.symlink_to(skill_dir)
                linked += 1
        elif not dst.exists():
            dst.symlink_to(skill_dir)
            linked += 1

    pruned = 0
    src_prefix = str(src) + os.sep
    for entry in sorted(claude_skills.iterdir()):
        if not entry.is_symlink():
            continue
        target = os.readlink(entry)
        if target.startswith(src_prefix) and not entry.exists():
            entry.unlink()
            pruned += 1
    return linked, pruned


def pull_home(home_repo: Path) -> str:
    if not (home_repo / ".git").exists():
        return "home repo missing"
    r = subprocess.run(
        ["git", "-C", str(home_repo), "pull", "--quiet", "--ff-only"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if r.returncode != 0:
        return f"git pull failed ({r.returncode}): {(r.stderr or r.stdout).strip()[:200]}"
    return "ok"


def main() -> int:
    hermes_home = Path(os.environ.get("HERMES_HOME", "/opt/data"))
    home_repo = Path(os.environ.get("HOME_REPO_DIR", str(hermes_home / "workspace/home")))
    status = pull_home(home_repo)
    linked, pruned = sync_symlinks(home_repo, hermes_home)
    archived = archive_overrides(home_repo, hermes_home) if status == "ok" else 0
    print(f"home-pull: {status} (linked={linked}, pruned={pruned}, archived={archived})")
    return 0 if status == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
