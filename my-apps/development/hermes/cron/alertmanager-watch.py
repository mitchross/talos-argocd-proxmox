#!/usr/bin/env python3
"""Alertmanager watch (no LLM): one Hermes Kanban triage card per NEW actionable alert group.

Silent when nothing is new. Seen fingerprints live in $HERMES_HOME/state/alertmanager-watch.json;
a fingerprint that stops firing is pruned, so a re-fire counts as new. The first run records what is
already firing without cards. Once a day it also runs
restore-canary-drill.py --check and opens one card per month when the drill is failed or stale.
--dry-run prints the cards instead of creating them and leaves the state file alone.
"""
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
    LOCAL_TZ = ZoneInfo("America/Detroit")
except Exception:  # no tzdata: EST is close enough for a 40-minute window
    LOCAL_TZ = dt.timezone(dt.timedelta(hours=-5))

AM = os.environ.get("ALERTMANAGER_URL", "http://kube-prometheus-stack-alertmanager.prometheus-stack.svc:9093")
QUERY = "/api/v2/alerts?active=true&silenced=false&inhibited=false"
HOME = Path(os.environ.get("HERMES_HOME", "/opt/data"))
STATE = HOME / "state" / "alertmanager-watch.json"
H = "/opt/hermes/bin/hermes"
DRILL = Path(__file__).resolve().parent / "restore-canary-drill.py"

IGNORED_NAMES = {"Watchdog", "InfoInhibitor"}
IGNORED_SEVERITIES = {"none", "info"}
# Same matcher and window as the shed-router-reboot mute in monitoring/metrics/prometheus-stack/values.yaml.
SHED_NODE = re.compile(r"talos-prod-cluster-v2-hp-micro-workers-.*")
SHED_START, SHED_END = dt.time(2, 35), dt.time(3, 15)


def shed_noise(labels, now):
    local = now.astimezone(LOCAL_TZ).time()
    return bool(SHED_NODE.fullmatch(labels.get("node", ""))) and SHED_START <= local < SHED_END


def actionable(alert, now):
    labels = alert.get("labels") or {}
    if labels.get("alertname") in IGNORED_NAMES or labels.get("severity", "") in IGNORED_SEVERITIES:
        return False
    return not shed_noise(labels, now)


def scope(labels):
    parts = [labels[k] for k in ("namespace", "node") if labels.get(k)]
    return "/".join(parts) or "cluster"


def group_new(alerts, seen, now):
    """{alertname: [alert, ...]} of actionable alerts not in seen, or re-fired (new startsAt) since."""
    groups = {}
    for a in alerts:
        prev = seen.get(a["fingerprint"])
        if actionable(a, now) and (prev is None or prev.get("startsAt") != a.get("startsAt")):
            groups.setdefault(a["labels"].get("alertname", "unknown"), []).append(a)
    return groups


def card(name, alerts):
    """(title, body, idempotency key) for one alertname group."""
    alerts = sorted(alerts, key=lambda a: a["fingerprint"])
    scopes = sorted({scope(a["labels"]) for a in alerts})
    where = ", ".join(scopes[:3]) + (f" +{len(scopes) - 3} more" if len(scopes) > 3 else "")
    title = f"homelab alert: {name} {where}"
    # startsAt changes when an alert re-fires, so a re-fire gets a new card instead of the old one's id.
    occ = [f"{a['fingerprint']}@{a.get('startsAt', '')}" for a in alerts]
    key = "alertmanager-watch:" + (occ[0] if len(occ) == 1 else hashlib.sha256(",".join(occ).encode()).hexdigest()[:16])
    lines = [
        f"Alertmanager reported {len(alerts)} new firing alert(s) named {name}.",
        "",
        "Triage read-only first (kubectl get/describe/logs, Prometheus, Loki). PR-only fixes: change Git via a PR,"
        " never kubectl apply/edit; never merge. If it is expected noise, say so and propose a narrow mute or rule fix.",
        "",
    ]
    for a in alerts:
        lines.append(f"## {scope(a['labels'])} (fingerprint {a['fingerprint']})")
        lines.append(f"startsAt: {a.get('startsAt', '?')}")
        lines.append("labels: " + ", ".join(f"{k}={v}" for k, v in sorted(a["labels"].items())))
        for k, v in sorted((a.get("annotations") or {}).items()):
            lines.append(f"{k}: {v}")
        if a.get("generatorURL"):
            lines.append(f"generatorURL: {a['generatorURL']}")
        lines.append("")
    return title, "\n".join(lines), key


