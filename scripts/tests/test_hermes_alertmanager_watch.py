"""Guard the Alertmanager watch and the restore-canary --check path with fake Alertmanager, Kanban and kubectl."""
import datetime as dt
import fcntl
import importlib.util
import os
import sys
import json
import sqlite3
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

CRON = Path(__file__).resolve().parents[2] / 'my-apps/ai/hermes/cron'


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, CRON / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


watch = load('alertmanager_watch', 'alertmanager-watch.py')
drill = load('restore_canary_drill', 'restore-canary-drill.py')

SHED = 'talos-prod-cluster-v2-hp-micro-workers-pstbbd'
NOON = dt.datetime(2026, 11, 29, 17, 0, tzinfo=dt.timezone.utc)
SHED_WINDOW = dt.datetime(2026, 11, 29, 7, 50, tzinfo=dt.timezone.utc)  # 02:50 EST


def alert(fp, name='KubeNodeNotReady', severity='warning', **labels):
    return {'fingerprint': fp, 'startsAt': '2026-11-29T07:45:00Z', 'annotations': {'summary': f'{name} fired'},
            'labels': {'alertname': name, 'severity': severity, **labels}}


@pytest.fixture
def env(monkeypatch, tmp_path):
    """Fake Alertmanager response, card sink and a passing drill check; returns a mutable harness."""
    h = SimpleNamespace(alerts=[], blocked=[], cards=[], assigned=[], active=0, drill_rc=0, drill_out='', now=NOON)
    monkeypatch.setattr(watch, 'STATE', tmp_path / 'state' / 'alertmanager-watch.json')

    def fetch(*a, **k):
        if isinstance(h.alerts, Exception):
            raise h.alerts
        return h.alerts
    monkeypatch.setattr(watch, 'fetch_alerts', fetch)

    def create(title, body, key, assign=True):
        h.cards.append((title, body, key))
        h.assigned.append(assign)
        return f't_{len(h.cards)}'
    monkeypatch.setattr(watch, 'create_card', create)
    monkeypatch.setattr(watch, 'drain_queue', lambda: h.active)
    monkeypatch.setattr(watch, 'blocked_alert_cards', lambda: h.blocked)
    monkeypatch.setattr(watch.subprocess, 'run',
                        lambda *a, **k: subprocess.CompletedProcess(a, h.drill_rc, h.drill_out, ''))
    h.run = lambda dry=False: watch.main(dry=dry, now=h.now)
    return h


def test_filters_drop_noise():
    assert not watch.actionable(alert('a', 'Watchdog', 'none'), NOON)
    assert not watch.actionable(alert('a', 'InfoInhibitor', 'none'), NOON)
    assert not watch.actionable(alert('a', severity='info'), NOON)
    assert not watch.actionable(alert('a', severity='none'), NOON)
    assert watch.actionable(alert('a', severity='critical'), NOON)


def test_shed_node_muted_only_in_router_window():
    assert not watch.actionable(alert('a', node=SHED), SHED_WINDOW)
    assert watch.actionable(alert('a', node=SHED), NOON)
    assert watch.actionable(alert('a', node='talos-prod-cluster-v2-gpu-workers-jxfkdr'), SHED_WINDOW)
    assert watch.actionable(alert('a', node=SHED), dt.datetime(2026, 11, 29, 8, 15, tzinfo=dt.timezone.utc))


def test_shed_outage_gets_one_card(env):
    env.alerts = []
    env.run()
    env.alerts = [alert('k', 'KubeletInstanceUnreachable', node=SHED), alert('v', 'LonghornVolumeFaulted', 'critical', node=SHED),
                  alert('g', node='talos-prod-cluster-v2-gpu-workers-jxfkdr')]
    env.run()
    assert sorted(c[0].split()[2] for c in env.cards) == ['KubeNodeNotReady', 'LonghornVolumeFaulted', 'ShedNodeOffline']
    body = next(c[1] for c in env.cards if 'ShedNodeOffline' in c[0])
    assert 'filter=node=~"talos-prod-cluster-v2-hp-micro-workers-.*"' in body and 'filter=alertname=~"KubeNodeNotReady|' in body
    assert 'Wi-Fi bridge' in body and 'fingerprint k' in body

    env.alerts = [alert('n', node=SHED), alert('u', 'KubeNodeUnreachable', node=SHED)]
    env.run()
    env.alerts = []
    env.now += watch.SHED_QUIET - dt.timedelta(minutes=15)
    env.run()
    env.alerts = [alert('f', 'KubeNodeReadinessFlapping', node=SHED)]  # flapped again: still the same outage
    env.run()
    assert len(env.cards) == 3
    env.alerts = []
    env.run()
    env.now += watch.SHED_QUIET
    env.alerts = [alert('k', 'KubeletInstanceUnreachable', node=SHED)]
    env.run()
    assert len(env.cards) == 4


