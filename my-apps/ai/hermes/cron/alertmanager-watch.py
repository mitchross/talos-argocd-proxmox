#!/usr/bin/env python3
"""Alertmanager watch (no LLM): one Hermes Kanban triage card per NEW actionable alert group.

Silent when nothing is new. Seen fingerprints live in $HERMES_HOME/state/alertmanager-watch.json;
a fingerprint that stops firing is pruned, so a re-fire counts as new. The first run records what is
already firing without cards. A blocked alert card is completed once none of its alerts fired for
CLEAR_AFTER, with the last finding kept in the summary and printed. A card that names a PR stays.
The shed node's offline alerts share one card per outage.
Once a day it also runs restore-canary-drill.py --check and opens one card per month when the drill is failed or stale.
Cards go to the default profile pinned to the local model, at most MAX_ACTIVE at once; the rest wait
unassigned on the board (found by created_by + model) and are assigned as slots free up.
--dry-run prints the cards instead of creating them and leaves the state file alone.
"""
import datetime as dt
import hashlib
import json
import os
import re
import sqlite3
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
MODEL = "muse-glimmer-1.5-30b-uncensored"  # vLLM directly, no cloud fallback
LEGACY_MODELS = {"qwen4-35b-a3b"}  # keep queued/running pre-rename cards in MAX_ACTIVE accounting
WORKER = ["--provider", "homelab-vllm", "--model", MODEL, "--max-runtime", "20m", "--max-retries", "1"]
BOARD = ASSIGNEE = "default"
CLEAR_AFTER = dt.timedelta(hours=6)  # a flapping node clears and re-fires within hours
CHECK_GAP = dt.timedelta(hours=1)  # a longer hole between checks can hide a re-fire, so the quiet time starts over
CLOSE_MAX = 20  # cards closed per run, so a backlog can't outlast the 15-minute schedule
MAX_ACTIVE = 2  # running + assigned-ready alert cards; the model server has 3 slots shared with the apps
RULES = """Rules (read-only triage):
- Read only: kubectl get/describe/logs/top, Prometheus http://kube-prometheus-stack-prometheus.prometheus-stack.svc:9090,
  Loki http://loki-read.loki-stack.svc:3100. Never kubectl apply/edit/patch/delete/scale/rollout restart, helm, argocd sync or talosctl writes.
- PR-only fixes: a Git fix is a PR on mitchross/talos-argocd-proxmox from a fresh worktree on a feature branch. Never push main, never merge.
- A live action needed (restart, delete, scale, drill): kanban_block with the exact command and why. Mitch runs it.
- Expected noise: say so and propose a narrow mute or rule fix as a PR.
- Finish with kanban_complete: cause in 3-5 lines, the evidence, and the PR link or the blocked command. If unsure, kanban_block with what you found.
"""

IGNORED_NAMES = {"Watchdog", "InfoInhibitor"}
IGNORED_SEVERITIES = {"none", "info"}
# Same matcher and window as the shed-router-reboot mute in monitoring/metrics/prometheus-stack/values.yaml.
SHED_NODE = re.compile(r"talos-prod-cluster-v2-hp-micro-workers-.*")
SHED_START, SHED_END = dt.time(2, 35), dt.time(3, 15)
SHED_OFFLINE = {"KubeletInstanceUnreachable", "KubeNodeNotReady", "KubeNodeReadinessFlapping", "KubeNodeUnreachable"}
SHED_GROUP = "ShedNodeOffline"
SHED_QUIET = dt.timedelta(hours=6)  # the link flaps for hours; an outage ends after this long without an offline alert
SHED_HINT = """The shed node sits behind a Wi-Fi bridge and runs on solar power. This card covers the whole outage: later offline alerts get no card.
Tell a link fault from a power fault: compare node_boot_time_seconds before and after. No new boot means the link dropped."""


def shed_noise(labels, now):
    local = now.astimezone(LOCAL_TZ).time()
    return bool(SHED_NODE.fullmatch(labels.get("node", ""))) and SHED_START <= local < SHED_END


def group_name(labels):
    """The alertname, or SHED_GROUP for the alerts that only say the shed node is offline."""
    name = labels.get("alertname", "unknown")
    return SHED_GROUP if name in SHED_OFFLINE and SHED_NODE.fullmatch(labels.get("node", "")) else name


def actionable(alert, now):
    labels = alert.get("labels") or {}
    if labels.get("alertname") in IGNORED_NAMES or labels.get("severity", "") in IGNORED_SEVERITIES:
        return False
    return not shed_noise(labels, now)


