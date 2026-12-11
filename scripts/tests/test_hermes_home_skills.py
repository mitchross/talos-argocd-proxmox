"""Guard K8s Hermes shared home skills wiring: external_dirs, hourly home-pull, and pod symlinks."""
import importlib.util
from pathlib import Path
import subprocess

import yaml

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "my-apps/development/hermes"

spec = importlib.util.spec_from_file_location("home_pull", APP / "cron/home-pull.py")
home_pull = importlib.util.module_from_spec(spec)
spec.loader.exec_module(home_pull)


def test_hermes_config_loads_home_external_dirs():
    cfg = yaml.safe_load((APP / "config/config.yaml").read_text())
    assert "/opt/data/workspace/home/.agents/skills" in cfg["skills"]["external_dirs"]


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
    subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True)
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