def test_muted_reboot_extends_an_outage_but_never_starts_one(env):
    env.now = SHED_WINDOW
    env.run()
    env.alerts = [alert('n', node=SHED)]
    env.run()
    assert env.cards == [] and 'shed_offline_seen' not in json.loads(watch.STATE.read_text())
    env.now = SHED_WINDOW - dt.timedelta(hours=5, minutes=50)
    env.run()
    env.now = SHED_WINDOW
    env.run()
    env.now = SHED_WINDOW + dt.timedelta(minutes=30)  # window over, 6h20m after the first alert
    env.run()
    assert len(env.cards) == 1


def test_shed_card_stays_while_any_offline_alert_fires(env, monkeypatch):
    done = []
    monkeypatch.setattr(watch, 'hermes', lambda *a, **k: done.append(a) or '')
    env.blocked = [('t_shed', {'k', watch.SHED_GROUP}, 'link down')]
    env.alerts = [alert('d0', 'Watchdog', 'none'), alert('u', 'KubeNodeUnreachable', node=SHED)]
    for _ in range(8):
        env.run()
        env.now += watch.CHECK_GAP
    assert done == []
    env.alerts = env.alerts[:1]
    for _ in range(7):
        env.run()
        env.now += watch.CHECK_GAP
    assert [a[1] for a in done] == ['t_shed']


def test_blocked_cards_tag_the_shed_card(tmp_path, monkeypatch):
    conn = sqlite3.connect(tmp_path / 'kanban.db')
    conn.executescript("create table tasks(id, title, body, status, created_by, created_at);"
                       "create table task_events(id integer primary key, task_id, kind, payload);"
                       "insert into tasks values ('t_1', 'homelab alert: ShedNodeOffline x', '(fingerprint ab)', 'blocked', 'alertmanager-watch', 1),"
                       "('t_2', 'homelab alert: TargetDown x', '(fingerprint cd)', 'blocked', 'alertmanager-watch', 2);"
                       """insert into task_events values (1, 't_1', 'blocked', '{"reason": "link"}');""")
    conn.close()
    monkeypatch.setattr(watch, 'HOME', tmp_path)
    assert watch.blocked_alert_cards() == [('t_1', {'ab', 'ShedNodeOffline'}, 'link'), ('t_2', {'cd'}, '')]


def test_failed_shed_card_is_retried(env, monkeypatch):
    env.alerts = []
    env.run()
    env.alerts = [alert('k', 'KubeletInstanceUnreachable', node=SHED)]
    create = watch.create_card
    monkeypatch.setattr(watch, 'create_card', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('db locked')))
    env.run()
    monkeypatch.setattr(watch, 'create_card', create)
    env.run()
    assert len(env.cards) == 1


def test_card_groups_by_alertname():
    groups = watch.group_new([alert('f2', 'KopiurBackupStale', namespace='b'), alert('f1', 'KopiurBackupStale', namespace='a'),
                              alert('f3', 'TargetDown', namespace='x', node='n1')], {}, NOON)
    assert sorted(groups) == ['KopiurBackupStale', 'TargetDown']
    title, body, key = watch.card('KopiurBackupStale', groups['KopiurBackupStale'])
    assert title == 'homelab alert: KopiurBackupStale a, b'
    assert key.startswith('alertmanager-watch:') and key != 'alertmanager-watch:f1'
    assert 'read-only triage' in body and 'PR-only fixes' in body and 'never merge' in body
    assert 'kanban_block with the exact command' in body and 'filter=alertname="KopiurBackupStale"' in body
    assert 'fingerprint f1' in body and 'startsAt: 2026-11-29T07:45:00Z' in body and 'summary: KopiurBackupStale fired' in body
    title, _, key = watch.card('TargetDown', groups['TargetDown'])
    assert title == 'homelab alert: TargetDown x/n1' and key == 'alertmanager-watch:f3@2026-11-29T07:45:00Z'


