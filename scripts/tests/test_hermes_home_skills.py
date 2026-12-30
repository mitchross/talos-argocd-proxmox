"""Guard K8s Hermes shared home skills wiring: external_dirs, hourly home-pull, and pod symlinks."""
import fcntl
import hashlib
import importlib.util
from pathlib import Path
import subprocess

import yaml

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "my-apps/ai/hermes"

spec = importlib.util.spec_from_file_location("home_pull", APP / "cron/home-pull.py")
home_pull = importlib.util.module_from_spec(spec)
spec.loader.exec_module(home_pull)


def test_hermes_config_loads_home_external_dirs():
    cfg = yaml.safe_load((APP / "config/config.yaml").read_text())
    assert "/opt/data/workspace/home/.agents/skills" in cfg["skills"]["external_dirs"]


def test_home_refresh_preserves_overrides_outside_the_search_path(tmp_path, monkeypatch):
    repo = tmp_path / "workspace/home"
    shared = repo / ".agents/skills"
    live = tmp_path / "skills"
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    monkeypatch.setenv("HOME_REPO_DIR", str(repo))
    for root in (shared, live / "dev", live / ".archive"):
        folder = root / "example"
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text("---\nname: example\ndescription: test\n---\n")
    local = live / "dev/example"
    (local / "notes.md").write_text("preserve me")
    (live / "dev/other").mkdir()
    (live / "dev/other/SKILL.md").write_text("local only")
    monkeypatch.setattr(home_pull, "pull_home", lambda _: "failed")
    assert home_pull.main() == 1
    assert local.exists()
    monkeypatch.setattr(home_pull, "pull_home", lambda _: "ok")
    assert home_pull.main() == 0
    assert not local.exists()
    assert (live / ".archive/example/SKILL.md").is_file()
    assert (live / "dev/other/SKILL.md").read_text() == "local only"
    assert (shared / "example/SKILL.md").is_file()
    local.mkdir()
    (local / "SKILL.md").write_text("reinstalled")
    assert home_pull.main() == 0
    assert home_pull.main() == 0
    saved = tmp_path / ".skill-sync/home-overrides"
    assert len(list(saved.rglob("dev/example/SKILL.md"))) == 2
    assert next(saved.rglob("dev/example/notes.md")).read_text() == "preserve me"


def test_busy_and_operational_skills_stay_put(tmp_path):
    repo = tmp_path / "workspace/home"
    live = tmp_path / "skills"
    for name in ("busy", "homelab-ops", "hermes-change-placement"):
        for root in (repo / ".agents/skills", live / "devops"):
            (root / name).mkdir(parents=True)
            (root / name / "SKILL.md").write_text("skill")
    (live / ".locks").mkdir()
    lock = live / ".locks" / (hashlib.sha256(b"busy").hexdigest() + ".lock")
    with lock.open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        assert home_pull.archive_overrides(repo, tmp_path) == 0
    assert home_pull.archive_overrides(repo, tmp_path) == 1
    assert not (live / "devops/busy").exists()
    assert len(list(live.rglob("SKILL.md"))) == 2


def test_kustomize_and_cron_ship_home_pull():
    docs = list(yaml.safe_load_all(subprocess.check_output(["kubectl", "kustomize", str(APP)], text=True)))
    scripts = next(d for d in docs if d["kind"] == "ConfigMap" and "seed.sh" in d.get("data", {}))
    assert "cron-home-pull.py" in scripts["data"]
    assert "home-pull|" in scripts["data"]["cron-jobs.txt"]
    assert "home-pull.py" in scripts["data"]["seed.sh"]


def test_sync_symlinks_links_new_and_prunes_removed_skills(tmp_path):
    hermes_home = tmp_path / "data"
    home_repo = hermes_home / "workspace/home"
    skills = home_repo / ".agents/skills"
    for name in ("explain", "expo-router"):
        d = skills / name
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text(f"---\nname: {name}\n---\n")

    # Existing unrelated skill in .claude/skills must stay untouched.
    unrelated = hermes_home / ".claude/skills/custom-local"
    unrelated.mkdir(parents=True)
    (unrelated / "SKILL.md").write_text("local")

    linked, pruned = home_pull.sync_symlinks(home_repo, hermes_home)
    assert (linked, pruned) == (2, 0)
    assert (hermes_home / "home/.agents/skills").is_symlink()
    assert (hermes_home / "home/.agents/skills").resolve() == skills.resolve()
    assert (hermes_home / ".claude/skills/explain").resolve() == (skills / "explain").resolve()
    assert (hermes_home / ".claude/skills/expo-router").resolve() == (skills / "expo-router").resolve()
    assert (unrelated / "SKILL.md").read_text() == "local"

    # Remove one skill from home and re-sync: dangling link is pruned, others remain.
    (skills / "expo-router/SKILL.md").unlink()
    (skills / "expo-router").rmdir()
    linked2, pruned2 = home_pull.sync_symlinks(home_repo, hermes_home)
    assert (linked2, pruned2) == (0, 1)
    assert not (hermes_home / ".claude/skills/expo-router").is_symlink()
    assert (hermes_home / ".claude/skills/explain").is_symlink()
    assert (unrelated / "SKILL.md").read_text() == "local"


def test_pull_home_fast_forwards_local_remote(tmp_path):
    origin = tmp_path / "origin.git"
    work = tmp_path / "work"
    clone = tmp_path / "clone"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True)
    (work / "README.md").write_text("v1\n")
    for args in (
        ["add", "README.md"],
        ["-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-qm", "v1"],
        ["remote", "add", "origin", str(origin)],
        ["push", "-q", "-u", "origin", "main"],
    ):
        subprocess.run(["git", "-C", str(work), *args], check=True)
    subprocess.run(["git", "clone", "-q", str(origin), str(clone)], check=True)

    (work / "README.md").write_text("v2\n")
    for args in (
        ["add", "README.md"],
        ["-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-qm", "v2"],
        ["push", "-q"],
    ):
        subprocess.run(["git", "-C", str(work), *args], check=True)

    assert home_pull.pull_home(clone) == "ok"
    assert (clone / "README.md").read_text() == "v2\n"
