"""Guard the Inkling watch: silent baseline, change-only reports, and a smoke test exercised against a fake vLLM."""
import fcntl
import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml

APP = Path(__file__).resolve().parents[2] / 'my-apps/development/hermes'
spec = importlib.util.spec_from_file_location('inkling_watch', APP / 'cron/inkling-watch.py')
watch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(watch)


class Fake:
    """What the fake server serves; tests flip these."""
    model = 'inkling-2-mini'
    running = 0
    tool_ok = True
    calls = 0


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == '/v1/models':
            self._json({'data': [{'id': Fake.model, 'root': '/models/Inkling-2-Mini-ed40e7da625f', 'max_model_len': 262144}]})
        elif self.path == '/version':
            self._json({'version': '0.35.0'})
        elif self.path == '/metrics':
            body = f'vllm:num_requests_running{{engine="0"}} {Fake.running}.0\nvllm:num_requests_waiting{{engine="0"}} 0.0\n'.encode()
            self.send_response(200)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self._json({}, 404)

    def do_POST(self):
        Fake.calls += 1
        req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        assert req['max_tokens'] == 2048
        prompt = req['messages'][-1]['content']
        if req.get('stream'):
            answer = watch.NEEDLE if watch.NEEDLE in prompt else 'The bicycle began in 1817. ' * 20
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.end_headers()
            events = [{'choices': [{'delta': {'reasoning': 'thinking '}}]}]
            events += [{'choices': [{'delta': {'content': w + ' '}}]} for w in answer.split()]
            events += [{'choices': [{'delta': {}, 'finish_reason': 'stop'}]},
                       {'choices': [], 'usage': {'prompt_tokens': len(prompt) // 4, 'completion_tokens': 60}}]
            for ev in events:
                self.wfile.write(f'data: {json.dumps(ev)}\n\n'.encode())
            self.wfile.write(b'data: [DONE]\n\n')
            return
        if req.get('tools'):
            calls = [{'id': 'c1', 'type': 'function', 'function': {
                'name': 'get_weather', 'arguments': '{"city": "Paris"}' if Fake.tool_ok else 'not json'}}]
            msg = {'role': 'assistant', 'content': None, 'reasoning': 'need the tool', 'tool_calls': calls}
            return self._json({'choices': [{'message': msg, 'finish_reason': 'tool_calls'}]})
        msg = {'role': 'assistant', 'content': '42', 'reasoning': '19 + 23 = 42'}
        self._json({'choices': [{'message': msg, 'finish_reason': 'stop'}]})


@pytest.fixture
def fake(monkeypatch, tmp_path):
    srv = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(watch, 'VLLM', f'http://127.0.0.1:{srv.server_port}')
    monkeypatch.setattr(watch, 'pod_identity', lambda: ('sha256:' + 'a' * 64, '2026-11-29T05:00:19Z'))
    monkeypatch.setattr(watch, 'STATE', str(tmp_path / 'state/inkling-watch.json'))
    monkeypatch.setattr(watch, 'SPEED_DELTA', 1e9)  # local fake timing is noisy; the speed test sets it back
    monkeypatch.setattr(watch, 'RETRY_S', 0)
    Fake.model, Fake.running, Fake.tool_ok, Fake.calls = 'inkling-2-mini', 0, True, 0
    yield srv
    srv.shutdown()


def test_smoke_functions_pass_against_fake_server(fake):
    res = watch.run_smoke({'id': 'inkling-2-mini', 'max_model_len': 262144}, '0.35.0')
    assert {n: r['ok'] for n, r in res.items()} == dict.fromkeys(
        ['identity', 'chat', 'tool call', 'decode speed', 'needle 32K'], True)
    assert res['decode speed']['tps'] > 0
    assert int(res['needle 32K']['detail'].split()[0]) > 15000  # the fake counts 4 chars a token; Inkling's tokenizer gives ~27K


def test_chat_rejects_a_wrong_number(fake, monkeypatch):
    monkeypatch.setattr(watch, 'chat', lambda *a, **k: {'choices': [{'finish_reason': 'stop', 'message': {
        'content': '142', 'reasoning': 'r'}}]})
    assert not watch.t_chat('inkling-2-mini')['ok']


def test_identity_lookup_blip_is_not_a_new_revision(fake, monkeypatch):
    monkeypatch.setattr(watch, 'pod_identity', lambda: ('unknown', None))
    st, lines = watch.live({}, 1000)
    assert lines == [] and Fake.calls == 0 and st['defers'] == 1  # first sight with no image: wait
    monkeypatch.setattr(watch, 'pod_identity', lambda: ('sha256:' + 'a' * 64, '2026-11-29T05:00:19Z'))
    st, lines = watch.live(st, 1000)
    assert lines
    monkeypatch.setattr(watch, 'pod_identity', lambda: ('unknown', None))
    st, lines = watch.live(st, 1000 + watch.RETEST_S)
    assert lines == [] and st['tested_key']['image'] == 'sha256:' + 'a' * 64


def test_changed_version_with_unknown_image_waits_for_one_announcement(fake, monkeypatch):
    st, lines = watch.live({}, 1000)
    st['tested_key']['version'] = '0.34.9'  # pretend the last test ran on an older vLLM
    monkeypatch.setattr(watch, 'pod_identity', lambda: ('unknown', None))
    st, lines = watch.live(st, 2000)
    assert lines == [] and Fake.calls == 4  # no test until the image is known again
    monkeypatch.setattr(watch, 'pod_identity', lambda: ('sha256:' + 'a' * 64, '2026-11-29T05:00:19Z'))
    st, lines = watch.live(st, 3000)
    assert 'new model or revision' in lines[0] and Fake.calls == 8
    st, lines = watch.live(st, 4000)
    assert lines == []


def test_unknown_image_after_all_deferrals_keeps_the_known_identity(fake, monkeypatch):
    st, lines = watch.live({}, 1000)
    monkeypatch.setattr(watch, 'pod_identity', lambda: ('unknown', None))
    for i in range(watch.MAX_DEFER + 1):
        st, lines = watch.live(st, 1000 + watch.RETEST_S + i)
    assert lines == [] and Fake.calls == 8 and st['tested_key']['image'] == 'sha256:' + 'a' * 64


def test_first_sighting_lookup_failure_announces_once(fake, monkeypatch):
    known = ('sha256:' + 'a' * 64, '2026-11-29T05:00:19Z')
    monkeypatch.setattr(watch, 'pod_identity', lambda: ('unknown', None))
    st, posts = {}, []
    for i in range(watch.MAX_DEFER + 1):
        st, lines = watch.live(st, 1000 + i)
        posts += lines[:1]
    assert len(posts) == 1 and 'lookup failed: image' in posts[0] and st['posted_key']['image'] == 'unknown'
    monkeypatch.setattr(watch, 'pod_identity', lambda: known)
    st, lines = watch.live(st, 2000)
    assert lines == [] and st['tested_key']['image'] == st['posted_key']['image'] == known[0]
    st, lines = watch.live(st, 1000 + watch.RETEST_S + 10)
    assert lines == [] and Fake.calls == 8  # daily retest of the same deployment stays quiet
    monkeypatch.setattr(watch, 'pod_identity', lambda: ('sha256:' + 'b' * 64, None))
    st, lines = watch.live(st, 1000 + watch.RETEST_S + 20)
    assert 'new model or revision' in lines[0]


def test_saved_null_version_recovers_without_a_new_announcement(fake):
    st, lines = watch.live({}, 1000)
    for k in ('tested_key', 'posted_key'):
        st[k]['version'] = None  # state written before missing versions became "unknown"
    st, lines = watch.live(st, 2000)
    assert lines == [] and st['posted_key']['version'] == '0.35.0'
    st, lines = watch.live(st, 1000 + watch.RETEST_S)
    assert lines == []
    assert watch.fill({'version': 'unknown'}, {'version': None}) == {'version': 'unknown'}


def test_change_during_lookup_failure_announces_once(fake, monkeypatch):
    st, lines = watch.live({}, 1000)
    st['tested_key']['version'] = st['posted_key']['version'] = '0.34.9'  # pretend the last post was an older vLLM
    monkeypatch.setattr(watch, 'pod_identity', lambda: ('unknown', None))
    for i in range(watch.MAX_DEFER + 1):
        st, lines = watch.live(st, 2000 + i)
    assert 'new model or revision' in lines[0] and 'lookup failed: image' in lines[0]
    assert st['posted_key']['image'] == 'unknown'  # the old image is not borrowed for the new revision
    monkeypatch.setattr(watch, 'pod_identity', lambda: ('sha256:' + 'b' * 64, None))
    st, lines = watch.live(st, 3000)
    assert lines == [] and st['posted_key']['image'] == 'sha256:' + 'b' * 64


def test_tool_call_cut_off_by_max_tokens_fails(fake, monkeypatch):
    call = {'function': {'name': 'get_weather', 'arguments': '{"city": "Paris"}'}}
    monkeypatch.setattr(watch, 'chat', lambda *a, **k: {'choices': [{'finish_reason': 'length', 'message': {
        'tool_calls': [call]}}]})
    assert not watch.t_tool('inkling-2-mini')['ok']


def test_needle_fails_without_the_code(fake, monkeypatch):
    monkeypatch.setattr(watch, 'needle_prompt', lambda: 'no code here')
    assert not watch.t_needle('inkling-2-mini')['ok']


def test_smoke_retries_one_transient_error(fake, monkeypatch):
    seen = []

    def flaky(model):
        seen.append(model)
        if len(seen) == 1:
            raise TimeoutError('read timed out')
        return {'ok': True, 'detail': 'fine'}
    monkeypatch.setattr(watch, 't_chat', flaky)
    assert watch.run_smoke({'id': 'inkling-2-mini', 'max_model_len': 262144}, '0.35.0')['chat']['ok'] and len(seen) == 2


def test_live_posts_on_speed_change_over_15_percent(fake, monkeypatch):
    monkeypatch.setattr(watch, 'SPEED_DELTA', 0.15)
    speed = {'tps': 100.0}
    monkeypatch.setattr(watch, 't_speed', lambda m: {'ok': True, 'tps': speed['tps'], 'detail': ''})
    st, lines = watch.live({}, 1000)
    speed['tps'] = 90.0
    st, lines = watch.live(st, 1000 + watch.RETEST_S)
    assert lines == []
    speed['tps'] = 80.0
    st, lines = watch.live(st, 1000 + 2 * watch.RETEST_S)
    assert 'decode speed 100.0 -> 80.0 tok/s' in lines[0]


def test_live_posts_once_then_only_on_flip(fake, monkeypatch):
    st, lines = watch.live({}, 1000)
    assert 'new model or revision' in lines[0] and '| tool call | pass |' in '\n'.join(lines)
    st, lines = watch.live(st, 2000)
    assert lines == [] and Fake.calls == 4  # not due again yet
    st, lines = watch.live(st, 1000 + watch.RETEST_S)
    assert lines == []  # daily retest, same results: quiet
    Fake.tool_ok = False
    st, lines = watch.live(st, 1000 + 2 * watch.RETEST_S)
    assert 'pass/fail changed: tool call' in lines[0] and '| tool call | **FAIL** |' in '\n'.join(lines)


def test_live_defers_while_busy_then_runs(fake):
    Fake.running = 2
    st = {}
    for _ in range(watch.MAX_DEFER):
        st, lines = watch.live(st, 1000)
        assert lines == [] and Fake.calls == 0
    st, lines = watch.live(st, 1000)
    assert lines and Fake.calls == 4


def test_live_skips_qwen_and_reports_when_inkling_goes_away(fake):
    Fake.model = 'qwen3.8-27b'
    assert watch.live({}, 1000) == ({'served': None}, [])
    st, lines = watch.live({'served': 'inkling-2-mini'}, 1000)
    assert lines == ['- Inkling is no longer served by vLLM (now: qwen3.8-27b).'] and Fake.calls == 0


def test_live_keeps_state_when_vllm_is_down(monkeypatch):
    monkeypatch.setattr(watch, 'VLLM', 'http://127.0.0.1:9')
    assert watch.live({'served': 'inkling-2-mini'}, 1000) == ({'served': 'inkling-2-mini'}, [])


def test_first_release_tag_with_the_fix_is_reported_once(monkeypatch):
    tags = ['v0.35.0rc0', 'v0.34.1', 'v0.34.0', 'v0.33.0']
    def gh_api(path, jq=None):
        if path.startswith('repos/vllm-project/vllm/tags'):
            return json.dumps(tags)
        return 'behind' if '/compare/v0.35' in path or '/compare/v0.36' in path else 'diverged'
    monkeypatch.setattr(watch, 'gh_api', gh_api)
    monkeypatch.setattr(watch, 'image_published', lambda tag: False)
    old = {'checked': {'v0.34.0': False}, 'images': {}}
    pre = watch.vllm_tags(old)
    assert pre['checked'] == {'v0.34.0': False, 'v0.35.0rc0': True, 'v0.34.1': False}  # v0.33.0 never compared
    assert watch.upstream_lines({'vllm': old}, {'vllm': pre}) == [
        '- vLLM pre-release **v0.35.0rc0** contains the Inkling commit `8c102beb`.']
    tags[:0] = ['v0.35.0']
    rel = watch.vllm_tags(pre)
    lines = watch.upstream_lines({'vllm': pre}, {'vllm': rel})
    assert len(lines) == 1 and 'release **v0.35.0**' in lines[0] and 'not published yet' in lines[0]
    monkeypatch.setattr(watch, 'image_published', lambda tag: True)
    img = watch.vllm_tags(rel)
    assert watch.upstream_lines({'vllm': rel}, {'vllm': img}) == [
        '- Image `vllm/vllm-openai:v0.35.0` (first release with the Inkling commit) is now published.']
    tags[:0] = ['v0.36.0rc0', 'v0.35.1']
    later = watch.vllm_tags(img)
    assert later['first'] == {'pre': 'v0.35.0rc0', 'release': 'v0.35.0'}
    assert watch.upstream_lines({'vllm': img}, {'vllm': later}) == []


def test_docker_hub_error_keeps_old_answer(monkeypatch):
    import urllib.error
    def hub(url, timeout):
        raise urllib.error.HTTPError(url, 503, 'unavailable', {}, None)
    monkeypatch.setattr(watch.urllib.request, 'urlopen', hub)
    with pytest.raises(urllib.error.HTTPError):
        watch.image_published('v0.35.0')


def test_recipe_ampere_entry_is_flagged():
    base = {'min_vllm': '0.35.0', 'install_note': 'n', 'nightly': 'n', 'ampere': 'a', 'hardware': {'h100': 'verified'}}
    grown = dict(base, hardware={'h100': 'verified', 'rtx3090': 'verified'})
    lines = watch.upstream_lines({'recipe': base}, {'recipe': grown})
    assert any('Ampere hardware: rtx3090' in l for l in lines)
    for other in ('rtx5090', 'rtx4090', 'l40s', 'b200'):
        lines = watch.upstream_lines({'recipe': base}, {'recipe': dict(base, hardware={'h100': 'verified', other: 'ok'})})
        assert not any('Ampere' in l for l in lines) and len(lines) == 1
    assert watch.upstream_lines({'recipe': base}, {'recipe': dict(base)}) == []


def test_source_errors_report_once_per_streak():
    old = {}
    for run in range(1, 6):
        counts, lines = watch.error_lines(old, {'club': 'TimeoutExpired'})
        old = {'fails': counts}
        assert bool(lines) == (run == watch.FAILS_BEFORE_REPORT)
    assert watch.error_lines(old, {}) == ({}, [])


def test_main_first_run_silent_and_lock_skips(fake, monkeypatch, capsys, tmp_path):
    Fake.model = 'qwen3.8-27b'
    monkeypatch.setattr(watch, 'collect', lambda old: ({'issue': {'state': 'open'}}, {}))
    monkeypatch.setattr('sys.argv', ['inkling-watch.py', '--dry-run'])
    watch.main()
    assert capsys.readouterr().out == '' and Path(watch.STATE).exists()
    Path(watch.STATE).write_text(json.dumps({'live': {'served': 'inkling-2-mini'}}))
    with open(watch.STATE + '.lock', 'w') as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        watch.main()
    assert capsys.readouterr().out == ''
    watch.main()
    assert 'no longer served' in capsys.readouterr().out


def test_failed_comment_keeps_state_for_retry(fake, monkeypatch, capsys):
    Fake.model = 'qwen3.8-27b'
    monkeypatch.setattr(watch, 'collect', lambda old: ({}, {}))
    monkeypatch.setattr('sys.argv', ['inkling-watch.py'])
    monkeypatch.delenv('INKLING_WATCH_DRY_RUN', raising=False)
    Path(watch.STATE).parent.mkdir(parents=True, exist_ok=True)
    Path(watch.STATE).write_text(json.dumps({'live': {'served': 'inkling-2-mini'}}))
    posts = []

    class Done:
        def __init__(self, rc):
            self.returncode, self.stderr = rc, 'HTTP 502'

    monkeypatch.setattr(watch.subprocess, 'run', lambda cmd, **k: posts.append(cmd) or Done(1))
    watch.main()
    saved = json.loads(Path(watch.STATE).read_text())
    assert saved['live']['served'] is None and 'no longer served' in saved['pending']
    assert 'will retry' in capsys.readouterr().out
    monkeypatch.setattr(watch.subprocess, 'run', lambda cmd, **k: posts.append(cmd) or Done(0))
    watch.main()
    assert 'pending' not in json.loads(Path(watch.STATE).read_text())
    assert len(posts) == 2 and posts[0][:4] == ['gh', 'issue', 'comment', '4099'] and 'no longer served' in posts[1][-1]
    watch.main()
    assert len(posts) == 2


def test_pending_retry_alone_prints_nothing(fake, monkeypatch, capsys):
    Fake.model = 'qwen3.8-27b'
    monkeypatch.setattr(watch, 'collect', lambda old: ({}, {}))
    monkeypatch.setattr('sys.argv', ['inkling-watch.py'])
    monkeypatch.delenv('INKLING_WATCH_DRY_RUN', raising=False)
    Path(watch.STATE).parent.mkdir(parents=True, exist_ok=True)
    Path(watch.STATE).write_text(json.dumps({'live': {}, 'pending': '**Inkling watch**\n- old news'}))
    monkeypatch.setattr(watch.subprocess, 'run', lambda cmd, **k: type('R', (), {'returncode': 1, 'stderr': 'x'})())
    watch.main()
    assert capsys.readouterr().out == ''
    assert json.loads(Path(watch.STATE).read_text())['pending'] == '**Inkling watch**\n- old news'


def test_is_a_git_cron_job():
    jobs = (APP / 'cron/jobs.txt').read_text()
    assert 'inkling-watch|every 60m|inkling-watch.py|' in jobs
    files = yaml.safe_load((APP / 'kustomization.yaml').read_text())['configMapGenerator']
    assert any('cron-inkling-watch.py=cron/inkling-watch.py' in g.get('files', []) for g in files)


def test_qwen4_behind_the_inkling_alias_is_not_inkling():
    qwen4 = {'id': 'inkling-2-mini', 'root': '/models/Qwen4-35B-A3B-W4A16-FP8PLE-ee8dacf40c7a', 'max_model_len': 262144}
    assert not watch.is_inkling(qwen4)
    assert not watch.t_identity(qwen4, '0.1')['ok']
    assert watch.is_inkling({'id': 'inkling-2-mini', 'root': '/models/Inkling-2-Mini-ed40e7da625f'})
