"""hardbench (#4219): fake-server runs, resume, identity refusal, compare INCOMPLETE cases and grader smoke."""
import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / 'benchmarks/ai-realworld-load/tools'
sys.path.insert(0, str(TOOLS))
import hardbench  # noqa: E402
import hardbench_grade as hg  # noqa: E402
from openai_probe import stream_chat  # noqa: E402

ARMS = ROOT / 'benchmarks/ai-realworld-load/workloads/hardbench/arms'
TASKS = ['code-cron-next', 'logs-pool-exhaustion']  # one files task and one answer task keep the runs fast
NO_SANDBOX = not hg.sandbox_prefix()  # where unshare is unavailable, tests grade with --allow-unsandboxed


def cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    argv = [str(a) for a in argv] + (['--allow-unsandboxed'] if NO_SANDBOX and argv[0] in ('run', 'grade', 'selftest') else [])
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = hardbench.main(argv)
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


class Fake:
    """A fake OpenAI-compatible server. flavour: vllm | llamacpp | bare. Replies with each task's reference.md."""

    def __init__(self, flavour='vllm', context=131072, models=('m',), fail=()):
        self.flavour, self.context, self.models, self.fail = flavour, context, list(models), set(fail)
        self.queries = self.hits = self.requests = 0
        self.bodies = []
        self.replies = {}
        for t in hg.all_tasks():
            head = (t['_dir'] / 'prompt.md').read_text().splitlines()[0]
            self.replies[head] = (t['id'], (t['_dir'] / 'reference.md').read_text())
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

            def send(self, code, body, ctype='application/json'):
                data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
                self.send_response(code)
                self.send_header('Content-Type', ctype)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                if self.path == '/v1/models':
                    data = [{'id': m, 'object': 'model'} for m in fake.models]
                    if fake.flavour == 'vllm':
                        for d in data:
                            d['max_model_len'] = fake.context
                    return self.send(200, {'object': 'list', 'data': data})
                if self.path == '/metrics' and fake.flavour == 'vllm':
                    return self.send(200, f'vllm:prefix_cache_queries_total{{model_name="m"}} {fake.queries}\n'
                                          f'vllm:prefix_cache_hits_total{{model_name="m"}} {fake.hits}\n'
                                          'vllm:num_requests_running{model_name="m"} 0\n', 'text/plain')
                if self.path == '/metrics' and fake.flavour == 'llamacpp':
                    return self.send(200, f'llamacpp:prompt_tokens_total {fake.requests * 100}\n'
                                          f'llamacpp:tokens_predicted_total {fake.requests * 40}\n'
                                          'llamacpp:requests_processing 0\n', 'text/plain')
                if self.path == '/props' and fake.flavour == 'llamacpp':
                    return self.send(200, {'default_generation_settings': {'n_ctx': fake.context}})
                if self.path == '/slots' and fake.flavour == 'llamacpp':
                    return self.send(200, [{'id': 0, 'is_processing': False}])
                if self.path.startswith('/api/v1/query_range'):
                    now = time.time()
                    return self.send(200, {'data': {'result': [{'values': [[now - 600 + i, '200'] for i in range(0, 700, 5)]}]}})
                if self.path.startswith('/api/v1/query'):
                    return self.send(200, {'data': {'result': [{'value': [time.time(), '12345']}]}})
                self.send(404, {'error': 'not found'})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                fake.bodies.append(body)
                text = body['messages'][-1]['content']
                tid, reply = next((v for k, v in fake.replies.items() if k in text), ('?', 'no idea'))
                if (tid, body.get('seed')) in fake.fail:
                    fake.fail.discard((tid, body.get('seed')))
                    return self.send(500, {'error': 'boom'})
                fake.requests += 1
                fake.queries += 1000
                fake.hits += 600
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.end_headers()

                def chunk(obj):
                    self.wfile.write(b'data: ' + json.dumps(obj).encode() + b'\n\n')
                    self.wfile.flush()

                time.sleep(0.01)  # a measurable prefill, so ttft never rounds to 0 and nulls prefill_tps
                chunk({'choices': [{'delta': {'reasoning_content': 'thinking about it'}}]})
                time.sleep(0.02)
                parts = [reply[i:i + 200] for i in range(0, len(reply), 200)]
                for p in parts:
                    chunk({'choices': [{'delta': {'content': p}}]})
                    time.sleep(0.005)
                chunk({'choices': [{'delta': {}, 'finish_reason': 'stop'}]})
                usage = {'prompt_tokens': 3000, 'completion_tokens': 40 * len(parts), 'total_tokens': 0}
                final = {'choices': [], 'usage': usage}
                if fake.flavour == 'vllm':
                    usage['completion_tokens_details'] = {'reasoning_tokens': 7}
                    usage['prompt_tokens_details'] = {'cached_tokens': 2048}
                if fake.flavour == 'llamacpp':
                    final['timings'] = {'prompt_n': 3000, 'prompt_ms': 300.0, 'predicted_n': usage['completion_tokens'],
                                        'predicted_ms': 900.0}
                chunk(final)
                self.wfile.write(b'data: [DONE]\n\n')

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.url = f'http://127.0.0.1:{self.server.server_port}/v1'
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()



