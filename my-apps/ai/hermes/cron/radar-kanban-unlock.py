#!/usr/bin/env python3
"""Move Kanban cards on once the GitHub PRs they wait for are merged, for every repo.

A card counts as waiting when a worker blocked it and its block reason names mitchross PRs. When none of
them is still open for review and at least one merged after the block, a talos change must also be live
(Argo CD Synced and Healthy at a revision with the merge). Then the card goes back to a worker, which does
what is left and completes it or blocks it again. Cards created blocked are parked: left alone.
The job name keeps "radar-ng" because the seed creates cron jobs by name. --dry-run changes nothing.
"""
import datetime as dt
import json, os, re, sqlite3, subprocess, sys, time
from pathlib import Path

H = "/opt/hermes/bin/hermes"
DB = Path(os.environ.get("HERMES_HOME", "/opt/data")) / "kanban.db"
OWNER, TALOS = "mitchross", "talos-argocd-proxmox"
ALIAS = {"talos": TALOS}
REPOS = {TALOS, "home", "homelab-images", "radar-ng", "deal-scout", "dotfiles", "umami", "worldmonitor"}
ROLLOUT_WAIT = 6 * 3600  # after this a worker gets the card even though Argo CD never settled
NEW_APP = re.compile(r"(my-apps|infrastructure|monitoring)/(?!common/)(?!.*_archive/).*kustomization\.yaml")
URL = re.compile(r"github\.com/([\w.-]+)/([\w.-]+)/pull/(\d+)")
SHORT = re.compile(r"([\w./-]*)#(\d+)\b")


def run(*a):
    return subprocess.run(a, capture_output=True, text=True, timeout=120)


def refs(reason, context):
    """{(repo, number)} the reason names, or None when a bare #N can't be tied to one repo."""
    urls = {(r, n) for o, r, n in URL.findall(f"{reason} {context}") if o == OWNER}
    found = {(r, n) for o, r, n in URL.findall(reason) if o == OWNER}
    text = URL.sub(" ", reason)
    for m in SHORT.finditer(text):
        prefix, n = m.groups()
        prefix = "" if prefix.lower() in ("pr", "prs") else prefix
        if not prefix:  # "radar-ng PR #450", "talos #4161"
            word = re.search(r"([\w.-]+)(?: PR)? $", text[:m.start()])
            prefix = word.group(1) if word and ALIAS.get(word.group(1), word.group(1)) in REPOS else ""
        if prefix:
            repo = ALIAS.get(prefix, prefix.removeprefix(OWNER + "/"))
            if repo in REPOS or prefix.startswith(OWNER + "/"):
                found.add((repo, n))
            continue  # another project's issue, such as argo-cd#27875
        same = {r for r, num in urls if num == n} or {r for r, _ in urls}
        if len(same) != 1:
            return None
        found.add((same.pop(), n))
    return found


def waiting(conn):
    """[(id, title, blocked_at, refs)] for worker-blocked cards that name a PR."""
    q = ("select t.id, t.title, e.payload, e.created_at from tasks t join task_events e on e.id = (select max(id) from"
         " task_events where task_id = t.id and kind = 'blocked') where t.status = 'blocked'")
    out = []
    for cid, title, payload, at in conn.execute(q).fetchall():
        reason = json.loads(payload or "{}").get("reason") or ""
        if reason == "initial_status":
            continue
        context = " ".join(b or "" for b, in conn.execute("select body from task_comments where task_id = ?", (cid,)))
        prs = refs(reason, context)
        if prs:
            out.append((cid, title, at, prs))
    return out


def pull(repo, number):
    r = run("gh", "pr", "view", number, "-R", f"{OWNER}/{repo}", "--json", "state,isDraft,mergedAt,mergeCommit,files")
    return json.loads(r.stdout) if r.returncode == 0 else None


def epoch(iso):
    return dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def argo_apps():
    r = run("kubectl", "-n", "argocd", "get", "applications.argoproj.io", "-o", "json")
    return json.loads(r.stdout)["items"] if r.returncode == 0 else None


def contains(revision, commit):
    r = run("gh", "api", f"repos/{OWNER}/{TALOS}/compare/{commit}...{revision}", "--jq", ".status")
    return r.stdout.strip() in ("ahead", "identical")


