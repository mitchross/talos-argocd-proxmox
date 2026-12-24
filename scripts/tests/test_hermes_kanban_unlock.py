"""Guard the Kanban unlock job: it moves a card on only when its PRs merged after the block and are live."""
import importlib.util
import json
import sqlite3
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[2] / 'my-apps/ai/hermes'
spec = importlib.util.spec_from_file_location('kanban_unlock', APP / 'cron/radar-kanban-unlock.py')
unlock = importlib.util.module_from_spec(spec)
spec.loader.exec_module(unlock)

TALOS = unlock.TALOS
BLOCKED_AT = unlock.epoch('2026-12-18T22:00:00Z')
NOW = unlock.epoch('2026-12-18T23:00:00Z')
SHA, HEAD = 'a' * 40, 'b' * 40


def pr(state='MERGED', merged='2026-12-18T22:30:00Z', draft=False, path='my-apps/temporal/values.yaml'):
    return {'state': state, 'isDraft': draft, 'mergedAt': merged if state == 'MERGED' else None,
            'mergeCommit': {'oid': SHA}, 'files': [{'path': path, 'additions': 1}]}


def app(sync='Synced', health='Healthy', path='my-apps/temporal'):
    return {'metadata': {'name': 'temporal'}, 'spec': {'source': {'path': path}},
            'status': {'sync': {'status': sync, 'revision': HEAD}, 'health': {'status': health}}}


def card(*prs):
    return ('t_1', 'a card', BLOCKED_AT, set(prs))


@pytest.fixture
def pulls(monkeypatch):
    table = {}
    monkeypatch.setattr(unlock, 'pull', lambda repo, n: table.get((repo, n)))
    monkeypatch.setattr(unlock, 'contains', lambda revision, commit: revision == HEAD)
    return table


@pytest.mark.parametrize('reason,context,want', [
    ('Merge https://github.com/mitchross/radar-ng/pull/349', '', {('radar-ng', '349')}),
    ('homelab-images#77 and #78, talos#4025 (draft)', 'https://github.com/mitchross/homelab-images/pull/78',
     {('homelab-images', '77'), ('homelab-images', '78'), (TALOS, '4025')}),
    ('fixed in radar-ng PR #450; talos #4161 can go', '', {('radar-ng', '450'), (TALOS, '4161')}),
    ('argo-cd#27875 skips hooks. Fix PR #4482, lessons PR #4483', 'https://github.com/mitchross/talos-argocd-proxmox/pull/4482 '
     'https://github.com/argoproj/argo-cd/pull/31838', {(TALOS, '4482'), (TALOS, '4483')}),
    ('radar-ng#349 and mitchross/pvc-plumber#42', '', {('radar-ng', '349'), ('pvc-plumber', '42')}),
    ('radar-ng#349 and PR#350', '', None),
    ('review PR #12', '', None),
    ('needs a 1Password field', '', set()),
])
def test_refs(reason, context, want):
    assert unlock.refs(reason, context) == want


def test_waits_for_argo_then_goes_back_to_a_worker(pulls):
    pulls[(TALOS, '2')] = pr()
    c = card((TALOS, '2'))
    assert unlock.ready(c, [app(sync='OutOfSync')], NOW) is None
    assert unlock.ready(c, [app(health='Progressing')], NOW) is None
    assert unlock.ready(c, None, NOW) is None
    assert 'live in Argo CD' in unlock.ready(c, [app(), app(path='my-apps/other', sync='OutOfSync')], NOW)


def test_undiscovered_app_holds_the_card(pulls):
    pulls[(TALOS, '2')] = p = pr()
    p['files'] += [{'path': 'my-apps/new/kustomization.yaml', 'additions': 9}, {'path': 'my-apps/common/x/kustomization.yaml', 'additions': 1}]
    assert unlock.ready(card((TALOS, '2')), [app()], NOW) is None
    assert 'shared files' in unlock.ready(card((TALOS, '2')), [app(), app(path='my-apps/new')], NOW)


def test_docs_only_talos_pr_needs_no_rollout(pulls):
    pulls[(TALOS, '2')] = pr(path='docs/index.md')
    assert unlock.ready(card((TALOS, '2')), [app()], NOW)


def test_stuck_rollout_reaches_a_worker_after_the_wait(pulls):
    pulls[(TALOS, '2')] = pr()
    note = unlock.ready(card((TALOS, '2')), [app(health='Degraded')], NOW + unlock.ROLLOUT_WAIT)
    assert 'NOT live after 6 hours: temporal' in note


@pytest.mark.parametrize('other', [pr('OPEN'), None])
def test_open_or_unreadable_pr_keeps_waiting(pulls, other):
    pulls.update({('radar-ng', '1'): pr(), ('radar-ng', '2'): other})
    assert unlock.ready(card(('radar-ng', '1'), ('radar-ng', '2')), [], NOW) is None


def test_draft_and_closed_prs_do_not_hold_the_card(pulls):
    pulls.update({('homelab-images', '78'): pr(), (TALOS, '4025'): pr('OPEN', draft=True), ('home', '3'): pr('CLOSED')})
    note = unlock.ready(card(('homelab-images', '78'), (TALOS, '4025'), ('home', '3')), [], NOW)
    assert note == 'Merged by Mitch: homelab-images#78. home#3 was closed without merging.'


def test_pr_merged_before_the_block_is_only_context(pulls):
    pulls[(TALOS, '3')] = pr(merged='2026-12-18T20:00:00Z')
    assert unlock.ready(card((TALOS, '3')), [app()], NOW) is None


def test_waiting_skips_parked_cards():
    conn = sqlite3.connect(':memory:')
    conn.executescript('create table tasks(id, title, status); create table task_comments(task_id, body);'
                       'create table task_events(id integer primary key, task_id, kind, payload, created_at);')
    for cid, status, reason in [('parked', 'blocked', 'initial_status'), ('worker', 'blocked', 'merge radar-ng#1'),
                                ('done', 'done', 'merge radar-ng#1')]:
        conn.execute('insert into tasks values (?, ?, ?)', (cid, cid, status))
        conn.execute("insert into task_events(task_id, kind, payload, created_at) values (?, 'blocked', ?, 5)",
                     (cid, json.dumps({'reason': reason})))
    conn.execute("insert into task_comments values ('parked', 'https://github.com/mitchross/radar-ng/pull/1')")
    assert unlock.waiting(conn) == [('worker', 'worker', 5, {('radar-ng', '1')})]


def test_dry_run_never_writes(monkeypatch, capsys):
    monkeypatch.setattr(unlock.sqlite3, 'connect', lambda *a, **k: type('C', (), {'close': lambda self: None})())
    monkeypatch.setattr(unlock, 'waiting', lambda conn: [card(('radar-ng', '1'))])
    monkeypatch.setattr(unlock, 'ready', lambda *a: 'note')
    monkeypatch.setattr(unlock, 'run', lambda *a: pytest.fail(f'ran {a}'))
    unlock.main(dry=True)
    assert 't_1 a card: back to a worker (dry-run) note' in capsys.readouterr().out