class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='hardbench-test-'))
        self.fakes = []

    def tearDown(self):
        for f in self.fakes:
            f.close()

    def fake(self, **kw):
        f = Fake(**kw)
        self.fakes.append(f)
        return f

    def arm(self, name, fake, **extra):
        cfg = {'arm': name, 'endpoint': fake.url, 'model': 'm', 'api_key_env': 'HARDBENCH_TEST_KEY',
               'engine': 'vllm', 'quant': 'W4A16', 'effort': 'high', 'effort_via': 'top', 'max_tokens': 2048,
               'seeds': [1, 2], 'request': {}, 'metrics': fake.flavour if fake.flavour != 'bare' else 'none',
               'expect': {'context': 131072}}
        cfg.update(extra)
        path = self.tmp / f'{name}.json'
        path.write_text(json.dumps(cfg))
        return path

    def run_arm(self, arm, out, *more):
        return cli('run', '--arm', arm, '--out', out, '--tasks', ','.join(TASKS), *more)


class Probe(unittest.TestCase):
    def test_new_stream_keys(self):
        for flavour in ('vllm', 'llamacpp', 'bare'):
            with self.subTest(flavour=flavour):
                f = Fake(flavour)
                try:
                    body = {'model': 'm', 'stream': True, 'stream_options': {'include_usage': True}, 'max_tokens': 64,
                            'messages': [{'role': 'user', 'content': 'hi'}]}
                    r = stream_chat(f.url, body, 'k', 30)
                finally:
                    f.close()
                self.assertIsNone(r['error'])
                self.assertEqual(r['content'], 'no idea')
                self.assertLess(r['ttft_s'], r['ttfa_s'])
                self.assertIsNotNone(r['t_first_s'])
                self.assertGreaterEqual(r['t_last_s'], r['t_first_s'])
                self.assertEqual(r['reasoning_tokens'], 7 if flavour == 'vllm' else None)
                self.assertEqual(r['cached_tokens'], 2048 if flavour == 'vllm' else None)
                self.assertEqual(bool(r['timings']), flavour == 'llamacpp')


