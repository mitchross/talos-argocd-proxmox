#!/usr/bin/env python3
"""Restore the module omitted by the legacy get-codex installer."""
import hashlib
from pathlib import Path
from urllib.request import urlopen

REVISION = "c5f585f8f8568ed0677eb2e70fe830c4c483e2a2"
MODULE = "hindsight-integrations/codex/scripts/lib/upgrade_notice.py"
MARKETPLACE = Path(".claude/plugins/marketplaces/hindsight") / MODULE
SHA256 = "3584ac345ec56997eabc2afa58cc3d6f80104b0388699edb6393d21d037cbaf8"


def repair(home):
    scripts = home / ".hindsight/codex/scripts"
    hook = scripts / "session_start.py"
    target = scripts / "lib/upgrade_notice.py"
    if target.exists() or target.is_symlink() or not hook.is_file() or not target.parent.is_dir():
        return
    if "from lib.upgrade_notice import upgrade_notice" not in hook.read_text():
        return

    cached = home / MARKETPLACE
    data = cached.read_bytes() if cached.is_file() else b""
    if hashlib.sha256(data).hexdigest() != SHA256:
        with urlopen(f"https://raw.githubusercontent.com/hindsightai/hindsight/{REVISION}/{MODULE}", timeout=10) as response:
            data = response.read(16384)
        if hashlib.sha256(data).hexdigest() != SHA256:
            raise ValueError("Hindsight upgrade notice checksum mismatch")
    with target.open("xb") as output:
        output.write(data)


if __name__ == "__main__":
    repair(Path.home())
