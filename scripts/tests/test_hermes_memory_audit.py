"""Guard the weekly memory audit: which pages refresh, which volumes count as bloated, when a backup is late."""
import datetime as dt
import importlib.util
import io
import json
from pathlib import Path

CRON = Path(__file__).resolve().parents[2] / 'my-apps/ai/hermes/cron'
spec = importlib.util.spec_from_file_location('memory_audit', CRON / 'memory-audit.py')
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)

NOW = dt.datetime(2026, 12, 7, 4, 30, tzinfo=dt.timezone.utc)
GI = audit.GI


def volume(ns, pvc, actual_gib, setting='ignored'):
    return {'metadata': {'name': f'pvc-{pvc}'}, 'spec': {'unmapMarkSnapChainRemoved': setting},
            'status': {'actualSize': str(int(actual_gib * GI)), 'kubernetesStatus': {'namespace': ns, 'pvcName': pvc}}}


def snapshot(created, phase, policy='hermes-data'):
    return {'metadata': {'creationTimestamp': created}, 'spec': {'policyRef': {'name': policy}}, 'status': {'phase': phase}}


def test_fresh_page_is_left_alone():
    page = {'last_refreshed_at': '2026-12-06T21:05:39+00:00', 'last_full_refreshed_at': '2026-12-06T21:05:39+00:00', 'is_stale': False}
    assert audit.refresh_reason(page, NOW) is None


def test_page_refreshes_after_a_failed_refresh():
    page = {'last_refreshed_at': '2026-12-03T18:58:59+00:00', 'last_refresh_failed_at': '2026-12-03T19:28:02+00:00'}
    assert audit.refresh_reason(page, NOW) == ('the last refresh failed', None)


def test_failure_older_than_the_last_refresh_does_not_count():
    page = {'last_refreshed_at': '2026-12-06T21:05:39+00:00', 'last_refresh_failed_at': '2026-12-06T19:50:00+00:00'}
    assert audit.refresh_reason(page, NOW) is None


def test_stale_page_gets_a_normal_refresh():
    assert audit.refresh_reason({'last_refreshed_at': '2026-12-06T21:05:39+00:00', 'is_stale': True}, NOW) == ('stale', None)


def test_page_is_rebuilt_when_the_last_full_rebuild_is_old():
    page = {'last_refreshed_at': '2026-12-06T21:05:39+00:00', 'last_full_refreshed_at': '2026-11-26T17:20:18+00:00'}
    assert audit.refresh_reason(page, NOW) is None  # 10 days, under PAGE_MAX_AGE_DAYS
    page['last_full_refreshed_at'] = '2026-11-15T23:25:05+00:00'
    assert audit.refresh_reason(page, NOW) == ('last rebuilt 21 days ago', 'full')


def test_page_never_rebuilt_is_not_rebuilt():
    assert audit.refresh_reason({'last_refreshed_at': '2026-12-06T21:36:41+00:00', 'last_full_refreshed_at': None}, NOW) is None


def test_paused_page_is_never_refreshed_or_rebuilt():
    paused = {'refresh_after_consolidation': False}
    assert audit.refresh_reason({'trigger': paused, 'is_stale': True,
                                 'last_refreshed_at': '2026-12-03T18:58:59+00:00',
                                 'last_refresh_failed_at': '2026-12-03T19:28:02+00:00',
                                 'last_full_refreshed_at': '2026-11-15T23:25:05+00:00'}, NOW) is None


def test_scheduled_page_still_refreshes_when_due():
    scheduled = {'refresh_cron': '20 * * * *', 'refresh_after_consolidation': False}
    assert audit.refresh_reason({'trigger': scheduled, 'is_stale': True,
                                 'last_refreshed_at': '2026-12-06T21:05:39+00:00'}, NOW) == ('stale', None)
    full_only = {'full_refresh_cron': '0 4 * * 0', 'refresh_after_consolidation': False}
    assert audit.refresh_reason({'trigger': full_only, 'is_stale': True,
                                 'last_refreshed_at': '2026-12-06T21:05:39+00:00'}, NOW) == ('stale', None)


