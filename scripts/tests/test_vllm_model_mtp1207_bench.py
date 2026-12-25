"""mtp_ab_bench.py fails closed: live identity only, full identity comparison, unusable acceptance samples fail."""
import contextlib
import copy
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'benchmarks/ai-realworld-load/tools'))
import mtp_ab_bench as m  # noqa: E402

COMPONENT = ROOT / 'my-apps/ai/vllm/models/tech2wild-qwen4-35b-a3b-w4a16-mtp1207/kustomization.yaml'
DIGEST = 'sha256:' + '6' * 64


def component_container():
    patch = next(p for p in yaml.safe_load(COMPONENT.read_text())['patches']
                 if p.get('target', {}).get('kind') == 'Deployment')
    ops = {o['path']: o['value'] for o in yaml.safe_load(patch['patch']) if o['op'] == 'replace'}
    prefix = '/spec/template/spec/containers/0/'
    return {'name': 'llamacpp-server', 'image': ops[prefix + 'image'], 'args': list(ops[prefix + 'args']),
            'env': ops[prefix + 'env'], 'volumeMounts': [{'name': 'cache', 'mountPath': '/models'}]}


def pod(arm='B', mutate=None, name='llamacpp-server-abc', image_id='docker.io/vllm/vllm-openai@' + DIGEST):
    """A Ready pod built from the shipped candidate component, re-pointed at the arm's model path and depth."""
    c = component_container()
    c['args'][0] = '/models/' + m.ARMS[arm]['dir']
    i = c['args'].index('--speculative-config') + 1
    spec = json.loads(c['args'][i])
    spec['num_speculative_tokens'] = m.ARMS[arm]['mtp']
    c['args'][i] = json.dumps(spec)
    if mutate:
        mutate(c)
    return {'metadata': {'name': name, 'uid': 'uid-' + name},
            'spec': {'containers': [c]},
            'status': {'conditions': [{'type': 'Ready', 'status': 'True'}],
                       'containerStatuses': [{'name': 'llamacpp-server', 'imageID': image_id}]}}


def set_flag(name, value):
    def mutate(c):
        c['args'][c['args'].index(name) + 1] = value
    return mutate


def drop_flag(name, takes_value=True):
    def mutate(c):
        i = c['args'].index(name)
        del c['args'][i:i + (2 if takes_value else 1)]
    return mutate


def snapshot(depth=1, n=100.0, served='qwen4-35b-a3b', caching=True):
    return {m.SPEC[0]: n, m.SPEC[1]: n * depth, m.SPEC[2]: n * depth / 2,
            'per_pos': {str(p): n / 2 for p in range(depth)}, 'model_names': [served], 'prefix_caching': caching}


def advance(s, drafts=10.0):
    s = copy.deepcopy(s)
    depth = len(s['per_pos'])
    s[m.SPEC[0]] += drafts
    s[m.SPEC[1]] += drafts * depth
    s[m.SPEC[2]] += drafts * depth / 2
    s['per_pos'] = {p: v + drafts / 2 for p, v in s['per_pos'].items()}
    return s


def response(*_a, **_kw):
    return {'decode_tps': 10, 'ttft_s': 1, 'e2e_s': 2, 'usage': {'prompt_tokens': 200000}, 'error': None,
            'content': 'JADE-4471 Rotterdam',
            'tool_calls': [[{'function': {'name': 'get_weather', 'arguments': '{"city":"Rotterdam"}'}}]]}