class Run(Base):
    def test_complete_vllm_arm(self):
        f = self.fake()
        prom = {'adapter': 'prometheus', 'url': f.url.removesuffix('/v1'), 'query': 'sum(p)',
                'energy_query': 'sum(increase(e[{range}]))', 'energy_scale': 0.001}
        out = self.tmp / 'a-out.json'
        code, stdout, err = self.run_arm(self.arm('a', f, power=prom), out)
        self.assertEqual(code, 0, err)
        res = json.loads(out.read_text())
        self.assertEqual(res['status'], 'complete')
        self.assertEqual(len(res['rows']), 4)
        self.assertEqual([r['seed'] for r in res['rows']], [1, 1, 2, 2])
        self.assertTrue(all(r['grade']['pass'] for r in res['rows']), [r['grade'] for r in res['rows']])
        m, e = res['rows'][0]['metrics'], res['rows'][0]['engine']
        for key in ('ttft_s', 'ttfa_s', 'decode_tps', 'prefill_tps', 'prefill_uncached_tps', 'total_s'):
            self.assertIsNotNone(m[key], key)
        self.assertEqual((m['cached_tokens'], m['reasoning_tokens']), (2048, 7))
        self.assertEqual((e['prefix_cache_queries'], e['prefix_cache_hits'], e['running_at_send']), (1000, 600, 0))
        self.assertTrue(e['shared'])
        self.assertIsNotNone(res['rows'][0]['energy']['energy_j'])
        s = res['summary']
        self.assertEqual((s['passed'], s['graded'], s['errors']), (4, 4, 0))
        self.assertEqual(s['energy_crosscheck_j'], 12.3)
        self.assertEqual(s['timing_rows'], 'idle server')
        self.assertEqual(res['identity']['context_source'], '/v1/models max_model_len')
        self.assertEqual(res['suite']['sha256'], hg.suite_sha256())
        self.assertEqual(f.bodies[0]['reasoning_effort'], 'high')
        self.assertEqual(f.bodies[0]['seed'], 1)

    def test_llamacpp_arm_reads_props_and_timings(self):
        f = self.fake(flavour='llamacpp')
        out = self.tmp / 'l-out.json'
        code, _, err = self.run_arm(self.arm('l', f, engine='llamacpp', effort_via='kwargs'), out)
        self.assertEqual(code, 0, err)
        res = json.loads(out.read_text())
        self.assertEqual(res['identity']['context_source'], '/props n_ctx')
        e = res['rows'][0]['engine']
        self.assertEqual((e['prompt_tokens'], e['slots_busy_at_send']), (100, 0))
        self.assertEqual(e['timings']['prompt_n'], 3000)
        self.assertEqual(f.bodies[0]['chat_template_kwargs'], {'reasoning_effort': 'high'})
        self.assertNotIn('reasoning_effort', f.bodies[0])

    def test_bare_server_asserts_context_and_nulls_engine(self):
        f = self.fake(flavour='bare')
        out = self.tmp / 'b-out.json'
        code, _, err = self.run_arm(self.arm('b', f, effort=None, effort_via='none'), out)
        self.assertEqual(code, 0, err)
        res = json.loads(out.read_text())
        self.assertEqual(res['identity']['context_source'], 'asserted')
        self.assertIsNone(res['rows'][0]['engine'])
        self.assertIsNone(res['rows'][0]['metrics']['cached_tokens'])
        self.assertNotIn('reasoning_effort', f.bodies[0])

    def test_effort_without_routing_and_request_overrides_are_refused(self):
        f = self.fake()
        for extra, msg in (({'effort_via': 'none'}, 'would send no effort'),
                           ({'request': {'model': 'other', 'seed': 9}}, 'may not override model, seed'),
                           ({'request': {'max_tokens': 1}}, 'may not override max_tokens')):
            with self.subTest(extra=extra):
                code, _, _ = self.run_arm(self.arm('x', f, **extra), self.tmp / 'x-out.json')
                self.assertIn(msg, str(code))
        self.assertEqual(f.requests, 0)

    def test_effort_in_request_extras_must_match_the_arm(self):
        # Codex r2/r3 arms: extra effort with no arm effort, cross-route values, explicit nulls, non-boolean switches.
        f = self.fake()
        high = "arm's effort is 'high'"
        refused = (
            ({'effort': None, 'effort_via': 'none', 'request': {'reasoning_effort': 'high'}}, "arm's effort is None"),
            ({'effort_via': 'top', 'request': {'chat_template_kwargs': {'reasoning_effort': 'low'}}}, high),
            ({'effort_via': 'kwargs', 'request': {'reasoning_effort': 'low'}}, high),
            ({'effort_via': 'top', 'request': {'reasoning_effort': 'low'}}, high),
            ({'effort_via': 'top', 'request': {'reasoning': {'effort': 'medium'}}}, high),
            ({'effort_via': 'top', 'request': {'reasoning_effort': None}}, high),
            ({'effort_via': 'kwargs', 'request': {'chat_template_kwargs': {'reasoning_effort': None}}}, high),
            ({'effort_via': 'top', 'request': {'reasoning_effort': 1}}, high),
            ({'effort_via': 'top', 'request': {'chat_template_kwargs': {'enable_thinking': False}}}, 'thinking off'),
            ({'effort_via': 'top', 'request': {'thinking': {'type': 'disabled'}}}, 'not true/false'),
            ({'effort_via': 'top', 'request': {'chat_template_kwargs': {'enable_thinking': 'false'}}}, 'not true/false'),
            ({'effort_via': 'top', 'request': {'enable_thinking': 0}}, 'not true/false'),
            ({'effort_via': 'top', 'request': {'enable_thinking': None}}, 'not true/false'),
            ({'effort_via': 'top', 'request': {'thinking': {'type': 'disabled'},
                                               'chat_template_kwargs': {'enable_thinking': True}}}, 'not true/false'),
            ({'effort': None, 'effort_via': 'none',
              'request': {'enable_thinking': True, 'chat_template_kwargs': {'enable_thinking': False}}}, 'conflicting'),
            # Codex r4: controls hardbench cannot check, and malformed chat_template_kwargs.
            ({'effort_via': 'top', 'request': {'reasoning': {'enabled': False}}}, 'reasoning.enabled'),
            ({'effort_via': 'top', 'request': {'reasoning': {'exclude': True}}}, 'reasoning.exclude'),
            ({'effort_via': 'top', 'request': {'reasoning': 'none'}}, 'sets reasoning,'),
            ({'effort_via': 'top', 'request': {'thinking_budget': 0}}, 'thinking_budget'),
            ({'effort_via': 'kwargs', 'request': {'chat_template_kwargs': {'thinking_budget': 0}}}, 'thinking_budget'),
            ({'effort_via': 'top', 'request': {'extra_body': {'reasoning_effort': 'low'}}}, 'extra_body.reasoning_effort'),
            ({'effort_via': 'top', 'request': {'extra_body': {'chat_template_kwargs': {'enable_thinking': False}}}},
             'extra_body.chat_template_kwargs'),
            ({'effort_via': 'kwargs', 'request': {'chat_template_kwargs': [['enable_thinking', True]]}}, 'not list'),
            ({'effort_via': 'top', 'request': {'chat_template_kwargs': 'enable_thinking=false'}}, 'not str'),
        )
        for extra, msg in refused:
            with self.subTest(extra=extra):
                code, _, _ = self.run_arm(self.arm('x', f, **extra), self.tmp / 'x-out.json')
                self.assertIn(msg, str(code))
        self.assertEqual(f.requests, 0)
        cfg = dict(hardbench.DEFAULTS, model='m', effort='high', effort_via='kwargs',
                   request={'chat_template_kwargs': {'add_generation_prompt': True}})
        self.assertEqual(hardbench.request_body(cfg, 't', 1)['chat_template_kwargs'],
                         {'add_generation_prompt': True, 'reasoning_effort': 'high'})
        with self.assertRaises(ValueError):
            hardbench.request_body(dict(cfg, effort=None, effort_via='none', request={'reasoning_effort': 'high'}), 't', 1)

    def test_effective_effort_reads_the_real_request(self):
        base = dict(hardbench.DEFAULTS, model='m', effort=None, effort_via='none')
        off = dict(base, request={'chat_template_kwargs': {'enable_thinking': False}})
        self.assertEqual(hardbench.effective_effort(base), (None, 'none'))
        self.assertEqual(hardbench.effective_effort(off), ('None, thinking off', 'chat_template_kwargs.enable_thinking'))
        bad = dict(base, request={'reasoning_effort': 'high'})
        self.assertEqual(hardbench.effective_effort(bad)[1], 'invalid')

    def test_submillisecond_ttft_keeps_prefill_and_missing_ttft_stays_null(self):
        usage = {'prompt_tokens': 60, 'completion_tokens': 5}
        fast = hardbench.row_metrics({'usage': usage, 'ttft_s': 0.0, 'ttft_raw_s': 0.0002})
        self.assertEqual((fast['ttft_s'], fast['prefill_tps']), (0.0002, 300000.0))
        for r in ({'usage': usage, 'ttft_s': None, 'ttft_raw_s': None}, {'usage': usage},
                  {'usage': usage, 'ttft_raw_s': 0.0}, {'usage': usage, 'ttft_raw_s': -0.1}):
            with self.subTest(r=r):
                m = hardbench.row_metrics(r)
                self.assertEqual((m['ttft_s'], m['prefill_tps']), (None, None))
        self.assertEqual(hardbench.row_metrics({'usage': usage, 'ttft_s': 0.5})['prefill_tps'], 120.0)

    def test_stream_submillisecond_and_missing_ttft(self):
        import io
        import openai_probe as probe
        from unittest.mock import patch
        class Response(io.BytesIO):
            status = 200
        for delta in (0.0002, None):
            events = [] if delta is None else [{'choices': [{'delta': {'content': 'a'}}]}]
            events += [{'choices': [], 'usage': {'prompt_tokens': 3000, 'completion_tokens': 1}}]
            data = b''.join(b'data: ' + json.dumps(e).encode() + b'\n\n' for e in events) + b'data: [DONE]\n\n'
            clock = [100, 100 + delta, 100 + delta, 100.1] if delta is not None else [100, 100.1]
            with self.subTest(delta=delta), patch.object(probe.urllib.request, 'urlopen', return_value=Response(data)), \
                    patch.object(probe.time, 'monotonic', side_effect=clock):
                result = probe.stream_chat('http://fixture.invalid/v1', {'model': 'm'})
            metrics = hardbench.row_metrics(result)
            if delta is None:
                self.assertIsNone(metrics['ttft_s'])
                self.assertIsNone(metrics['prefill_tps'])
            else:
                self.assertAlmostEqual(metrics['ttft_s'], delta)
                self.assertEqual(metrics['prefill_tps'], 15000000.0)

    def test_summary_energy_uses_covered_rows_and_unmeasured_is_null(self):
        def row(passed, out, joules):
            return {'metrics': hardbench.row_metrics({'usage': {'completion_tokens': out}}),
                    'grade': {'pass': passed, 'why': 'ok' if passed else 'tests'}, 't_start': 0, 't_end': 10,
                    'energy': {'energy_j': joules}, 'engine': None}
        s = hardbench.summarise({'rows': [row(True, 100, 1000.0), row(True, 900, None), row(False, 50, None)]})
        self.assertEqual((s['energy_j'], s['energy_coverage'], s['j_per_pass'], s['j_per_1k_out'], s['mean_w']),
                         (1000.0, '1/3', 1000.0, 10000.0, 100.0))
        self.assertEqual((s['cached_tokens'], s['prefix_cache_hits'], s['prefix_cache_queries']), (None, None, None))

    def test_error_row_is_incomplete_then_resume_fills_it(self):
        f = self.fake(fail={('logs-pool-exhaustion', 2)})
        arm, out = self.arm('r', f), self.tmp / 'r-out.json'
        code, _, err = self.run_arm(arm, out)
        self.assertEqual(code, 2)
        self.assertIn('INCOMPLETE', err)
        res = json.loads(out.read_text())
        self.assertEqual(res['status'], 'INCOMPLETE')
        bad = [r for r in res['rows'] if r['error']]
        self.assertEqual([(r['task'], r['seed']) for r in bad], [('logs-pool-exhaustion', 2)])
        self.assertIsNone(bad[0]['grade'])
        sent = len(f.bodies)
        code, _, err = self.run_arm(arm, out, '--resume')
        self.assertEqual(code, 0, err)
        self.assertEqual(len(f.bodies), sent + 1)
        self.assertEqual(json.loads(out.read_text())['status'], 'complete')

    def test_no_grade_then_grade_offline(self):
        f = self.fake()
        out = self.tmp / 'n-out.json'
        code, _, _ = self.run_arm(self.arm('n', f), out, '--no-grade')
        self.assertEqual(code, 0)
        self.assertTrue(all(r['grade'] is None for r in json.loads(out.read_text())['rows']))
        code, stdout, _ = cli('grade', out)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.read_text())['summary']['passed'], 4)


