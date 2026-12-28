#!/usr/bin/env python3
"""Weekly memory and trim audit (no LLM).

Hindsight bank: re-queues failed consolidations, retries failed saves whose document got no newer
memories, refreshes pages whose last refresh failed or that are stale, and rebuilds a page from scratch
when its last full rebuild is too old (a normal refresh only adds facts and keeps outdated text).
Longhorn: sets unmapMarkSnapChainRemoved=enabled on the hermes-data volume when a rebuild lost it, and
lists volumes that hold far more than their files. Backups: reports when hermes-data has no good one for a day.
Last, it copies the pages to $HERMES_HOME/state/memory-audit/ and opens one Kanban card per ISO week that
asks an agent to check the page claims and save corrections. --dry-run changes nothing and prints the card.
Run it soon after the 02:45 UTC trim: a gap then is real bloat, later in the day it is that day's deleted blocks.
"""
import datetime as dt
import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HOME = Path(os.environ.get("HERMES_HOME", "/opt/data"))
API = os.environ.get("HINDSIGHT_API_URL", "http://hindsight-service.hindsight.svc.cluster.local:8888").rstrip("/")
PROM = os.environ.get("PROMETHEUS_URL", "http://kube-prometheus-stack-prometheus.prometheus-stack.svc:9090")
BANK = "hermes"
OUT = HOME / "state" / "memory-audit"
H = "/opt/hermes/bin/hermes"
BOARD = ASSIGNEE = "default"
PAGE_MAX_AGE_DAYS = 14
SAVE_WINDOW_DAYS = 7
BLOAT_GIB, BLOAT_RATIO = 20, 2.0
BACKUP_MAX_AGE_H = 24
KEEP_PAGE_COPIES = 4
GI = 1024 ** 3
TRIM_PATCH = '{"spec":{"unmapMarkSnapChainRemoved":"enabled"}}'

CARD = """Weekly memory audit for Hindsight bank `hermes`. Goal: the pages say what is true now.

Automatic checks this week:
{findings}

Do this:
1. Read {pages}. It holds this week's copy of every Hindsight page.
2. List each claim that can go out of date: a status, version, size, schedule, address or an "open" pull request.
3. Check each claim against Git (`git log origin/main`, the manifests), `gh pr view` or read-only kubectl.
4. For each group of wrong claims, call hindsight_retain with a document titled "Correction: <topic>".
   Give three parts: what memory claimed, what is true now, the evidence.
5. Check /opt/data/lessons.md the same way. A wrong lesson is a PR against my-apps/ai/hermes/config/lessons.md.

Rules:
- Read only on the cluster. No kubectl apply, edit, patch, delete, scale or rollout restart.
- A Git change is a PR on mitchross/talos-argocd-proxmox from a fresh worktree on a feature branch. Never push main, never merge.
- Do not delete Hindsight memories, documents or pages. Put a page that looks unused in the report for Mitch.
- Finish with kanban_complete: claims checked, corrections saved and what Mitch must decide.
"""


def ts(value):
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None


def token():
    """The pod env has the key; the copy the seed writes for Claude Code covers a shell that lacks it."""
    key = os.environ.get("HINDSIGHT_API_KEY")
    if key:
        return key
    try:
        return json.loads((HOME / ".hindsight" / "claude-code.json").read_text())["hindsightApiToken"]
    except (OSError, ValueError, KeyError):
        return ""


def api(path, method="GET", body=None):
    req = urllib.request.Request(
        f"{API}/v1/default/banks/{BANK}{path}", method=method, data=json.dumps(body or {}).encode() if method == "POST" else None,
        headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read() or b"{}")


def kc(*args):
    return subprocess.run(["kubectl", *args], capture_output=True, text=True, timeout=120, check=True).stdout