def scope(labels):
    parts = [labels[k] for k in ("namespace", "node") if labels.get(k)]
    return "/".join(parts) or "cluster"


def group_new(alerts, seen, now):
    """{group name: [alert, ...]} of actionable alerts not in seen, or re-fired (new startsAt) since."""
    groups = {}
    for a in alerts:
        prev = seen.get(a["fingerprint"])
        if actionable(a, now) and (prev is None or prev.get("startsAt") != a.get("startsAt")):
            groups.setdefault(group_name(a["labels"]), []).append(a)
    return groups


def card(name, alerts):
    """(title, body, idempotency key) for one group."""
    shed = name == SHED_GROUP
    match = f'alertname=~"{"|".join(sorted(SHED_OFFLINE))}"' if shed else f'alertname="{name}"'
    node = f""" --data-urlencode 'filter=node=~"{SHED_NODE.pattern}"'""" if shed else ""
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
        f"First check it still fires: curl -sG {AM}/api/v2/alerts --data-urlencode 'filter={match}'{node}."
        " If it returns [], say it resolved and kanban_complete.",
        "",
        *([SHED_HINT, ""] if shed else []),
        RULES,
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


def hermes(*args, input_=None):
    r = subprocess.run([H, "kanban", "--board", BOARD, *args], input=input_, capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).strip()[-300:])
    return r.stdout


def board_cards():
    """(active, queued ids oldest first) for this job's local-model cards; None when the board can't be read."""
    try:
        out = hermes("list", "--json")
        rows = json.loads(out[out.index("["):])  # the CLI may print helper lines before the JSON
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError):
        return None
    mine = [t for t in rows if t.get("created_by") == "alertmanager-watch" and t.get("model_override") in ({MODEL} | LEGACY_MODELS)]
    active = sum(1 for t in mine if t.get("assignee") and t.get("status") in ("ready", "running"))
    queued = [t["id"] for t in sorted(mine, key=lambda t: t.get("created_at") or 0)
              if not t.get("assignee") and t.get("status") == "ready"]
    return active, queued


def create_card(title, body, key, assign=True):
    args = ["create", title, "--body-file", "-", "--idempotency-key", key, "--created-by", "alertmanager-watch",
            *WORKER, "--json"] + (["--assignee", ASSIGNEE] if assign else [])
    out = hermes(*args, input_=body)
    try:  # the CLI may print helper lines before the JSON
        res = json.loads(out[out.index("{"):])
        cid = res.get("id") or res.get("task_id") or "?"
        if assign and cid != "?" and not res.get("assignee"):  # idempotent hit on an earlier queued card
            hermes("assign", cid, ASSIGNEE)
        return cid
    except ValueError:
        m = re.search(r"\bt_[0-9a-f]+\b", out)
        return m.group(0) if m else "?"


def drain_queue():
    """Assign queued cards while fewer than MAX_ACTIVE are active; returns the active count (MAX_ACTIVE if unknown)."""
    cards = board_cards()
    if cards is None:
        return MAX_ACTIVE  # can't see the board: queue new cards rather than flood
    active, queued = cards
    for cid in queued[:max(0, MAX_ACTIVE - active)]:
        try:
            hermes("assign", cid, ASSIGNEE)
            active += 1
        except (RuntimeError, OSError, subprocess.SubprocessError) as e:
            print(f"alertmanager-watch: could not assign queued card {cid}: {e}")
            break  # retry next run
    return active


def submit(state, title, body, key):
    """Create one card, assigned now if a slot is free, else left unassigned for a later drain."""
    assign = state["_active"] < MAX_ACTIVE
    cid = create_card(title, body, key, assign=assign)
    if assign:
        state["_active"] += 1
        return f"card {cid}"
    return f"card {cid} (queued)"


def blocked_alert_cards():
    """[(id, fingerprints, last finding)] for this job's blocked cards; the CLI list has no card bodies.

    The shed card also carries SHED_GROUP, because offline alerts that joined the outage later are not in its body."""
    conn = sqlite3.connect(f"file:{HOME / 'kanban.db'}?mode=ro", uri=True, timeout=5)
    try:
        rows = conn.execute(
            "select t.id, t.title, t.body, (select payload from task_events where task_id = t.id and kind = 'blocked' order by id desc limit 1)"
            " from tasks t where t.status = 'blocked' and t.created_by = 'alertmanager-watch' order by t.created_at").fetchall()
    finally:
        conn.close()
    return [(cid, set(re.findall(r"\(fingerprint ([0-9a-f]+)\)", body or "")) | ({SHED_GROUP} if SHED_GROUP in title else set()),
             json.loads(payload or "{}").get("reason") or "")
            for cid, title, body, payload in rows]