class Identity(Base):
    def test_wrong_context_refused(self):
        f = self.fake(context=262144)
        code, _, err = self.run_arm(self.arm('x', f), self.tmp / 'x-out.json')
        self.assertEqual(code, 2)
        self.assertIn('server context is 262144, expected 131072', err)
        self.assertEqual(f.bodies, [])

    def test_missing_served_id_refused(self):
        f = self.fake()
        arm = self.arm('x', f, expect={'context': 131072, 'served_ids_include': ['m-looped']})
        code, _, err = self.run_arm(arm, self.tmp / 'x-out.json')
        self.assertEqual(code, 2)
        self.assertIn("lack 'm-looped'", err)

    def test_unserved_model_refused(self):
        f = self.fake(models=('other',))
        code, _, err = self.run_arm(self.arm('x', f), self.tmp / 'x-out.json')
        self.assertEqual(code, 2)
        self.assertIn("model 'm' is not served", err)

    def test_kube_env_without_kube_refused(self):
        f = self.fake()
        arm = self.arm('x', f, expect={'context': 131072, 'kube_env': {'VLLM_LOOPED_NUM_PASSES': '3'}})
        code, _, err = self.run_arm(arm, self.tmp / 'x-out.json')
        self.assertEqual(code, 2)
        self.assertIn('needs a kube section', err)

    def test_resume_against_a_different_server_refused(self):
        f = self.fake(fail={('logs-pool-exhaustion', 2)})
        arm, out = self.arm('r', f), self.tmp / 'r-out.json'
        self.assertEqual(self.run_arm(arm, out)[0], 2)
        f.models.append('surprise')
        code, _, err = self.run_arm(arm, out, '--resume')
        self.assertEqual(code, 2)
        self.assertIn('different suite, config or server identity', err)

    def test_shipped_arms_are_valid(self):
        names = sorted(p.name for p in ARMS.glob('*.json'))
        self.assertEqual(names, ['llamacpp.example.json', 'looped-t1.json', 'looped-t2.json', 'looped-t3.json',
                                 'stock-control.json'])
        for p in ARMS.glob('*.json'):
            cfg = json.loads(p.read_text())
            with self.subTest(arm=p.name):
                self.assertEqual(cfg['seeds'], [1, 2, 3])
                self.assertEqual(cfg['max_tokens'], 16384)
                self.assertIn(cfg['effort_via'], ('top', 'kwargs', 'none'))
                self.assertTrue(cfg['expect']['context'])
        t3 = json.loads((ARMS / 'looped-t3.json').read_text())
        self.assertEqual(t3['expect']['kube_env'], {'VLLM_LOOPED_NUM_PASSES': '3'})