def refresh_reason(model, now):
    """(why, mode) for a page that needs a refresh, else None; mode "full" rebuilds the text from scratch."""
    trigger = model.get("trigger")
    if (isinstance(trigger, dict)
            and not trigger.get("refresh_cron")
            and not trigger.get("full_refresh_cron")
            and not trigger.get("refresh_after_consolidation")):
        return None
    full = ts(model.get("last_full_refreshed_at"))
    if full and (now - full).days >= PAGE_MAX_AGE_DAYS:
        return f"last rebuilt {(now - full).days} days ago", "full"
    done, failed = ts(model.get("last_refreshed_at")), ts(model.get("last_refresh_failed_at"))
    if failed and (not done or failed > done):
        return "the last refresh failed", None
    if model.get("is_stale"):
        return "stale", None
    return None


def lost_saves(now):
    """{document id: operation id} for recent failed saves that no later save of the same document covered."""
    lost = {}
    for op in api("/operations?status=failed&limit=100").get("operations") or []:
        made = ts(op.get("created_at"))
        if (op.get("task_type") or op.get("operation_type")) not in ("retain", "batch_retain"):
            continue
        if not made or (now - made).days >= SAVE_WINDOW_DAYS:
            continue
        meta = api(f"/operations/{op['id']}").get("result_metadata") or {}
        for doc in meta.get("document_ids") or []:
            try:
                d = api("/documents/" + urllib.parse.quote(doc, safe=""))
            except urllib.error.HTTPError:
                d = {}
            updated = ts(d.get("updated_at"))
            if not d.get("memory_unit_count") or not updated or updated < made:
                lost.setdefault(doc, op["id"])
    return lost


def hindsight(now, dry, out):
    """Repair what the API can repair; returns the pages."""
    failed = api("/stats").get("failed_consolidation") or 0
    if failed:
        if not dry:
            api("/consolidation/recover", "POST")
        out.append(f"- Hindsight: re-queued {failed} failed consolidations.")
    lost = lost_saves(now)
    for doc, op in sorted(lost.items()):
        try:
            if not dry:
                api(f"/operations/{op}/retry", "POST")
        except urllib.error.HTTPError as e:  # already queued again by its parent
            if e.code != 409:
                raise
    if lost:
        out.append(f"- Hindsight: retried {len(lost)} failed saves: {', '.join(sorted(lost))[:300]}.")
    listing = api("/mental-models?detail=content")
    pages = [m for m in listing.get("items") or [] if m.get("is_page") or m.get("is_knowledge_page")]
    for page in pages:
        need = refresh_reason(page, now)
        if need:
            why, mode = need
            if not dry:
                api(f"/mental-models/{page['id']}/refresh", "POST", {"mode": mode} if mode else None)
            out.append(f"- Hindsight: started a {'rebuild' if mode else 'refresh'} of page \"{page['name']}\" ({why}).")
    return pages


def pvc_of(volume):
    ks = (volume.get("status") or {}).get("kubernetesStatus") or {}
    return ks.get("namespace"), ks.get("pvcName")


def bloated(volumes, used):
    """Lines for volumes that hold much more than their filesystem uses; `used` maps (namespace, pvc) to bytes."""
    rows = []
    for v in volumes:
        ns, pvc = pvc_of(v)
        files, actual = used.get((ns, pvc)), float((v.get("status") or {}).get("actualSize") or 0)
        if files is not None and actual - files > BLOAT_GIB * GI and actual > BLOAT_RATIO * files:
            rows.append(f"- Longhorn: {ns}/{pvc} holds {actual / GI:.0f} GiB for {files / GI:.0f} GiB of files;"
                        " the daily trim does not free it.")
    return sorted(rows)