class Harness(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / 'arm.json'

    def args(self, arm='B'):
        return mock.Mock(arm=arm, base_url='http://fake/v1', model='q', api_key='x', timeout=1, repeats=1,
                         rounds=1, long_tokens=20, tool_repeats=1, out=str(self.out))

    def run_arm(self, arm='B', live=None, served_root=None, served_len=m.CONTEXT, metrics=None):
        """Run one arm with every network call mocked; returns (exit code or SystemExit message, record or None)."""
        ident = m.pod_identity(live or pod(arm))
        base = snapshot(m.ARMS[arm]['mtp'])
        metrics = metrics or [base, base, advance(base), advance(base), advance(advance(base))]
        models = json.dumps({'data': [{'root': served_root or '/models/' + m.ARMS[arm]['dir'],
                                       'max_model_len': served_len}]})
        with mock.patch.object(m, 'live_pod', return_value=ident), \
                mock.patch.object(m, 'get', return_value=models), \
                mock.patch.object(m, 'metrics', side_effect=metrics), \
                mock.patch.object(m, 'single', return_value=[response()]), \
                mock.patch.object(m, 'one_round', return_value={'aggregate_tps': 10, 'requests': [response()]}), \
                mock.patch.object(m, 'stream_chat', side_effect=response), \
                contextlib.redirect_stdout(io.StringIO()):
            try:
                code = m.run(self.args(arm))
            except SystemExit as e:
                return str(e), (json.loads(self.out.read_text()) if self.out.exists() else None)
        return code, json.loads(self.out.read_text())

    def compare(self, records):
        paths = []
        for i, r in enumerate(records):
            p = Path(self.tmp.name) / f'{i}.json'
            p.write_text(json.dumps(r))
            paths.append(p)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = m.compare(paths)
        return code, out.getvalue()


class HappyPath(Harness):
    def test_matching_live_identity_records_ok(self):
        code, record = self.run_arm('B')
        self.assertEqual((code, record['status']), (0, 'OK'), record['problems'])
        self.assertEqual(record['identity']['mtp_depth'], 1)
        self.assertEqual(record['identity']['image_digest'], DIGEST)

    def test_arms_differing_only_in_model_path_and_depth_compare_ok(self):
        records = []
        for arm in 'ABCD':
            code, record = self.run_arm(arm)
            self.assertEqual(code, 0, record['problems'])
            records.append(record)
        code, out = self.compare(records)
        self.assertEqual(code, 0, out)
        self.assertIn('Verdict: OK', out)

    def test_per_pod_token_mount_name_is_ignored(self):
        records = []
        for arm, token in (('A', 'kube-api-access-aaaaa'), ('B', 'kube-api-access-bbbbb')):
            live = pod(arm, lambda c, t=token: c['volumeMounts'].append(
                {'name': t, 'mountPath': m.SA_TOKEN_MOUNT, 'readOnly': True}))
            code, record = self.run_arm(arm, live=live)
            self.assertEqual(code, 0, record['problems'])
            records.append(record)
        code, out = self.compare(records)
        self.assertEqual(code, 0, out)

    def test_token_mount_changes_beyond_its_random_name_fail_compare(self):
        def token(**kw):
            return lambda c: c['volumeMounts'].append(
                dict({'name': 'kube-api-access-aaaaa', 'mountPath': m.SA_TOKEN_MOUNT, 'readOnly': True}, **kw))
        _, a = self.run_arm('A', live=pod('A', token()))
        cases = {'readOnly': token(readOnly=False), 'name': token(name='custom-credentials'),
                 'subPath': token(subPath='x'), 'removed': None}
        for label, mutate in cases.items():
            with self.subTest(label):
                b = copy.deepcopy(a)
                b.update(arm='B', expected=m.ARMS['B'], served_root='/models/' + m.ARMS['B']['dir'])
                b['identity'] = m.pod_identity(pod('B', mutate))
                code, out = self.compare([a, b])
                self.assertEqual(code, 1, out)
                self.assertIn('volume_mounts', out)

    def test_other_volume_mount_change_still_fails_compare(self):
        _, a = self.run_arm('A')
        b = copy.deepcopy(a)
        b.update(arm='B', expected=m.ARMS['B'], served_root='/models/' + m.ARMS['B']['dir'])
        b['identity'] = m.pod_identity(pod('B', lambda c: c['volumeMounts'].append({'name': 'x', 'mountPath': '/x'})))
        code, out = self.compare([a, b])
        self.assertEqual(code, 1, out)
        self.assertIn('volume_mounts', out)


class DepthComesFromLiveState(Harness):
    """Finding 1: no operator-asserted depth, and unknown image/flags refuse."""

    def test_operator_switches_no_longer_exist(self):
        for extra in (['--no-kubectl'], ['--expect-mtp', '1']):
            with mock.patch.object(sys, 'argv', ['mtp_ab_bench.py', 'run', '--arm', 'A', '--out', 'x', *extra]), \
                    contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as e:
                m.main()
            self.assertEqual(e.exception.code, 2)

    def test_unreadable_pod_refuses_and_writes_nothing(self):
        with mock.patch.object(m.subprocess, 'run', side_effect=subprocess.CalledProcessError(1, 'kubectl')):
            with self.assertRaises(SystemExit) as e:
                m.live_pod()
        self.assertIn('Refusing to record', str(e.exception))
        with mock.patch.object(m.subprocess, 'run', side_effect=FileNotFoundError('kubectl')):
            with self.assertRaises(SystemExit):
                m.live_pod()

    def test_two_ready_pods_refuse(self):
        items = json.dumps({'items': [pod('B', name='a'), pod('B', name='b')]})
        with mock.patch.object(m.subprocess, 'run', return_value=mock.Mock(stdout=items)):
            with self.assertRaises(SystemExit) as e:
                m.live_pod()
        self.assertIn('found 2', str(e.exception))

    def test_unknown_image_or_flags_refuse(self):
        cases = {
            'image digest': pod('B', image_id='docker.io/vllm/vllm-openai:qwen4'),
            'speculative config': pod('B', drop_flag('--speculative-config')),
            'non-mtp speculative method': pod('B', set_flag('--speculative-config', '{"method":"ngram","num_speculative_tokens":1}')),
            'tensor parallel': pod('B', drop_flag('--tensor-parallel-size')),
            'max-num-seqs': pod('B', drop_flag('--max-num-seqs')),
            'max-model-len': pod('B', drop_flag('--max-model-len')),
            'prefix caching': pod('B', drop_flag('--enable-prefix-caching', takes_value=False)),
        }
        for label, live in cases.items():
            with self.subTest(label):
                result, record = self.run_arm('B', live=live)
                self.assertIn('Refusing to record', result)
                self.assertIsNone(record)

    def test_live_depth_not_the_arms_refuses(self):
        result, record = self.run_arm('C', live=pod('B'))  # C needs MTP=2; the pod runs 1 on the same weights
        self.assertIn('live MTP depth 1', result)
        self.assertIsNone(record)

    def test_metrics_positions_contradicting_the_pod_refuse(self):
        base = snapshot(depth=2)
        result, record = self.run_arm('B', metrics=[base] * 5)
        self.assertIn('contradict pod MTP depth 1', result)
        self.assertIsNone(record)

    def test_compare_rejects_records_without_live_identity(self):
        _, record = self.run_arm('A')
        a = copy.deepcopy(record)
        a['identity'] = {'mtp_depth': 1}
        b = copy.deepcopy(a)
        b.update(arm='B', expected=m.ARMS['B'], served_root='/models/' + m.ARMS['B']['dir'])
        code, out = self.compare([a, b])
        self.assertEqual(code, 1)
        self.assertIn('image_digest unknown', out)
        self.assertNotIn('Verdict: OK', out)


class IdentityIsCompared(Harness):
    """Finding 2: every serving field is compared and the pod path must be the served path."""

    def test_pod_path_contradicting_served_root_refuses(self):
        live = pod('A', lambda c: c['args'].__setitem__(0, '/models/WRONG'))
        result, record = self.run_arm('A', live=live)
        self.assertIn("contradicts the pod's model path /models/WRONG", result)
        self.assertIsNone(record)

    def test_served_length_contradicting_the_pod_refuses(self):
        result, _ = self.run_arm('B', served_len=131072)
        self.assertIn('max_model_len served 131072', result)

    def test_metrics_from_a_different_server_refuse(self):
        result, _ = self.run_arm('B', metrics=[snapshot(served='other-model')] * 5)
        self.assertIn('is not the pod', result)
        result, _ = self.run_arm('B', metrics=[snapshot(caching=False)] * 5)
        self.assertIn('prefix caching is False', result)

    def test_looped_plugin_refuses(self):
        live = pod('B', lambda c: c['env'].append({'name': 'PYTHONPATH', 'value': '/opt/looped/pkg:/opt/looped/meta'}))
        result, _ = self.run_arm('B', live=live)
        self.assertIn('looped', result)

    def test_any_other_difference_fails_compare(self):
        changes = {
            'tensor_parallel_size': set_flag('--tensor-parallel-size', '1'),
            'max_num_seqs': set_flag('--max-num-seqs', '4'),
            'max_model_len': set_flag('--max-model-len', '131072'),
            'speculative_config': set_flag(
                '--speculative-config', '{"method":"mtp","num_speculative_tokens":1,"index_share_for_mtp_iteration":false}'),
            'argv': set_flag('--gpu-memory-utilization', '0.90'),
            'env': lambda c: c['env'].append({'name': 'VLLM_ATTENTION_BACKEND', 'value': 'FLASHINFER'}),
        }
        _, a = self.run_arm('A')
        for field, mutate in changes.items():
            with self.subTest(field):
                b = copy.deepcopy(a)
                b.update(arm='B', expected=m.ARMS['B'], served_root='/models/' + m.ARMS['B']['dir'])
                b['identity'] = m.pod_identity(pod('B', mutate))
                code, out = self.compare([a, b])
                self.assertEqual(code, 1, out)
                self.assertIn(field, out)
        b = copy.deepcopy(a)
        b.update(arm='B', expected=m.ARMS['B'], served_root='/models/' + m.ARMS['B']['dir'])
        b['identity'] = m.pod_identity(pod('B', image_id='docker.io/vllm/vllm-openai@sha256:' + '7' * 64))
        code, out = self.compare([a, b])
        self.assertEqual(code, 1)
        self.assertIn('image_digest', out)

    def test_prefix_caching_off_fails_compare(self):
        _, a = self.run_arm('A')
        b = copy.deepcopy(a)
        b['identity'] = m.pod_identity(pod('A', drop_flag('--enable-prefix-caching', takes_value=False)))
        code, out = self.compare([a, b])
        self.assertEqual(code, 1)
        self.assertIn('prefix_caching unknown', out)

    def test_record_relabelled_as_another_arm_fails_compare(self):
        _, a = self.run_arm('A')
        b = copy.deepcopy(a)
        b['arm'] = 'B'  # still A's weights
        code, out = self.compare([a, b])
        self.assertEqual(code, 1)
        self.assertIn("is not the arm's", out)


class UnusableAcceptanceFails(Harness):
    """Finding 3: both phases need a finite, positive, monotonic spec-decode delta."""

    def assert_incomplete(self, metrics, needle):
        code, record = self.run_arm('B', metrics=metrics)
        self.assertEqual((code, record['status']), (1, 'INCOMPLETE'))
        self.assertTrue(any(needle in p for p in record['problems']), record['problems'])
        return record

    def test_missing_concurrency_metrics_fail(self):
        base = snapshot()
        self.assert_incomplete([base, base, advance(base), None, None], 'concurrent_8: spec-decode metrics missing')

    def test_unreadable_metrics_endpoint_is_missing_not_a_crash(self):
        base = snapshot()
        with mock.patch.object(m, 'get', side_effect=OSError('refused')):
            self.assertIsNone(m.metrics('http://fake'))
        self.assert_incomplete([base, None, advance(base), base, advance(base)], 'single_stream: spec-decode metrics missing')

    def test_zero_drafts_fail(self):
        base = snapshot()
        self.assert_incomplete([base] * 5, 'no drafts proposed')

    def test_null_acceptance_fails(self):
        base = snapshot()
        after = advance(base)
        after[m.SPEC[1]] = base[m.SPEC[1]]  # drafts counted but no draft tokens: acceptance_rate is null
        self.assert_incomplete([base, base, after, base, advance(base)], 'no drafts proposed')
        self.assertIn('acceptance_rate is None', m.spec_problems('x', {
            'drafts': 1, 'draft_tokens': 1, 'accepted': 0, 'acceptance_rate': None,
            'mean_accepted_per_draft': 0, 'acceptance_by_position': {'0': 0}}, 1)[0])

    def test_counter_reset_and_non_finite_fail(self):
        base = snapshot()
        self.assert_incomplete([base, advance(base), base, base, advance(base)], 'went backwards')
        nan = advance(base)
        nan[m.SPEC[2]] = float('nan')
        self.assert_incomplete([base, base, advance(base), base, nan], 'concurrent_8: non-finite')

    def test_compare_rejects_an_ok_record_with_unusable_acceptance(self):
        _, a = self.run_arm('A')
        b = copy.deepcopy(a)
        b['concurrent_8']['spec_decode'] = None
        code, out = self.compare([a, b])
        self.assertEqual(code, 1)
        self.assertIn('concurrent_8: spec-decode metrics missing', out)

    def test_pod_replaced_mid_run_fails(self):
        ident = m.pod_identity(pod('B'))
        replaced = m.pod_identity(pod('B', name='llamacpp-server-new'))
        base = snapshot()
        with mock.patch.object(m, 'live_pod', side_effect=[ident, replaced]), \
                mock.patch.object(m, 'get', return_value=json.dumps({'data': [{'root': '/models/' + m.ARMS['B']['dir'],
                                                                               'max_model_len': m.CONTEXT}]})), \
                mock.patch.object(m, 'metrics', side_effect=[base, base, advance(base), base, advance(base)]), \
                mock.patch.object(m, 'single', return_value=[response()]), \
                mock.patch.object(m, 'one_round', return_value={'aggregate_tps': 10, 'requests': [response()]}), \
                mock.patch.object(m, 'stream_chat', side_effect=response), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(m.run(self.args('B')), 1)
        self.assertIn('pod changed during the run', ' '.join(json.loads(self.out.read_text())['problems']))


class ParseMetrics(unittest.TestCase):
    def test_live_format(self):
        text = '\n'.join([
            'vllm:spec_decode_num_drafts_total{engine="0",model_name="qwen4-35b-a3b"} 1.347809e+06',
            'vllm:spec_decode_num_drafts_created{engine="0",model_name="qwen4-35b-a3b"} 1.79e+09',
            'vllm:spec_decode_num_draft_tokens_total{engine="0",model_name="qwen4-35b-a3b"} 1.347809e+06',
            'vllm:spec_decode_num_accepted_tokens_total{engine="0",model_name="qwen4-35b-a3b"} 1.016961e+06',
            'vllm:spec_decode_num_accepted_tokens_per_pos_total{engine="0",model_name="qwen4-35b-a3b",position="0"} 1.016961e+06',
            'vllm:cache_config_info{cache_dtype="auto",enable_prefix_caching="True",engine="0"} 1.0',
        ])
        s = m.parse_metrics(text)
        self.assertEqual(s[m.SPEC[0]], 1347809.0)
        self.assertEqual(s['per_pos'], {'0': 1016961.0})
        self.assertEqual(s['model_names'], ['qwen4-35b-a3b'])
        self.assertIs(s['prefix_caching'], True)
        self.assertIsNone(m.parse_metrics(text.replace('enable_prefix_caching="True"', ''))['prefix_caching'])


if __name__ == '__main__':
    unittest.main()