def test_create_card_passes_key_and_parses_id(monkeypatch):
    seen = {}

    def run(args, **kw):
        seen['args'], seen['input'] = args, kw.get('input')
        return subprocess.CompletedProcess(args, 0, '  Command helper: applied 8 secrets\n{"id": "t_feb68248", "status": "ready", "assignee": "default"}\n', '')
    monkeypatch.setattr(watch.subprocess, 'run', run)
    assert watch.create_card('homelab alert: X ns', 'body', 'alertmanager-watch:fp') == 't_feb68248'
    args = seen['args']
    assert args[1:6] == ['kanban', '--board', 'default', 'create', 'homelab alert: X ns']
    assert args[args.index('--idempotency-key') + 1] == 'alertmanager-watch:fp'
    assert seen['input'] == 'body'
    # Local-only worker, bounded runtime, picked up by the dispatcher.
    assert args[args.index('--provider') + 1] == 'homelab-vllm' and args[args.index('--model') + 1] == 'muse-glimmer-1.5-30b-uncensored'
    assert args[args.index('--max-runtime') + 1] == '20m' and args[args.index('--assignee') + 1] == 'default'
    watch.create_card('t', 'b', 'k', assign=False)
    assert '--assignee' not in seen['args'] and '--model' in seen['args']


def test_create_card_assigns_an_existing_unassigned_card(monkeypatch):
    calls = []
    out = {'create': '{"id": "t_old", "assignee": null}', 'assign': ''}
    monkeypatch.setattr(watch, 'hermes', lambda *a, **k: calls.append(a) or out[a[0]])
    assert watch.create_card('t', 'b', 'k') == 't_old'
    assert calls[-1] == ('assign', 't_old', 'default')


def card_row(cid, status='ready', assignee=None, model='muse-glimmer-1.5-30b-uncensored', by='alertmanager-watch', at=0):
    return {'id': cid, 'status': status, 'assignee': assignee, 'model_override': model, 'created_by': by, 'created_at': at}


def test_board_cards_ignores_backlog_and_other_cards(monkeypatch):
    rows = [card_row('run', 'running', 'default'), card_row('rdy', 'ready', 'default'), card_row('done', 'done', 'default'),
            card_row('q2', at=2), card_row('q1', at=1), card_row('backlog', model=None), card_row('other', 'running', 'default', by='user')]
    calls = []
    monkeypatch.setattr(watch, 'hermes', lambda *a, **k: calls.append(a) or 'helper line\n' + json.dumps(rows))
    assert watch.board_cards() == (2, ['q1', 'q2'])
    assert calls == [('list', '--json')]


def test_hermes_pins_the_board(monkeypatch):
    seen = {}
    monkeypatch.setattr(watch.subprocess, 'run', lambda args, **k: seen.setdefault('a', args) and subprocess.CompletedProcess(args, 0, '[]', ''))
    watch.hermes('list', '--json')
    assert seen['a'][1:5] == ['kanban', '--board', 'default', 'list']


def test_drain_assigns_oldest_queued_up_to_cap(monkeypatch):
    calls = []

    def fake(*a, **k):
        calls.append(a)
        return json.dumps([card_row('run', 'running', 'default'), card_row('q2', at=2), card_row('q1', at=1)]) if a[0] == 'list' else ''
    monkeypatch.setattr(watch, 'hermes', fake)
    assert watch.drain_queue() == 2 and calls[1:] == [('assign', 'q1', 'default')]


def test_drain_unreadable_board_counts_as_full(monkeypatch):
    monkeypatch.setattr(watch, 'hermes', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('db locked')))
    assert watch.drain_queue() == watch.MAX_ACTIVE


def test_cap_leaves_extra_cards_unassigned(env, capsys):
    env.alerts = []
    env.run()
    env.alerts = [alert('a', 'A'), alert('b', 'B'), alert('c', 'C')]
    env.active = 1
    env.run()
    assert env.assigned == [True, False, False]
    assert 'card t_2 (queued)' in capsys.readouterr().out
    assert '_active' not in json.loads(watch.STATE.read_text())


