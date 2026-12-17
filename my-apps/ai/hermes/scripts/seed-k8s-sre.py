"""Seed the k8s-cluster-monitor-agent profile from Git (/etc/hermes-k8s-sre). Runs as the hermes user during seed.sh.

Rewrites config.yaml (and SOUL.md when Git has one) on every start. Copies MEMORY.md and USER.md only
when missing, so the bot's own memory edits survive. Never modifies the default profile.
"""
import os
import subprocess
import sys
from pathlib import Path

SRC = Path(os.environ.get("K8S_SRE_SRC", "/etc/hermes-k8s-sre"))
ROOT = Path(os.environ.get("HERMES_HOME", "/opt/data"))
HERMES = os.environ.get("HERMES_BIN", "/opt/hermes/bin/hermes")
PROFILE = "k8s-cluster-monitor-agent"
DESCRIPTION = "k8s talos cluster sre agent"


def log(msg: str) -> None:
    print(f"[seed] {PROFILE}: {msg}", flush=True)


def write(path: Path, text: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text)
    tmp.chmod(mode)
    tmp.replace(path)


def seed_profile() -> None:
    home = ROOT / "profiles" / PROFILE
    # Refuse a symlinked profile dir so a bad link can never overwrite the default profile.
    if home.is_symlink() or (home.exists() and home.resolve() != (ROOT.resolve() / "profiles" / PROFILE)):
        raise RuntimeError(f"{home} is a symlink or outside {ROOT}/profiles; not writing")
    if not (home / "config.yaml").exists():
        log(f"creating profile {PROFILE}")
        r = subprocess.run([HERMES, "profile", "create", PROFILE, "--no-alias", "--description", DESCRIPTION],
                           capture_output=True, text=True, timeout=600)
        if r.returncode != 0:
            raise RuntimeError((r.stderr or r.stdout).strip()[-300:])

    write(home / "config.yaml", (SRC / "config.yaml").read_text())
    if (SRC / "SOUL.md").exists():
        write(home / "SOUL.md", (SRC / "SOUL.md").read_text())
    for name in ("MEMORY.md", "USER.md"):
        dst = home / "memories" / name
        if not dst.exists() and (SRC / name).exists():
            write(dst, (SRC / name).read_text())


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
