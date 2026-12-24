#!/usr/bin/env python3
"""Show where Hermes model spend actually goes. Usage: python3 usage_split.py [days]

Prints (1) state.db usage by source/task/model with est. cost, (2) session counts by model
for subagent and kanban runs, (3) coding hand-off counts: claude -p sessions (with model
message counts) vs codex exec sessions. Read-only.
"""
import sqlite3, sys, time, glob, os, re, collections

HOME = os.environ.get("HERMES_HOME", "/opt/data")
days = float(sys.argv[1]) if len(sys.argv) > 1 else 7
since = time.time() - days * 86400
c = sqlite3.connect(os.path.join(HOME, "state.db"))

print(f"== usage by source/task/model, last {days:g}d ==")
print("source | task | model | provider | calls | in_Mtok | out_Mtok | $est")
q = """select s.source, case when u.task='' then 'main' else u.task end, u.model, u.billing_provider,
 sum(u.api_call_count), round(sum(u.input_tokens+u.cache_read_tokens+u.cache_write_tokens)/1e6,2),
 round(sum(u.output_tokens)/1e6,2), round(sum(coalesce(u.estimated_cost_usd,0)),2)
 from session_model_usage u join sessions s on s.id=u.session_id
 where u.last_seen>? group by 1,2,3,4 order by 8 desc, 6 desc"""
for r in c.execute(q, (since,)):
    print(*r, sep=" | ")

for src in ("subagent", "kanban"):
    print(f"\n== {src} sessions by model ==")
    for r in c.execute("select model,count(*) from sessions where source=? and started_at>? group by 1 order by 2 desc", (src, since)):
        print(*r, sep=" | ")

cut = since
cl = [f for f in glob.glob(os.path.join(HOME, ".claude/projects/**/*.jsonl"), recursive=True) if os.path.getmtime(f) > cut]
cx = [f for f in glob.glob(os.path.join(HOME, ".codex/sessions/**/*.jsonl"), recursive=True) if os.path.getmtime(f) > cut]
models = collections.Counter()
for f in cl:
    try:
        models.update(re.findall(r'"model":"([^"]+)"', open(f, errors="ignore").read()))
    except OSError:
        pass
print(f"\n== coding hand-offs ==\nclaude -p sessions: {len(cl)}  (message counts by model: {dict(models.most_common(5))})")
print(f"codex exec sessions: {len(cx)}")