def test_baseline_then_new_then_silent_then_refire(env, capsys):
    env.alerts = [alert('old', 'KopiurBackupStale', 'critical', namespace='a')]
    env.run()
    assert env.cards == [] and 'baseline' in capsys.readouterr().out

    env.alerts.append(alert('new', namespace='b'))
    env.run()
    assert [c[2] for c in env.cards] == ['alertmanager-watch:new@2026-11-29T07:45:00Z']
    assert capsys.readouterr().out.strip() == 'new alert KubeNodeNotReady (1x b) -> card t_1'

    env.run()
    assert len(env.cards) == 1 and capsys.readouterr().out == ''

    env.alerts = [a for a in env.alerts if a['fingerprint'] != 'new']
    env.run()
    assert 'new' not in json.loads(watch.STATE.read_text())['seen']
    refire = alert('new', namespace='b')
    refire['startsAt'] = '2026-11-29T18:00:00Z'
    env.alerts.append(refire)
    env.run()
    assert len(env.cards) == 2 and env.cards[1][2] == 'alertmanager-watch:new@2026-11-29T18:00:00Z'


def test_refire_between_polls_is_new(env):
    env.alerts = []
    env.run()
    env.alerts = [alert('x')]
    env.run()
    env.alerts[0]['startsAt'] = '2026-11-29T18:00:00Z'
    env.run()
    assert len(env.cards) == 2
    env.run()
    assert len(env.cards) == 2


def test_check_timeout_keeps_cards_and_state(env, monkeypatch, capsys):
    env.alerts = []
    env.run()
    env.alerts = [alert('x')]
    env.now = NOON + dt.timedelta(days=1)

    def slow(*a, **k):
        raise subprocess.TimeoutExpired(a[0], 120)
    monkeypatch.setattr(watch.subprocess, 'run', slow)
    env.run()
    out = capsys.readouterr().out
    assert 'new alert KubeNodeNotReady' in out and 'restore-canary check error' in out
    assert 'x' in json.loads(watch.STATE.read_text())['seen']


def test_record_failure_leaves_flag_unset(monkeypatch):
    monkeypatch.setattr(drill, 'RECORDED', False)
    monkeypatch.setattr(drill, 'kubectl', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('forbidden')))
    with pytest.raises(RuntimeError):
        drill.record('pass')
    assert drill.RECORDED is False


def test_running_marker_is_not_final(monkeypatch):
    calls = []
    monkeypatch.setattr(drill, 'RECORDED', False)
    monkeypatch.setattr(drill, 'kubectl', lambda *a, **k: calls.append(a) or '')
    drill.record('running', final=False, snapshot='s1')
    assert drill.RECORDED is False and any(f'{ANN}last-drill-result=running' in c for c in calls[0])
    ok, msg = drill.drill_status({ANN + 'last-drill-result': 'running', ANN + 'last-drill-at': '2026-11-30T00:00:00Z'}, NOW, 35)
    assert not ok and 'running' in msg


def test_corrupt_state_stops_without_rebaseline(env, capsys):
    watch.STATE.parent.mkdir(parents=True)
    watch.STATE.write_text('{not json')
    env.alerts = [alert('x')]
    env.run()
    assert 'unreadable state' in capsys.readouterr().out and watch.STATE.read_text() == '{not json'


def test_failed_first_fetch_does_not_skip_baseline(env, capsys):
    env.alerts = OSError('down')
    env.run()
    env.alerts = [alert('old')]
    env.run()
    assert env.cards == [] and 'baseline' in capsys.readouterr().out


def test_unreachable_keeps_state(env, capsys):
    env.alerts = [alert('x')]
    env.run()
    before = json.loads(watch.STATE.read_text())['seen']
    env.alerts = OSError('connection refused')
    env.run()
    out = capsys.readouterr().out.strip().splitlines()
    assert out[-1] == 'alertmanager-watch: Alertmanager unreachable: connection refused'
    assert json.loads(watch.STATE.read_text())['seen'] == before


def test_failed_create_retries_next_run(env, monkeypatch, capsys):
    env.alerts = []
    env.run()
    env.alerts = [alert('x')]
    monkeypatch.setattr(watch, 'create_card', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('db locked')))
    env.run()
    assert 'card create failed' in capsys.readouterr().out
    assert 'x' not in json.loads(watch.STATE.read_text())['seen']