def not_live(apps, pr):
    """Names of the Argo CD apps this talos PR changed that do not run it yet."""
    files = [f["path"] for f in pr["files"]]
    late, covered = [], set()
    for app in apps:
        sources = app["spec"].get("sources") or [app["spec"].get("source") or {}]
        paths = [s["path"].rstrip("/") + "/" for s in sources if s.get("path")]
        mine = {f for f in files if f.startswith(tuple(paths))}
        if not mine:
            continue
        covered |= mine
        sync = app.get("status", {}).get("sync", {})
        healthy = app.get("status", {}).get("health", {}).get("status") == "Healthy"
        revisions = [r for r in (sync.get("revisions") or [sync.get("revision")]) if re.fullmatch(r"[0-9a-f]{40}", r or "")]
        if not (healthy and sync.get("status") == "Synced" and any(contains(r, pr["mergeCommit"]["oid"]) for r in revisions)):
            late.append(app["metadata"]["name"])
    added = {f["path"] for f in pr["files"] if f["additions"] and NEW_APP.fullmatch(f["path"])}
    return late + [f"no Application for {f} yet" for f in sorted(added - covered)]


def ready(card, apps, now):
    """The note for the next worker, or None while the card must keep waiting."""
    _, _, blocked_at, prs = card
    pulls = [(repo, number, pull(repo, number)) for repo, number in sorted(prs)]
    if any(p is None or (p["state"] == "OPEN" and not p["isDraft"]) for _, _, p in pulls):
        return None
    new = [x for x in pulls if x[2]["state"] == "MERGED" and epoch(x[2]["mergedAt"]) > blocked_at]
    if not new:
        return None
    note = "Merged by Mitch: " + ", ".join(f"{repo}#{number}" for repo, number, _ in new) + "."
    note += "".join(f" {repo}#{number} was closed without merging." for repo, number, p in pulls if p["state"] == "CLOSED")
    for repo, number, p in new:
        if repo != TALOS:
            continue
        late = ["the Application list could not be read"] if apps is None else not_live(apps, p)
        if late and now - epoch(p["mergedAt"]) < ROLLOUT_WAIT:
            return None
        note += f" talos#{number} is " + (f"NOT live after 6 hours: {', '.join(late)}." if late else "live in Argo CD.")
        if any("/common/" in f["path"] for f in p["files"]):
            note += " It changed shared files: check the apps that use them."
    return note


def reclaim_dead(out):
    for c in json.loads(run(H, "kanban", "list", "--status", "running", "--json").stdout or "[]"):
        if not c["title"].startswith("radar-ng"):
            continue
        d = json.loads(run(H, "kanban", "show", c["id"], "--json").stdout)
        last = next((e for e in reversed(d["events"]) if e.get("kind") != "commented"), {})
        idle = time.time() - (last.get("created_at") or time.time())
        if not (d["runs"] and d["runs"][-1].get("pid")) and (last.get("kind") == "worker_result" or idle > 1800):
            run(H, "kanban", "reclaim", c["id"], "--reason", "worker exited but card stayed running (pod restart)")
            out.append(f"{c['id']} {c['title']}: dead worker reclaimed")


def main(dry=False):
    out = []
    if not dry:
        reclaim_dead(out)
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=5)
    cards = waiting(conn)
    conn.close()
    apps = argo_apps() if any(r == TALOS for c in cards for r, _ in c[3]) else []
    for card in cards:
        cid, title = card[0], card[1]
        try:
            note = ready(card, apps, time.time())
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as e:
            out.append(f"{cid} {title}: skipped, {type(e).__name__}: {e}")
            continue
        if not note:
            continue
        code = "dry-run"
        if not dry:
            code = run(H, "kanban", "unblock", cid, "--reason", f"{note} Do the read-only steps your block reason lists, then"
                       " complete this card. If a step changes the cluster or needs Mitch, block again with the exact command.").returncode
        out.append(f"{cid} {title}: back to a worker ({code}) {note}")
    if out and not dry:
        d = run(H, "kanban", "dispatch", "--max", "3")
        out.append("dispatch: " + " ".join(l.strip() for l in d.stdout.splitlines() if "->" in l or "Spawned" in l))
    if out:
        print("\n".join(out))


if __name__ == "__main__":
    main(dry="--dry-run" in sys.argv)