def trim(dry, out):
    volumes = json.loads(kc("-n", "longhorn-system", "get", "volumes.longhorn.io", "-o", "json"))["items"]
    for v in volumes:
        if pvc_of(v) == ("hermes", "hermes-data") and v["spec"].get("unmapMarkSnapChainRemoved") != "enabled":
            if not dry:
                kc("-n", "longhorn-system", "patch", "volumes.longhorn.io", v["metadata"]["name"],
                   "--type", "merge", "-p", TRIM_PATCH)
            out.append("- Longhorn: set unmapMarkSnapChainRemoved=enabled on hermes-data again; the volume had lost it.")
    query = urllib.parse.quote("max by (namespace, persistentvolumeclaim) (kubelet_volume_stats_used_bytes)")
    with urllib.request.urlopen(f"{PROM}/api/v1/query?query={query}", timeout=30) as resp:
        result = json.load(resp)["data"]["result"]
    used = {(r["metric"].get("namespace"), r["metric"].get("persistentvolumeclaim")): float(r["value"][1]) for r in result}
    out.extend(bloated(volumes, used))


BACKUP_POLICIES = (("hermes", "hermes-data"), ("hindsight", "hindsight-db-19-pvc"))


def backup_line(snapshots, now, policy="hermes-data"):
    """A line when `policy` has no Succeeded kopiur Snapshot newer than BACKUP_MAX_AGE_H, else None."""
    good = [ts(s["metadata"]["creationTimestamp"]) for s in snapshots
            if (s.get("spec", {}).get("policyRef") or {}).get("name") == policy
            and (s.get("status") or {}).get("phase") == "Succeeded"]
    if not good:
        return f"- Backup: {policy} has no good backup."
    hours = (now - max(good)).total_seconds() / 3600
    if hours > BACKUP_MAX_AGE_H:
        return f"- Backup: the last good {policy} backup is {hours:.0f} hours old."
    return None


def backup(now, out):
    for ns, policy in BACKUP_POLICIES:
        items = json.loads(kc("-n", ns, "get", "snapshots.kopiur.home-operations.com", "-o", "json"))["items"]
        line = backup_line(items, now, policy=policy)
        if line:
            out.append(line)


def write_pages(pages, week):
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"pages-{week}.md"
    parts = []
    for page in pages:
        body = api(f"/mental-models/{page['id']}").get("content") or ""
        parts.append(f"# {page['name']} (last refreshed {str(page.get('last_refreshed_at'))[:10]})\n\n{body}\n")
    path.write_text("\n".join(parts))
    for old in sorted(OUT.glob("pages-*.md"))[:-KEEP_PAGE_COPIES]:
        old.unlink()
    return path


def create_card(title, body, key):
    r = subprocess.run(
        [H, "kanban", "--board", BOARD, "create", title, "--body-file", "-", "--idempotency-key", key,
         "--created-by", "memory-audit", "--assignee", ASSIGNEE, "--max-runtime", "60m", "--max-retries", "1", "--json"],
        input=body, capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).strip()[-300:])
    try:  # the CLI may print helper lines before the JSON
        res = json.loads(r.stdout[r.stdout.index("{"):])
        return res.get("id") or res.get("task_id") or "?"
    except ValueError:
        return "?"


def main(dry=False, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    week = now.strftime("%G-W%V")
    out, pages = [], []
    for name, check in (("Hindsight", lambda: pages.extend(hindsight(now, dry, out))),
                        ("Longhorn", lambda: trim(dry, out)),
                        ("Backup", lambda: backup(now, out))):
        try:
            check()
        except Exception as e:  # one broken check must not hide the others
            out.append(f"- {name}: the check failed: {str(e)[:200]}")
    findings = "\n".join(out) or "- Nothing to repair."
    title = f"weekly memory audit {week}"
    if dry:
        print(f"[dry-run] would create card {title!r}\n" + CARD.format(findings=findings, pages=OUT / f"pages-{week}.md"))
        return
    try:
        path = write_pages(pages, week)
        cid = create_card(title, CARD.format(findings=findings, pages=path), f"memory-audit:{week}")
        print(f"memory-audit {week}: card {cid}\n{findings}")
    except Exception as e:
        print(f"memory-audit {week}: no card: {str(e)[:300]}\n{findings}")


if __name__ == "__main__":
    main(dry="--dry-run" in sys.argv)
