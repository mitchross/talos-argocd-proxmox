"""Guard the codex-reviewer profile: read-only Codex model, ConfigMap wiring, and safe seeding."""
import os
from pathlib import Path
import subprocess
import sys

import yaml

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "my-apps/development/hermes"
REV = APP / "codex-reviewer"


def test_codex_reviewer_config_is_read_only_codex():
    cfg = yaml.safe_load((REV / "config.yaml").read_text())
    assert cfg["model"] == {"provider": "openai-codex", "default": "gpt-6.1-sol"}
    assert cfg["agent"]["reasoning_effort"] == "high"
    assert cfg["fallback_providers"] == []
    assert cfg["memory"]["memory_enabled"] is False
    assert "hindsight" in cfg["plugins"]["disabled"]
    deny = set(cfg["approvals"]["deny"])
    for blocked in ("git push*", "git commit*", "gh pr merge*", "gh pr create*", "kubectl *"):
        assert blocked in deny, blocked


def test_configmap_and_deployment_ship_codex_reviewer():
    docs = list(yaml.safe_load_all(subprocess.check_output(["kubectl", "kustomize", str(APP)], text=True)))
    cm = next(d for d in docs if d["kind"] == "ConfigMap" and d["metadata"]["name"].startswith("hermes-codex-reviewer"))
    assert set(cm["data"]) == {"config.yaml", "SOUL.md"}
    scripts = next(d for d in docs if d["kind"] == "ConfigMap" and "seed.sh" in d.get("data", {}))
    assert "seed-codex-reviewer.py" in scripts["data"]
    assert "seed-codex-reviewer.py" in scripts["data"]["seed.sh"]
    deployment = next(d for d in docs if d["kind"] == "Deployment" and d["metadata"]["name"] == "hermes")
    mounts = {
        m["mountPath"]
        for c in deployment["spec"]["template"]["spec"]["initContainers"]
        for m in c.get("volumeMounts", [])
    }
    assert "/etc/hermes-codex-reviewer" in mounts


def test_seed_codex_reviewer_never_writes_default_profile(tmp_path):
    root = tmp_path / "root"
    skill = root / "workspace/home/.agents/skills/ponytail-review"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("ponytail-review")
    (root / ".codex").mkdir()
    (root / ".config/gh").mkdir(parents=True)
    (root / ".gitconfig").write_text("[user]\n\tname = Test\n")

    fake = tmp_path / "hermes"
    fake.write_text('#!/bin/sh\nif [ "$1" = profile ] && [ "$2" = create ]; then mkdir -p "$HERMES_HOME/profiles/$3"; fi\n')
    fake.chmod(0o755)
    env = {
        **os.environ,
        "HERMES_HOME": str(root),
        "HERMES_BIN": str(fake),
        "CODEX_REVIEWER_SRC": str(REV),
    }
    out = subprocess.run([sys.executable, str(APP / "scripts/seed-codex-reviewer.py")], env=env, capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + out.stderr
    assert not (root / "config.yaml").exists()
    profile = root / "profiles/codex-reviewer"
    assert (profile / "config.yaml").exists()
    assert (profile / "SOUL.md").exists()
    assert (profile / "skills/review/ponytail-review").is_symlink()
    assert (profile / "home/.codex").is_symlink()
    assert (profile / "home/.config/gh").is_symlink()
    meta = yaml.safe_load((profile / "profile.yaml").read_text())
    assert meta["ui_meta"]["hermes-bots"]["title"] == "Codex Reviewer"