class Compare(Base):
    @classmethod
    def setUpClass(cls):
        cls.tmpc = Path(tempfile.mkdtemp(prefix='hardbench-cmp-'))
        f = Fake()
        try:
            cls.arms = {}
            for name in ('base', 'other'):
                out = cls.tmpc / f'{name}.json'
                path = cls.tmpc / f'{name}-arm.json'
                path.write_text(json.dumps({'arm': name, 'endpoint': f.url, 'model': 'm', 'engine': 'vllm',
                                            'quant': 'W4A16', 'effort': 'high', 'effort_via': 'top', 'max_tokens': 2048,
                                            'seeds': [1, 2, 3], 'metrics': 'vllm', 'expect': {'context': 131072}}))
                code, _, err = cli('run', '--arm', path, '--out', out, '--tasks', ','.join(TASKS))
                assert code == 0, err
                cls.arms[name] = json.loads(out.read_text())
        finally:
            f.close()

    def files(self):
        return json.loads(json.dumps(self.arms['base'])), json.loads(json.dumps(self.arms['other']))

    def code_and_text(self, a, b, allow=''):
        pa, pb = self.tmp / 'A.json', self.tmp / 'B.json'
        pa.write_text(json.dumps(a))
        pb.write_text(json.dumps(b))
        args = ['compare', pa, pb] + (['--allow-diff', allow] if allow else [])
        code, out, _ = cli(*args)
        return code, out

    def test_table_both_p_values_and_note(self):
        a, b = self.files()
        for r in b['rows']:
            if r['task'] == 'code-cron-next':
                r['grade'] = {'pass': False, 'why': 'tests', 'output': ''}
        md = self.tmp / 'cmp.md'
        code, out = self.code_and_text(a, b)
        self.assertEqual(code, 0, out)
        self.assertIn('code-cron-next', out)
        self.assertIn('ceiling (3/3 everywhere): 1 task(s); floor (0/3 everywhere): 0 task(s)', out)
        self.assertIn('tasks +0 -1 (ties dropped), pairs +0 -3', out)
        self.assertIn('OUTCOME other vs base: inconclusive (sign test p=1.0000; McNemar p=0.2500, optimistic', out)
        self.assertIn(hardbench.NOTE, out)
        code, _, _ = cli('compare', self.tmp / 'A.json', self.tmp / 'B.json', '--md', md)
        self.assertIn('OUTCOME', md.read_text())

    def test_sign_test_values(self):
        self.assertEqual(hardbench.binom_p(5, 0), 0.0625)
        self.assertLess(hardbench.binom_p(6, 0), 0.05)
        self.assertEqual(hardbench.binom_p(0, 0), 1.0)
        self.assertEqual(hardbench.binom_p(3, 3), 1.0)

    def assertIncomplete(self, mutate, needle, allow=''):
        a, b = self.files()
        mutate(a, b)
        code, out = self.code_and_text(a, b, allow)
        self.assertEqual(code, 2, out)
        self.assertIn(needle, out)
        self.assertNotIn('OUTCOME', out)

    def test_incomplete_cases(self):
        def setter(*path_value):
            def mutate(a, b):
                *path, value = path_value
                obj = b
                for p in path[:-1]:
                    obj = obj[p]
                obj[path[-1]] = value
            return mutate

        cases = [
            (setter('suite', 'sha256', 'x'), 'different suite hash'),
            (setter('config', 'seeds', [1, 2]), 'different seeds'),
            (setter('config', 'effort', 'low'), 'different effective effort (high via top vs low via top)'),
            (setter('config', 'effort_via', 'none'), 'different effective effort (high via top vs None via none)'),
            (setter('config', 'effort_via', 'kwargs'), 'different effort_via (top vs kwargs)'),
            (setter('config', 'max_tokens', 1), 'different max_tokens'),
            (setter('config', 'request', {'temperature': 0}), 'different request'),
            (setter('arm', 'base'), "same arm label 'base'"),
            (setter('identity', 'expect_ok', False), 'other: expect not met'),
            (setter('identity', 'context', 262144), 'different context (131072 vs 262144)'),
            (setter('config', 'engine', 'llamacpp'), 'different engine'),
            (setter('config', 'quant', 'IQ3_XXS'), 'different quant'),
            (lambda a, b: b['rows'].pop(), "missing"),
            (lambda a, b: b['rows'].append(b['rows'][0]), 'duplicate row'),
            (lambda a, b: b['rows'][0].update(error='http 500'), 'error http 500'),
            (lambda a, b: b['rows'][0].update(grade=None), 'ungraded'),
        ]
        for mutate, needle in cases:
            with self.subTest(needle=needle):
                self.assertIncomplete(mutate, needle)

    def test_allow_diff_prints_unmatched(self):
        a, b = self.files()
        b['identity']['context'] = 262144
        b['config']['engine'] = 'llamacpp'
        code, out = self.code_and_text(a, b, 'context,engine')
        self.assertEqual(code, 0, out)
        self.assertIn('UNMATCHED: context, engine', out)
        self.assertIn('OUTCOME', out)

    def test_three_arms(self):
        a, b = self.files()
        c = json.loads(json.dumps(b))
        c['arm'] = 'third'
        paths = []
        for name, data in (('A', a), ('B', b), ('C', c)):
            p = self.tmp / f'{name}.json'
            p.write_text(json.dumps(data))
            paths.append(p)
        code, out, _ = cli('compare', *paths)
        self.assertEqual(code, 0, out)
        self.assertEqual(out.count('OUTCOME'), 2)