def test_cleared_cards_close_after_the_quiet_period(env, monkeypatch, capsys):
    done = []
    monkeypatch.setattr(watch, 'hermes', lambda *a, **k: done.append(a) or '')
    dog, fire = alert('d0', 'Watchdog', 'none'), alert('aa')
    env.blocked = [('t_gone', {'bb'}, 'node lost power'), ('t_half', {'aa', 'cc'}, ''), ('t_drill', set(), ''),
                   ('t_pr', {'dd'}, 'merge talos#9'), ('t_parked', {'ee'}, 'initial_status')]
    env.alerts = [dog, fire]

    def quiet_for(hours):
        for _ in range(hours):
            env.now += watch.CHECK_GAP
            env.run()

    env.run()
    quiet_for(5)
    env.alerts = [dog, fire, alert('bb')]  # fired again: the quiet time starts over
    quiet_for(1)
    env.alerts = [dog, fire]
    quiet_for(5)
    env.alerts = [fire]  # no Watchdog: Alertmanager may have just restarted
    quiet_for(2)
    env.alerts = [dog, fire]  # the hole was over an hour, so it starts over again
    quiet_for(6)
    assert done == []
    quiet_for(1)
    assert [a[:2] for a in done] == [('complete', 't_gone')]
    assert 'node lost power' in done[0][3]
    assert '- t_gone: node lost power' in capsys.readouterr().out


def test_dry_run_writes_nothing(env, capsys):
    env.alerts = [alert('x')]
    env.run(dry=True)
    assert env.cards == [] and not watch.STATE.exists()
    assert "[dry-run] would create card 'homelab alert: KubeNodeNotReady cluster'" in capsys.readouterr().out


def test_restore_check_one_card_per_month(env, capsys):
    env.alerts = []
    env.drill_rc, env.drill_out = 1, 'restore-canary: last drill fail (hash-mismatch) 3d ago (2026-11-26T00:00:00Z)'
    env.run()
    assert [c[2] for c in env.cards] == ['restore-canary-drill:2026-11']
    assert 'hash-mismatch' in env.cards[0][1]
    env.now = NOON + dt.timedelta(days=1)
    env.run()
    assert len(env.cards) == 1 and capsys.readouterr().out.count('restore-canary drill stale') == 1
    env.now = dt.datetime(2026, 12, 2, 17, 0, tzinfo=dt.timezone.utc)
    env.run()
    assert env.cards[-1][2] == 'restore-canary-drill:2026-12'


def test_restore_check_pass_and_error(env, capsys):
    env.alerts = []
    env.run()
    assert env.cards == []
    env.now = NOON + dt.timedelta(days=1)
    env.drill_rc, env.drill_out = 2, 'restore-canary: check failed: forbidden'
    env.run()
    assert env.cards == [] and 'restore-canary check error' in capsys.readouterr().out
    assert json.loads(watch.STATE.read_text())['restore_check_day'] == '2026-11-29'


ANN = drill.ANN
NOW = dt.datetime(2026, 11, 30, 1, 0, tzinfo=dt.timezone.utc)


@pytest.mark.parametrize('anns,ok,text', [
    ({ANN + 'last-drill-result': 'pass', ANN + 'last-drill-at': '2026-11-30T00:07:04Z'}, True, 'pass 0d ago'),
    ({ANN + 'last-drill-result': 'pass', ANN + 'last-drill-at': '2026-10-20T00:00:00Z'}, False, 'pass 41d ago'),
    ({ANN + 'last-drill-result': 'fail', ANN + 'last-drill-at': '2026-11-29T00:00:00Z',
      ANN + 'last-drill-reason': 'stale-pin'}, False, 'fail (stale-pin) 1d ago'),
    ({}, False, 'no drill recorded'),
    ({ANN + 'last-drill-result': 'pass', ANN + 'last-drill-at': 'yesterday'}, False, 'unreadable'),
])
def test_drill_status(anns, ok, text):
    got_ok, msg = drill.drill_status(anns, NOW, 35)
    assert got_ok is ok and text in msg


def test_check_reads_namespace(monkeypatch, capsys):
    calls = []

    def kubectl(*args, **kw):
        calls.append(args)
        return json.dumps({'metadata': {'annotations': {ANN + 'last-drill-result': 'pass',
                                                        ANN + 'last-drill-at': '2026-09-01T00:00:00Z'}}})
    monkeypatch.setattr(drill, 'kubectl', kubectl)
    assert drill.check(35) == 1
    assert calls == [('get', 'namespace', 'restore-canary', '-o', 'json')]
    assert 'last drill pass' in capsys.readouterr().out


def test_check_kubectl_error_is_2(monkeypatch, capsys):
    monkeypatch.setattr(drill, 'kubectl', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('forbidden')))
    assert drill.check(35) == 2
    assert 'check failed: forbidden' in capsys.readouterr().out


