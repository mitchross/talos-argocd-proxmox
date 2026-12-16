"""Seed the read-only codex-reviewer profile from Git (/etc/hermes-codex-reviewer).

Runs as the hermes user during seed.sh. Creates the profile once, rewrites its Git-owned
config.yaml and SOUL.md on every start, links ponytail-review and read-only gh/codex state,
and fills missing Bot Mode roster fields in profile.yaml without clobbering desktop edits.
Never modifies the default profile.
"""
import os
import subprocess
import sys
from io import StringIO
from pathlib import Path

try:  # the Hermes venv ships ruamel, not PyYAML; CI has PyYAML
    from ruamel.yaml import YAML

    _yaml = YAML(typ="safe")
    _yaml.default_flow_style = False
except ImportError:
    _yaml = None
    import yaml as _pyyaml

SRC = Path(os.environ.get("CODEX_REVIEWER_SRC", "/etc/hermes-codex-reviewer"))
ROOT = Path(os.environ.get("HERMES_HOME", "/opt/data"))
HERMES = os.environ.get("HERMES_BIN", "/opt/hermes/bin/hermes")
PROFILE = "codex-reviewer"
TITLE = "Codex Reviewer"
COLOR = "#10b981"
DESCRIPTION = "Read-only second-model diff and PR reviewer pinned to openai-codex/gpt-6.3-astra (low effort)."
PROFILE_SH = (
    "export PATH=/opt/agents/bin:/opt/rust/cargo/bin:/usr/local/go/bin:$PATH\n"
    "export XDG_CACHE_HOME=/opt/scratch/cache\n"
)


def log(msg: str) -> None:
    print(f"[seed] {PROFILE}: {msg}", flush=True)


def write(path: Path, text: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text)
    tmp.chmod(mode)
    tmp.replace(path)


def load(text: str):
    return _yaml.load(text) if _yaml else _pyyaml.safe_load(text)


def dump(data) -> str:
    if not _yaml:
        return _pyyaml.safe_dump(data, sort_keys=False)
    buf = StringIO()
    _yaml.dump(data, buf)
    return buf.getvalue()


def run(*args: str, check: bool = False):
    r = subprocess.run([HERMES, *args], capture_output=True, text=True, timeout=600)
    if r.returncode != 0:
        log(f"{' '.join(args[:4])} failed ({r.returncode}): {(r.stderr or r.stdout).strip()[-300:]}")
        if check:
            raise RuntimeError(args)
    return r


def ensure_symlink(link: Path, target: Path) -> None:
    link.parent.mkdir(parents=True, exist_ok=True)
    if link.is_symlink():
        if link.resolve() == target.resolve():
            return
        link.unlink()
    elif link.exists():
        return
    link.symlink_to(target)


def seed_profile() -> None:
    home = ROOT / "profiles" / PROFILE
    if not (home / "config.yaml").exists():
        log(f"creating profile {PROFILE}")
        run("profile", "create", PROFILE, "--no-skills", "--no-alias", "--description", DESCRIPTION, check=True)

    write(home / "config.yaml", (SRC / "config.yaml").read_text())
    write(home / "SOUL.md", (SRC / "SOUL.md").read_text())

    meta_path = home / "profile.yaml"
    meta = (load(meta_path.read_text()) if meta_path.exists() else None) or {}
    meta.setdefault("description", DESCRIPTION)
    bots = meta.setdefault("ui_meta", {}).setdefault("hermes-bots", {})
    for k, v in {
        "title": TITLE,
        "color": COLOR,
        "description": DESCRIPTION,
        "sectionId": "core",
        "sectionName": "Core",
    }.items():
        bots.setdefault(k, v)
    write(meta_path, dump(meta))

    matches = list((ROOT / "workspace/home/.agents/skills").glob("ponytail-review/SKILL.md"))
    if not matches:
        matches = list((ROOT / "skills").glob("**/ponytail-review/SKILL.md"))
    if len(matches) == 1:
        ensure_symlink(home / "skills" / "review" / "ponytail-review", matches[0].parent)

    # Non-secret placeholder stops Kanban dispatcher warnings on multiplexed config loads.
    write(
        home / ".env",
        "# Git owns this file (seed-codex-reviewer.py).\nCLOUDFLARE_API_TOKEN=not-for-this-profile\n",
        0o600,
    )

    term_home = home / "home"
    write(term_home / ".profile", PROFILE_SH)
    if (ROOT / ".codex").exists():
        ensure_symlink(term_home / ".codex", ROOT / ".codex")
    if (ROOT / ".config" / "gh").exists():
        ensure_symlink(term_home / ".config" / "gh", ROOT / ".config" / "gh")
    if (ROOT / ".gitconfig").exists():
        ensure_symlink(term_home / ".gitconfig", ROOT / ".gitconfig")


def main() -> int:
    try:
        seed_profile()
        log("done")
        return 0
    except Exception as exc:
        log(f"failed: {exc!r}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