def test_hindsight_requests_content_detail_and_skips_paused_pages(monkeypatch):
    seen = []

    def fake_api(path, method='GET', body=None):
        seen.append((method, path))
        if path == '/stats':
            return {'failed_consolidation': 0}
        if path.startswith('/operations?status=failed'):
            return {'operations': []}
        if path == '/mental-models?detail=content':
            return {'items': [
                {'id': 'mm-paused', 'name': 'Paused', 'is_page': True, 'is_stale': True,
                 'trigger': {'refresh_after_consolidation': False}},
                {'id': 'mm-active', 'name': 'Active', 'is_page': True, 'is_stale': True,
                 'trigger': {'refresh_cron': '20 * * * *', 'refresh_after_consolidation': False}},
            ]}
        return {}

    monkeypatch.setattr(audit, 'api', fake_api)
    out = []
    audit.hindsight(NOW, dry=False, out=out)
    assert ('GET', '/mental-models?detail=content') in seen
    assert ('POST', '/mental-models/mm-paused/refresh') not in seen
    assert ('POST', '/mental-models/mm-active/refresh') in seen


def test_bloated_needs_both_a_large_gap_and_a_large_ratio():
    volumes = [volume('hermes', 'hermes-data', 200), volume('geocoder', 'pg', 38), volume('big', 'media', 300),
               volume('detached', 'x', 90)]
    used = {('hermes', 'hermes-data'): 49 * GI, ('geocoder', 'pg'): 35.7 * GI, ('big', 'media'): 270 * GI}
    rows = audit.bloated(volumes, used)
    assert len(rows) == 1 and 'hermes/hermes-data holds 200 GiB for 49 GiB' in rows[0]


def test_backup_line_only_when_the_last_good_backup_is_late():
    failed_today = [snapshot('2026-12-06T18:28:00Z', 'Failed'), snapshot('2026-12-06T12:28:00Z', 'Failed')]
    assert audit.backup_line(failed_today + [snapshot('2026-12-07T00:28:00Z', 'Succeeded')], NOW) is None
    assert '28 hours old' in audit.backup_line(failed_today + [snapshot('2026-12-06T00:28:00Z', 'Succeeded')], NOW)
    assert 'no good backup' in audit.backup_line(failed_today + [snapshot('2026-12-07T00:28:00Z', 'Succeeded', 'other')], NOW)
    assert audit.backup_line([snapshot('2026-12-07T00:28:00Z', 'Succeeded', 'hindsight-db-19-pvc')], NOW, policy='hindsight-db-19-pvc') is None
    assert 'hindsight-db-19-pvc has no good backup' in audit.backup_line([], NOW, policy='hindsight-db-19-pvc')


def test_backup_checks_both_hermes_and_hindsight(monkeypatch):
    seen = []

    def kc(*args):
        seen.append(args)
        ns = args[1]
        if ns == 'hermes':
            return json.dumps({'items': [snapshot('2026-12-07T00:28:00Z', 'Succeeded', 'hermes-data')]})
        return json.dumps({'items': [snapshot('2026-12-05T00:28:00Z', 'Succeeded', 'hindsight-db-19-pvc')]})

    monkeypatch.setattr(audit, 'kc', kc)
    out = []
    audit.backup(NOW, out)
    assert [c[1] for c in seen] == ['hermes', 'hindsight']
    assert len(out) == 1 and 'hindsight-db-19-pvc' in out[0]


def test_trim_sets_the_field_again_only_on_hermes_data(monkeypatch):
    volumes = [volume('hermes', 'hermes-data', 50), volume('radar-ng', 'openmeteo-data', 48)]
    calls = []

    def kc(*args):
        calls.append(args)
        return json.dumps({'items': volumes}) if 'get' in args else ''

    monkeypatch.setattr(audit, 'kc', kc)
    monkeypatch.setattr(audit.urllib.request, 'urlopen', lambda *a, **k: io.BytesIO(b'{"data":{"result":[]}}'))
    for dry, patched in ((True, 0), (False, 1)):
        calls.clear()
        out = []
        audit.trim(dry=dry, out=out)
        patches = [c for c in calls if 'patch' in c]
        assert len(patches) == patched and len(out) == 1 and 'hermes-data again' in out[0]
    assert 'pvc-hermes-data' in patches[0] and audit.TRIM_PATCH in patches[0]


def test_trim_leaves_a_volume_that_has_the_field(monkeypatch):
    volumes = [volume('hermes', 'hermes-data', 50, setting='enabled')]
    calls = []
    monkeypatch.setattr(audit, 'kc', lambda *a: (calls.append(a), json.dumps({'items': volumes}))[1])
    monkeypatch.setattr(audit.urllib.request, 'urlopen', lambda *a, **k: io.BytesIO(b'{"data":{"result":[]}}'))
    out = []
    audit.trim(dry=False, out=out)
    assert out == [] and not [c for c in calls if 'patch' in c]
