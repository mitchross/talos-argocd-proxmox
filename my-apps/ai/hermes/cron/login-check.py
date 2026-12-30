#!/usr/bin/env python3
"""Check hosted logins without generating model traffic or saving CLI output."""
import json
import os
from pathlib import Path
import subprocess

HOME = Path(os.environ.get("HERMES_HOME", "/opt/data"))


def check(*args):
    try:
        result = subprocess.run(args, env={**os.environ, "HOME": str(HOME)}, timeout=60,
                                capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if args[0] == "/opt/hermes/bin/hermes":
            if result.returncode:
                return None
            # Empty pools print nothing. A rate limit keeps the login valid.
            entries = [line for line in result.stdout.splitlines() if line.lstrip().startswith("#")]
            if not entries and result.stdout.strip():
                return None
            return any(" signed out" not in line and " auth failed" not in line for line in entries)
        if args[0] == "codex":
            checks = json.loads(result.stdout)["checks"]
            auth = checks["auth.credentials"]["status"]
            if auth == "fail":
                return False
            ws = checks["network.websocket_reachability"]
            if any(s in ws["summary"].lower() for s in ("401", "unauthorized")):
                return False
            return True if auth == "ok" and ws["status"] == "ok" else None
        if args[0] == "claude":
            return json.loads(result.stdout)["loggedIn"]
        return {0: True, 1: False}.get(result.returncode)
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError):
        return None


def main():
    results = {
        "codex": check("codex", "doctor", "--json"),
        "hermes-codex": check("/opt/hermes/bin/hermes", "auth", "list", "openai-codex"),
        "hermes-claude": check("/opt/hermes/bin/hermes", "auth", "list", "anthropic"),
        "claude": check("claude", "auth", "status"),
        "antigravity": check("agy", "login", "--status"),
    }
    path = HOME / "state/login-check.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(results))
    tmp.replace(path)


if __name__ == "__main__":
    main()