def close_cleared(state, now, dry):
    """Complete blocked cards whose alerts have all been quiet for CLEAR_AFTER."""
    try:
        alerts = fetch_alerts(AM + "/api/v2/alerts?active=true")  # silenced alerts still fire, so count them
        cards = blocked_alert_cards()
    except Exception as e:
        return [f"alertmanager-watch: cleared-card check failed: {e}"]
    if not any(a["labels"].get("alertname") == "Watchdog" for a in alerts):
        return []  # Watchdog always fires; without it the list is not proof that anything cleared
    firing = {a["fingerprint"] for a in alerts} | {group_name(a["labels"]) for a in alerts if group_name(a["labels"]) == SHED_GROUP}
    checked = state.get("cleared_checked")
    before = state.get("cleared", {}) if checked and now - dt.datetime.fromisoformat(checked) <= CHECK_GAP else {}
    cleared = {cid: before.get(cid, now.isoformat()) for cid, fps, finding in cards
               if fps and not fps & firing and finding != "initial_status" and not re.search(r"/pull/\d+|#\d+", finding)}
    due = [(cid, finding) for cid, _, finding in cards
           if cid in cleared and now - dt.datetime.fromisoformat(cleared[cid]) >= CLEAR_AFTER][:CLOSE_MAX]
    if dry:
        return [f"[dry-run] quiet blocked alert cards: {len(cleared)}, due to close: {len(due)}"]
    state["cleared"], state["cleared_checked"] = cleared, now.isoformat()
    closed, out = [], []
    for cid, finding in due:
        try:
            hermes("complete", cid, "--summary", f"Alert cleared since {cleared[cid][:16]}Z. Last finding: {finding[:1500] or 'none'}")
            closed.append(f"- {cid}: {' '.join(finding.split())[:200] or 'no finding'}")
            del cleared[cid]
        except (RuntimeError, OSError, subprocess.SubprocessError) as e:
            out.append(f"alertmanager-watch: could not close {cid}: {e}")
    return out + ([f"closed {len(closed)} cleared alert card(s). Reopen one if its finding still needs work:", *closed] if closed else [])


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
    body = (f"{msg}\n\nThe fix is usually a fresh drill: python3 /opt/data/scripts/restore-canary-drill.py (namespace"
            f" restore-canary only; see docs/disaster-recovery.md#the-restore-canary).\n\n{RULES}")
    if dry:
        return [f"[dry-run] would create card {title!r} key={key}\n{body}"]
    try:
        where = submit(state, title, body, key)
        state["restore_card"] = key
        return [f"restore-canary drill stale/failed -> {where}: {msg}"]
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
    if not dry:
        state["_active"] = drain_queue()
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
        shed_seen = state.get("shed_offline_seen")
        same_outage = bool(shed_seen) and now - dt.datetime.fromisoformat(shed_seen) < SHED_QUIET
        for name, group in sorted(group_new(alerts, seen, now).items()):
            if name == SHED_GROUP and same_outage:
                mark(seen, group, name, now)
                continue
            title, body, key = card(name, group)
            if dry:
                out.append(f"[dry-run] would create card {title!r} key={key}\n{body}")
                continue
            try:
                where = submit(state, title, body, key)
            except (RuntimeError, OSError, subprocess.SubprocessError) as e:
                out.append(f"alertmanager-watch: card create failed for {name}: {e}")
                continue  # not marked seen, so the next run retries
            mark(seen, group, name, now)
            out.append(f"new alert {name} ({len(group)}x {', '.join(sorted({scope(a['labels']) for a in group}))}) -> {where}")
        if any(group_name(a["labels"]) == SHED_GROUP and (same_outage or a["fingerprint"] in seen) for a in alerts):  # muted ones extend it too
            state["shed_offline_seen"] = now.isoformat()
    if alerts is not None:
        out += close_cleared(state, now, dry)
    out += restore_check(state, now, dry)
    if not dry:
        state.pop("_active", None)
        save_state(state)
    if out:
        print("\n".join(out))


if __name__ == "__main__":
    main(dry="--dry-run" in sys.argv)