def test_snapshot_id_falls_back_to_log_tail():
    assert drill.snapshot_id({'snapshot': {'kopiaSnapshotID': 'abc'}}) == 'abc'
    assert drill.snapshot_id({'logTail': 'Snapshot created: 81aa7882e45927f3fdc0479b31dcbf2e'}) == '81aa7882e45927f3fdc0479b31dcbf2e'
    assert drill.snapshot_id({}) == ''


def test_drill_refuses_to_overlap(tmp_path):
    (tmp_path / 'state').mkdir()
    with open(tmp_path / 'state' / 'restore-canary-drill.lock', 'w') as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        r = subprocess.run([sys.executable, str(CRON / 'restore-canary-drill.py')], capture_output=True, text=True,
                           timeout=30, env={**os.environ, 'HERMES_HOME': str(tmp_path), 'PATH': ''})
    assert r.returncode == 1 and 'already running' in r.stdout


class FakeKube:
    """Just enough kubectl for drill(): one canary pod, a Snapshot, the PVC and the Restore Argo recreates."""

    def __init__(self, snap_phase='Succeeded', restored_ok=True, new_pv=True):
        self.calls, self.file, self.snap_phase = [], '', snap_phase
        self.restored_ok, self.new_pv, self.deleted = restored_ok, new_pv, False
        self.annotations = {}

    def __call__(self, *args, input_=None, check=True):
        self.calls.append(args)
        verb = args[0]
        if verb == 'exec':
            cmd = args[-1]
            if cmd.startswith('printf'):
                self.file = cmd.split("'")[3] + '\n'
                return ''
            data = self.file if (self.restored_ok or not self.deleted) else 'other\n'
            return drill.hashlib.sha256(data.encode()).hexdigest() + '  /data/drill-sentinel\n'
        if verb == 'delete':
            self.deleted = True
            return ''
        if verb == 'annotate':
            if args[1] == 'namespace':
                self.annotations.update(dict(kv.split('=', 1) for kv in args[4:]))
            return ''
        if verb == 'create':
            return ''
        kind = args[1]
        if kind == 'pods':
            pod = {'metadata': {'name': 'canary-2' if self.deleted else 'canary-1'},
                   'status': {'phase': 'Running', 'containerStatuses': [{'ready': True}]}}
            return json.dumps({'items': [pod]})
        if kind == 'snapshot':
            return json.dumps({'status': {'phase': self.snap_phase, 'snapshot': {'kopiaSnapshotID': 'k1'}}})
        if kind == 'pvc':
            pv = 'pv-new' if (self.deleted and self.new_pv) else 'pv-old'
            return json.dumps({'spec': {'volumeName': pv}, 'status': {'phase': 'Bound'}})
        if kind == 'restore':
            return json.dumps({'metadata': {'creationTimestamp': '2099-01-01T00:00:00Z'},
                               'status': {'resolved': {'pinnedAt': '2099-01-01T00:00:00Z', 'kopiaSnapshotID': 'k1'}}})
        raise AssertionError(f'unexpected kubectl {args}')


@pytest.fixture
def kube(monkeypatch):
    def make(**kw):
        k = FakeKube(**kw)
        monkeypatch.setattr(drill, 'kubectl', k)
        monkeypatch.setattr(drill.time, 'sleep', lambda s: None)
        monkeypatch.setattr(drill, 'RECORDED', False)
        return k
    return make


def test_drill_pass_records_pass(kube):
    k = kube()
    drill.drill()
    assert k.annotations[ANN + 'last-drill-result'] == 'pass' and k.annotations[ANN + 'last-drill-kopia_id'] == 'k1'
    deletes = [c for c in k.calls if c[0] == 'delete']
    assert all('restore-canary' in c for c in deletes) and {c[1] for c in deletes} == {'restore', 'pvc', 'pod'}


def test_failed_snapshot_never_deletes(kube):
    k = kube(snap_phase='Failed')
    with pytest.raises(SystemExit):
        drill.drill()
    assert not any(c[0] == 'delete' for c in k.calls)
    assert k.annotations.get(ANN + 'last-drill-result') != 'pass'


def test_hash_mismatch_records_fail(kube):
    k = kube(restored_ok=False)
    with pytest.raises(SystemExit):
        drill.drill()
    assert k.annotations[ANN + 'last-drill-result'] == 'fail' and k.annotations[ANN + 'last-drill-reason'] == 'hash-mismatch'