class Grader(unittest.TestCase):
    def setUp(self):
        self.addCleanup(setattr, hg, 'ALLOW_UNSANDBOXED', hg.ALLOW_UNSANDBOXED)
        hg.ALLOW_UNSANDBOXED = NO_SANDBOX

    def test_every_task_is_declared(self):
        ids = sorted(t['id'] for t in hg.all_tasks())
        self.assertEqual(len(ids), 12, ids)
        self.assertEqual({t['category'] for t in hg.all_tasks()}, {'repo', 'race', 'logs', 'k8s', 'code'})

    def test_selftest_one_task_per_kind(self):
        for tid in ('code-cron-next', 'k8s-net-named-port'):
            with self.subTest(task=tid):
                self.assertEqual(hg.selftest(hg.all_tasks([tid])[0]), [])

    def test_answer_extraction_and_wrong_answers(self):
        task = hg.all_tasks(['k8s-net-named-port'])[0]
        right = 'ANSWER: deployment/storefront:spec.template.spec.containers[0].ports[0].name'
        self.assertTrue(hg.grade(task, right)['pass'])
        self.assertEqual(hg.grade(task, 'ANSWER: networkpolicy/storefront-allow-gateway:spec.ingress[0]')['why'], 'answer')
        self.assertEqual(hg.grade(task, 'I think it is the port name.')['why'], 'format')
        wrong = 'networkpolicy/storefront-allow-gateway:spec.ingress[0]'
        self.assertEqual(hg.grade(task, f'ANSWER: {wrong}\n{right}')['why'], 'format')
        self.assertEqual(hg.grade(task, f'{right}\nmore text')['why'], 'format')
        self.assertEqual(hg.grade(task, f'Not {wrong}.\n**{right}**')['why'], 'ok')

    def test_forged_unittest_output_fails(self):
        # Codex's counterfeit: print unittest's success text and exit 0 without running anything.
        task = hg.all_tasks(['code-cron-next'])[0]
        forged = 'import os\nos.write(1, b"Ran %d tests in 0.001s\\n\\nOK\\n")\nos._exit(0)\n' % task['tests']
        r = hg.grade(task, hg.reply_from_files({'cronnext.py': forged}))
        self.assertEqual((r['pass'], r['why']), (False, 'tests'), r)
        self.assertIn('no result', r['output'])

    def test_result_needs_every_hidden_test(self):
        task = hg.all_tasks(['code-cron-next'])[0]
        want = sorted(hg.hidden_test_ids(task))
        good = {'ran': task['tests'], 'passed': want + [f'v.T.test_{i}' for i in range(task['tests'] - len(want))],
                'failed': [], 'errors': [], 'skipped': 0}
        self.assertIsNone(hg.verdict(good, task))
        short = dict(good, passed=good['passed'][1:] + ['v.T.test_x'])
        self.assertIn('did not pass', hg.verdict(short, task))
        self.assertIn('no result', hg.verdict(None, task))

    def test_no_sandbox_fails_closed(self):
        task = hg.all_tasks(['code-cron-next'])[0]
        saved = hg._SANDBOX
        self.addCleanup(setattr, hg, '_SANDBOX', saved)
        hg._SANDBOX, hg.ALLOW_UNSANDBOXED = [], False
        reference = (task['_dir'] / 'reference.md').read_text()
        self.assertEqual(hg.grade(task, reference)['why'], 'sandbox')
        with self.assertRaises(SystemExit) as stop, contextlib.redirect_stderr(io.StringIO()):
            hardbench.main(['run', '--arm', str(ARMS / 'stock-control.json'), '--out', '/nonexistent/x.json'])
        self.assertIn('--allow-unsandboxed', str(stop.exception.code))

    @unittest.skipIf(NO_SANDBOX, 'unshare -rn is unavailable here')
    def test_sandbox_blocks_loopback_network(self):
        import socket
        server = socket.socket()
        server.bind(('127.0.0.1', 0))
        server.listen()
        server.settimeout(0.5)
        self.addCleanup(server.close)
        port = server.getsockname()[1]
        task = hg.all_tasks(['code-cron-next'])[0]
        ref = hg.extract_files((task['_dir'] / 'reference.md').read_text())
        probe = f'import socket\nsocket.create_connection(("127.0.0.1", {port}), timeout=2).sendall(b"leak")\n'
        r = hg.grade(task, hg.reply_from_files({'cronnext.py': probe + ref['cronnext.py']}))
        self.assertFalse(r['pass'])
        with self.assertRaises(socket.timeout):
            server.accept()

    def test_prompts_do_not_leak(self):
        for t in hg.all_tasks():
            text = hg.prompt(t)
            with self.subTest(task=t['id']):
                for a in t.get('answer', []):
                    self.assertNotIn(a, text.lower().replace('answer: ', '@@'))
                for h in (t['_dir'] / 'hidden').glob('*') if (t['_dir'] / 'hidden').exists() else []:
                    self.assertNotIn(h.read_text()[:400], text)


if __name__ == '__main__':
    os.environ.setdefault('HARDBENCH_TEST_KEY', 'test')
    unittest.main()