def mark(seen, alerts, name, now):
    for a in alerts:
        seen[a["fingerprint"]] = {"alertname": name, "startsAt": a.get("startsAt"), "first_seen": now.strftime("%Y-%m-%dT%H:%M:%SZ")}


def load_state():
    """{} when the file is missing; None when it is unreadable, so the run stops instead of re-baselining."""
    try:
        return json.loads(STATE.read_text())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        print(f"alertmanager-watch: unreadable state {STATE}: {e}; fix or delete it")
        return None


def save_state(state):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=STATE.parent, prefix=".alertmanager-watch.")
    with os.fdopen(fd, "w") as f:
        json.dump(state, f, indent=1, sort_keys=True)
    os.replace(tmp, STATE)


def create_card(title, body, key):
    r = subprocess.run([H, "kanban", "create", title, "--body-file", "-", "--idempotency-key", key,
                        "--created-by", "alertmanager-watch", "--json"],
                       input=body, capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).strip()[-300:])
    try:  # the CLI may print helper lines before the JSON
        out = json.loads(r.stdout[r.stdout.index("{"):])
        return out.get("id") or out.get("task_id") or "?"
    except ValueError:
        m = re.search(r"\bt_[0-9a-f]+\b", r.stdout)
        return m.group(0) if m else "?"


def fetch_alerts(url=AM + QUERY, timeout=20):
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return json.load(resp)


def restore_check(state, now, dry):
    """Daily: one card per month while the restore-canary drill is failed or older than 35 days."""
    today = now.strftime("%Y-%m-%d")
    if state.get("restore_check_day") == today and not dry:
        return []
    try:
        r = subprocess.run([sys.executable, str(DRILL), "--check"], capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as e:
        return [f"restore-canary check error: {e}"]
    msg = (r.stdout or r.stderr).strip()
    if r.returncode not in (0, 1):
        return [f"restore-canary check error: {msg}"]  # retry next run; day not marked
    state["restore_check_day"] = today
    key = f"restore-canary-drill:{now.strftime('%Y-%m')}"
    if r.returncode == 0 or (state.get("restore_card") == key and not dry):
        return []
    title = "homelab alert: RestoreCanaryDrillStale restore-canary"
    body = (f"{msg}\n\nRun the drill: python3 /opt/data/scripts/restore-canary-drill.py (namespace restore-canary only;"
            " see docs/disaster-recovery.md#the-restore-canary). Triage read-only first; PR-only fixes.")
    if dry:
        return [f"[dry-run] would create card {title!r} key={key}\n{body}"]
    try:
        cid = create_card(title, body, key)
        state["restore_card"] = key
        return [f"restore-canary drill stale/failed -> card {cid}: {msg}"]
    except (RuntimeError, OSError, subprocess.SubprocessError) as e:
        state.pop("restore_check_day", None)
        return [f"restore-canary card create failed: {e}"]


def main(dry=False, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    state = load_state()
    if state is None:
        return
    seen = state.setdefault("seen", {})
    out = []
    try:
        alerts = fetch_alerts()
    except Exception as e:  # unreachable or bad JSON: say so once, keep state
        print(f"alertmanager-watch: Alertmanager unreachable: {e}")
        alerts = None
    if alerts is not None:
        current = {a["fingerprint"] for a in alerts if actionable(a, now)}
        for fp in [fp for fp in seen if fp not in current]:
            del seen[fp]
        if not state.get("baselined") and not dry:  # no card flood for alerts firing before this job existed
            state["baselined"] = True
            groups = group_new(alerts, seen, now)
            for name, group in groups.items():
                mark(seen, group, name, now)
            if groups:
                out.append(f"alertmanager-watch: baseline, {len(current)} alert(s) already firing, not carded: {', '.join(sorted(groups))}")
        for name, group in sorted(group_new(alerts, seen, now).items()):
            title, body, key = card(name, group)
            if dry:
                out.append(f"[dry-run] would create card {title!r} key={key}\n{body}")
                continue
            try:
                cid = create_card(title, body, key)
            except (RuntimeError, OSError, subprocess.SubprocessError) as e:
                out.append(f"alertmanager-watch: card create failed for {name}: {e}")
                continue  # not marked seen, so the next run retries
            mark(seen, group, name, now)
            out.append(f"new alert {name} ({len(group)}x {', '.join(sorted({scope(a['labels']) for a in group}))}) -> card {cid}")
    out += restore_check(state, now, dry)
    if not dry:
        save_state(state)
    if out:
        print("\n".join(out))


if __name__ == "__main__":
    main(dry="--dry-run" in sys.argv)
