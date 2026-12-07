"""Contract for the looped Qwen4 test (#4219 B′): opt-in staging, the looped and control components, preflight and gate."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / 'my-apps/ai/vllm'
STOCK = APP / 'models/tech2wild-qwen4-35b-a3b-w4a16'
LOOPED = APP / 'models/tech2wild-qwen4-35b-a3b-w4a16-looped'
CONTROL = APP / 'models/tech2wild-qwen4-35b-a3b-w4a16-control'
STAGING = APP / 'looped-prestage'
PREFLIGHT = STAGING / 'looped_preflight.py'
GATE = ROOT / 'benchmarks/ai-realworld-load/tools/looped_quality_gate.py'
CONTAINER = '/spec/template/spec/containers/0'
TEST_LENGTH = '131072'
# Plugin README at the pinned commit: compile mode 0 with whole-model decode CUDA graphs; looped arm only.
MODE_0 = ['--compilation-config', '{"mode": 0, "cudagraph_mode": "FULL_DECODE_ONLY"}']
# Upstream pins verified against GitHub and the Hugging Face API; change only with a re-verified pin.
PLUGIN_REVISION = '4345f54100f73733b89874a7d5e58fc77f777e22'
ADAPTER_REVISION = '7b08957d6bf36562a825e3c248285c37f6c361b6'
PLUGIN_SHA256 = {
    '__init__.py': 'b958466f338f50a778ad239593bc8fe2690bb51f69bb2a2743d13b8b286662e6',
    'layers.py': '1dde79d18a9018f8eda436bba7e22cc1f7ce61f13f4f5b5d1429ee3c332087bc',
    'modeling_looped_qwen4_exp.py': 'cbeba0f771d338b92f3884373731e8693aa2a25290107bb56c309c492217cb7b',
}
ADAPTER_SHA256 = {
    'ckpt_best_alesha_v3.safetensors': 'cd1328a223cf9e8b30da5f44c8b051d909de5a1e7e6abf6f1cc3fb963c968494',
    'ckpt_best_alesha_v3.json': 'c5c8f6f8e7a11d5189907bad32c18eab99f6aa59c918f5f86c9235837a5f1d1f',
}


def ops(component_dir):
    component = yaml.safe_load((component_dir / 'kustomization.yaml').read_text())
    patch_ = next(p for p in component['patches'] if p.get('target', {}).get('kind') == 'Deployment')
    return yaml.safe_load(patch_['patch'])


def replaced(component_dir, path):
    return next(op['value'] for op in ops(component_dir) if op['op'] == 'replace' and op['path'] == path)


def added(component_dir, path):
    return [op['value'] for op in ops(component_dir) if op['op'] == 'add' and op['path'] == path]


def env(items):
    return {e['name']: e['value'] for e in items}


def jobs():
    return {j['metadata']['name']: j for j in yaml.safe_load_all((STAGING / 'jobs.yaml').read_text()) if j}


def stock_at_test_length():
    # Stock args with MTP removed and the #4219 test length: the shared base of the control and looped arms.
    args = list(replaced(STOCK, CONTAINER + '/args'))
    spec = args.index('--speculative-config')
    del args[spec:spec + 2]
    args[args.index('--max-model-len') + 1] = TEST_LENGTH
    return args


def with_extra_name(args, name):
    args = list(args)
    args.insert(args.index('--served-model-name') + 3, name)
    return args


class OptInStagingTests(unittest.TestCase):
    """Codex P1: the looped staging must never be able to fail or hold back the stock sync."""

    def setUp(self):
        self.kustomization = yaml.safe_load((APP / 'kustomization.yaml').read_text())
        self.text = (APP / 'kustomization.yaml').read_text()

    def test_staging_is_an_opt_in_component_in_the_picker(self):
        self.assertRegex(self.text, r'(?m)^  (# )?- looped-prestage ')
        self.assertEqual(yaml.safe_load((STAGING / 'kustomization.yaml').read_text())['kind'], 'Component')

    def test_looped_model_needs_the_staging_component(self):
        # The looped pod mounts vllm-looped, which only looped-prestage generates.
        if 'models/' + LOOPED.name in self.kustomization['components']:
            self.assertIn('looped-prestage', self.kustomization['components'])
        self.assertEqual(self.kustomization['components'][0][:7], 'models/')  # test_ai_observability reads [0]

    def test_stock_prestage_and_hooks_carry_nothing_looped(self):
        stock = next(g for g in self.kustomization['configMapGenerator'] if g['name'] == 'vllm-prestage')
        self.assertFalse([f for f in stock['files'] if 'looped' in f])
        self.assertNotIn('looped', (APP / 'prestage' / 'jobs.yaml').read_text())

    def test_staging_jobs_are_sync_hooks_after_the_server(self):
        # Root CLAUDE.md: every Job is a Sync hook with BeforeHookCreation; never Replace/Force (argo-cd #24005).
        server_wave = int(yaml.safe_load((APP / 'server' / 'deployment.yaml').read_text())['metadata']['annotations']
                          ['argocd.argoproj.io/sync-wave'])
        all_jobs = jobs()
        self.assertEqual(set(all_jobs), {'vllm-looped-download', 'vllm-looped-sync', 'vllm-looped-preflight'})
        for name, job in all_jobs.items():
            with self.subTest(name):
                notes = job['metadata']['annotations']
                self.assertEqual(notes['argocd.argoproj.io/hook'], 'Sync')
                self.assertEqual(notes['argocd.argoproj.io/hook-delete-policy'], 'BeforeHookCreation')
                self.assertEqual(int(notes['argocd.argoproj.io/sync-wave']), 10)
                self.assertGreater(10, server_wave)
                self.assertNotIn('argocd.argoproj.io/sync-options', notes)
                self.assertNotRegex(json.dumps(job), r'Force=true|Replace=true')
                self.assertIn('activeDeadlineSeconds', job['spec'])

    def test_copy_waits_for_the_download_marker(self):
        spec = jobs()['vllm-looped-sync']['spec']['template']['spec']
        waits = [c['command'] for c in spec['initContainers'] if c['name'].startswith('wait-')]
        self.assertEqual(sorted(w[w.index('--manifest') + 1] for w in waits),
                         ['/opt/looped-prestage/adapter.json', '/opt/looped-prestage/plugin.json'])
        for w in waits:
            self.assertEqual(w[2], 'wait')
            self.assertEqual(w[w.index('--target') + 1], '/src')

    def test_staging_never_touches_a_gpu(self):
        for name, job in jobs().items():
            spec = job['spec']['template']['spec']
            with self.subTest(name):
                self.assertNotIn('runtimeClassName', spec)
                for c in spec.get('initContainers', []) + spec['containers']:
                    self.assertNotIn('nvidia.com/gpu', json.dumps(c.get('resources', {})))


class LoopedComponentTests(unittest.TestCase):
    def setUp(self):
        self.plugin = json.loads((STAGING / 'plugin-manifest.json').read_text())
        self.adapter = json.loads((STAGING / 'adapter-manifest.json').read_text())

    def test_same_checkpoint_and_image_as_stock(self):
        for component in (LOOPED, CONTROL):
            with self.subTest(component.name):
                self.assertEqual((component / 'manifest-patch.yaml').read_bytes(),
                                 (STOCK / 'manifest-patch.yaml').read_bytes())
                self.assertEqual(replaced(component, CONTAINER + '/image'), replaced(STOCK, CONTAINER + '/image'))

    def test_prod_stays_at_262144_with_mtp(self):
        args = replaced(STOCK, CONTAINER + '/args')
        self.assertEqual(args[args.index('--max-model-len') + 1], '262144')
        self.assertIn('--speculative-config', args)

    def test_looped_and_control_differ_from_stock_only_where_intended(self):
        # Codex P2: both arms and the stock control run at 131072 with no MTP; prod is untouched.
        base = stock_at_test_length()
        self.assertEqual(replaced(LOOPED, CONTAINER + '/args'), with_extra_name(base, 'qwen4-35b-a3b-looped') + MODE_0)
        self.assertEqual(replaced(CONTROL, CONTAINER + '/args'), with_extra_name(base, 'qwen4-35b-a3b-control'))
        for component in (LOOPED, CONTROL):
            args = replaced(component, CONTAINER + '/args')
            # LiteLLM routes on the first name and the slot count (test_vllm_model_picker).
            self.assertEqual(args[args.index('--served-model-name') + 1], 'qwen4-35b-a3b')
            self.assertNotIn('--hf-overrides', args)

    def test_control_is_stock_minus_mtp(self):
        self.assertEqual(replaced(CONTROL, CONTAINER + '/env'), replaced(STOCK, CONTAINER + '/env'))
        self.assertFalse(added(CONTROL, CONTAINER + '/volumeMounts/-'))

    def test_env_is_stock_plus_the_plugin(self):
        stock, looped = env(replaced(STOCK, CONTAINER + '/env')), env(replaced(LOOPED, CONTAINER + '/env'))
        self.assertEqual({k: v for k, v in looped.items() if k in stock}, stock)
        ckpt = next(f['name'] for f in self.adapter['files'] if f['name'].endswith('.safetensors'))
        self.assertEqual({k: v for k, v in looped.items() if k not in stock}, {
            'PYTHONPATH': '/opt/looped/pkg:/opt/looped/meta',
            'VLLM_LOOPED_CKPT': f'/models/{self.adapter["directory"]}/{ckpt}',
            'VLLM_LOOPED_NUM_PASSES': '1',
            'VLLM_LOOPED_CD_OMEGA': '0.0',
            'VLLM_LOOPED_OVERRIDE_DEFAULT_ARCH': '1',
        })

    def test_pins(self):
        for spec, revision, hashes in ((self.plugin, PLUGIN_REVISION, PLUGIN_SHA256),
                                       (self.adapter, ADAPTER_REVISION, ADAPTER_SHA256)):
            with self.subTest(spec['repo']):
                self.assertEqual(spec['revision'], revision)
                self.assertTrue(spec['directory'].endswith(revision[:12]))
                self.assertEqual({f['name']: f['sha256'] for f in spec['files']}, hashes)
        self.assertEqual(self.plugin['source_url'], 'https://raw.githubusercontent.com/jasontitus/loopedqwen-next/'
                         f'{PLUGIN_REVISION}/vllm_looped_qwen4_exp')
        self.assertNotIn('source_url', self.adapter)

    def test_plugin_is_mounted_as_its_package_with_an_entry_point(self):
        mounts = added(LOOPED, CONTAINER + '/volumeMounts/-')
        package = next(m for m in mounts if m['mountPath'] == '/opt/looped/pkg/vllm_looped_qwen4_exp')
        self.assertEqual(package['subPath'], 'vllm/' + self.plugin['directory'])
        self.assertTrue(package['readOnly'])
        self.assertIn('/opt/looped/meta/loopedqwen_next-0.1.0.dist-info', [m['mountPath'] for m in mounts])
        self.assertEqual((STAGING / 'entry_points.txt').read_text(),
                         '[vllm.general_plugins]\nlooped_qwen4_exp = vllm_looped_qwen4_exp:register\n')

    def test_serving_pod_waits_for_plugin_and_adapter(self):
        waits = {c['name']: c['command'] for c in added(LOOPED, '/spec/template/spec/initContainers/-')}
        self.assertEqual({w[-1] for w in waits.values()},
                         {'/opt/looped-prestage/plugin.json', '/opt/looped-prestage/adapter.json'})
        volumes = added(LOOPED, '/spec/template/spec/volumes/-')
        self.assertEqual({v['configMap']['name'] for v in volumes}, {'vllm-looped'})

    def test_staging_configmap_ships_the_files(self):
        generator = yaml.safe_load((STAGING / 'kustomization.yaml').read_text())['configMapGenerator'][0]
        self.assertEqual(generator['name'], 'vllm-looped')
        self.assertEqual(sorted(generator['files']), sorted([
            'plugin.json=plugin-manifest.json', 'adapter.json=adapter-manifest.json', 'entry_points.txt',
            'METADATA', 'looped_stage.py', 'looped_preflight.py']))

    def test_preflight_job_matches_the_component(self):
        container = jobs()['vllm-looped-preflight']['spec']['template']['spec']['containers'][0]
        self.assertEqual(container['image'], replaced(LOOPED, CONTAINER + '/image'))
        self.assertEqual(container['args'], replaced(LOOPED, CONTAINER + '/args'))
        looped = env(replaced(LOOPED, CONTAINER + '/env'))
        job_env = env(container['env'])
        for name in [n for n in looped if n.startswith('VLLM_LOOPED_')] + ['PYTHONPATH']:
            self.assertEqual(job_env[name], looped[name], name)
        self.assertEqual(job_env['NVIDIA_VISIBLE_DEVICES'], 'void')


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class StageScriptTests(unittest.TestCase):
    def setUp(self):
        with patch.dict(os.environ, {'MODEL_CACHE_DIR': str(APP / 'scripts')}):
            self.stage = load(STAGING / 'looped_stage.py', 'looped_stage')
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.manifest = Path(self.tmp.name) / 'm.json'
        argv = patch.object(sys, 'argv', ['looped_stage.py'])
        argv.start()
        self.addCleanup(argv.stop)

    def write(self, **extra):
        self.manifest.write_text(json.dumps({'repo': 'o/r', 'revision': 'a' * 40, 'directory': 'r-aaa', 'files': [],
                                             **extra}))
        return str(self.manifest)

    def test_hugging_face_manifests_use_model_cache(self):
        with patch.object(self.stage.model_cache, 'main') as main:
            self.stage.main(['download', '--manifest', self.write(), '--target', '/x'])
        main.assert_called_once()

    def test_a_pinned_source_url_is_passed_to_download(self):
        url = 'https://raw.githubusercontent.com/o/r/' + 'a' * 40 + '/pkg'
        with patch.object(self.stage.model_cache.ModelCache, 'download') as download:
            self.stage.main(['download', '--manifest', self.write(source_url=url), '--target', '/x'])
        download.assert_called_once_with('/x', url)

    def test_an_unpinned_source_url_is_refused(self):
        for url in ('https://raw.githubusercontent.com/o/r/main/pkg', 'http://example/' + 'a' * 40):
            with self.subTest(url), self.assertRaises(ValueError):
                self.stage.main(['download', '--manifest', self.write(source_url=url)])

    def test_sync_and_wait_go_to_model_cache(self):
        for action in ('sync', 'wait'):
            with self.subTest(action), patch.object(self.stage.model_cache, 'main') as main:
                self.stage.main([action, '--manifest', self.write(source_url='https://x/' + 'a' * 40)])
            main.assert_called_once()

    def test_run_reports_failures_and_exits_zero(self):
        # A Sync hook: a failed download or verify must not fail the sync.
        for error in (ValueError('checksum mismatch'), TimeoutError('not staged'), OSError('network')):
            with self.subTest(repr(error)), patch.object(self.stage, 'main', side_effect=error), \
                    patch('sys.stdout') as out:
                self.assertEqual(self.stage.run(['download', '--manifest', self.write()]), 0)
            self.assertIn('FAIL looped staging', ''.join(c.args[0] for c in out.write.call_args_list))


def load_preflight():
    return load(PREFLIGHT, 'looped_preflight')


class LoopedPreflightTests(unittest.TestCase):
    """The preflight reports, it never fails the hook."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.prestage, self.models, self.pkg = root / 'prestage', root / 'models', root / 'pkg'
        for d in (self.prestage, self.models, self.pkg):
            d.mkdir()
        # A tiny stand-in plugin and adapter with real hashes, staged like model_cache does.
        plugin_files = {'__init__.py': b'def register():\n    pass\n'}
        adapter_bytes = b'not really safetensors'
        adapter_json = json.dumps({'sha256': hashlib.sha256(adapter_bytes).hexdigest(), 'loop_config': {
            'core_start': 12, 'core_end': 28, 'delta_rms_match': True}}).encode()
        self.ckpt = self.stage('adapter.json', 'adapter-abc', {'a.safetensors': adapter_bytes, 'a.json': adapter_json})
        self.stage('plugin.json', 'plugin-abc', plugin_files, package=self.pkg)
        patcher = patch.dict(os.environ, {'VLLM_LOOPED_CKPT': str(self.ckpt), 'VLLM_LOOPED_NUM_PASSES': '1'})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.module = load_preflight()
        for name, value in (('LOOPED', self.prestage), ('MODELS', self.models), ('PLUGIN_DIR', self.pkg),
                            ('WAIT_S', 0)):
            setattr(self.module, name, value)

    def stage(self, manifest_name, directory, files, package=None):
        spec = {'repo': 'x/y', 'revision': 'abc', 'directory': directory, 'files': [
            {'name': n, 'size': len(b), 'sha256': hashlib.sha256(b).hexdigest()} for n, b in files.items()]}
        raw = json.dumps(spec).encode()
        (self.prestage / manifest_name).write_bytes(raw)
        target = self.models / directory
        target.mkdir()
        for n, b in files.items():
            (target / n).write_bytes(b)
            if package:
                (package / n).write_bytes(b)
        (target / '.verified-manifest').write_text(hashlib.sha256(raw).hexdigest() + '\n')
        return target / next(n for n in files if n.endswith('.safetensors')) if not package else None

    def vllm_stubs(self, registered_module, stock=('vllm.models.qwen4_exp', 'Qwen4ExpForConditionalGeneration'),
                   looped_base=None):
        arch = 'Qwen4MoeForConditionalGeneration'
        registry = types.SimpleNamespace(models={arch: types.SimpleNamespace(module_name=stock[0], class_name=stock[1])})
        plugins = types.SimpleNamespace(plugins_loaded=False)

        def load_general_plugins():
            # Like the real plugin: take over the arch name and move the compile cache.
            plugins.plugins_loaded = True
            registry.models[arch] = types.SimpleNamespace(module_name=registered_module, class_name='Looped')
            os.environ['VLLM_CACHE_ROOT'] = '/root/.cache/vllm/loop_T1_ctrl0'
        plugins.load_general_plugins = load_general_plugins

        class Base:
            pass

        class Looped(looped_base or Base):
            pass

        return {
            'vllm': types.SimpleNamespace(ModelRegistry=registry, plugins=plugins),
            'vllm.plugins': plugins,
            'vllm.models.qwen4_exp': types.SimpleNamespace(Qwen4ExpForConditionalGeneration=Base),
            'qwen4_preflight': types.SimpleNamespace(check_flags=lambda argv: load_general_plugins()),
            self.module.LOOPED_MODULE: types.SimpleNamespace(LoopedQwen4ExpForConditionalGeneration=Looped),
        }

    def entry_points(self, group):
        return [types.SimpleNamespace(name='looped_qwen4_exp', value='vllm_looped_qwen4_exp:register')]

    def checks(self, stubs):
        with patch.dict(sys.modules, stubs), \
                patch.object(self.module.importlib.metadata, 'entry_points', self.entry_points), \
                patch('sys.stdout') as out:
            code = self.module.run_checks(['/models/x'])
        return code, ''.join(c.args[0] for c in out.write.call_args_list)

    def test_all_checks_pass_on_a_good_stage(self):
        code, printed = self.checks(self.vllm_stubs(self.module.LOOPED_MODULE))
        self.assertEqual(code, 0, printed)
        self.assertIn('PASS stock Qwen4MoeForConditionalGeneration maps to vllm.models.qwen4_exp', printed)
        self.assertIn('PASS looped class subclasses the stock class', printed)

    def test_stock_mapping_is_read_before_plugins_load(self):
        # check_flags loads plugins, so reading the registry after it would only ever see the looped class.
        _, printed = self.checks(self.vllm_stubs(self.module.LOOPED_MODULE))
        self.assertNotIn('FAIL stock', printed)
        self.assertIn('PASS stock Qwen4MoeForConditionalGeneration read before plugins load', printed)

    def test_wrong_stock_mapping_or_base_is_a_fail_line(self):
        code, printed = self.checks(self.vllm_stubs(self.module.LOOPED_MODULE,
                                                    stock=('vllm.model_executor.models.other', 'Other')))
        self.assertEqual(code, 1)
        self.assertIn('FAIL stock Qwen4MoeForConditionalGeneration maps to vllm.models.qwen4_exp', printed)
        code, printed = self.checks(self.vllm_stubs(self.module.LOOPED_MODULE, looped_base=type('Unrelated', (), {})))
        self.assertEqual(code, 1)
        self.assertIn('FAIL looped class subclasses the stock class', printed)

    def test_stock_registration_and_bad_hash_are_reported_not_raised(self):
        (self.pkg / '__init__.py').write_bytes(b'tampered')
        code, printed = self.checks(self.vllm_stubs('vllm.models.qwen4_exp'))
        self.assertEqual(code, 1)
        self.assertIn('FAIL plugin.json __init__.py', printed)
        self.assertIn('FAIL Qwen4MoeForConditionalGeneration maps to the looped class', printed)

    def test_main_exits_zero_when_the_check_fails_crashes_or_hangs(self):
        outcomes = (subprocess.CompletedProcess([], 1), subprocess.CompletedProcess([], -11),
                    subprocess.TimeoutExpired('x', 1), OSError('no python'))
        for outcome in outcomes:
            with self.subTest(repr(outcome)):
                kwargs = {'side_effect': outcome} if isinstance(outcome, BaseException) else {'return_value': outcome}
                with patch.object(self.module.subprocess, 'run', **kwargs), patch('sys.stdout'):
                    self.assertEqual(self.module.main(['/models/x']), 0)

    def test_main_does_not_wait_forever_for_staging(self):
        (self.models / 'plugin-abc' / '.verified-manifest').unlink()
        with patch.object(self.module.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0)) as run, \
                patch('sys.stdout'):
            self.assertEqual(self.module.main(['/models/x']), 0)
        self.assertEqual(run.call_args.args[0][2], '--check')


FROM_ARM = object()


def gate_file(kind, arm, rows, length=131072, build=None, passes=FROM_ARM):
    # Defaults to the identity the arm label requires: stock is the control build, tN is looped at N passes.
    if build is None:
        build = 'control' if arm == 'stock' else 'looped'
    if passes is FROM_ARM:
        passes = int(arm[1:]) if arm.startswith('t') else None
    return {'meta': {'kind': kind, 'arm': arm, 'build': build, 'max_model_len': length, 'passes': passes},
            'rows': rows}


def served_as(*extra, length=131072):
    return [{'id': n, 'root': '/m', 'max_model_len': length} for n in ('qwen4-35b-a3b',) + extra]


def pod(passes, ready=True, terminating=False, name='vllm-server-a'):
    env = [{'name': 'VLLM_LOOPED_NUM_PASSES', 'value': str(passes)}] if passes is not None else []
    meta = {'name': name, **({'deletionTimestamp': '2026-12-05T10:00:00Z'} if terminating else {})}
    return {'metadata': meta, 'spec': {'containers': [{'env': env}]},
            'status': {'conditions': [{'type': 'Ready', 'status': 'True' if ready else 'False'}]}}


def kubectl(*pods, rc=0, stderr=''):
    # A fake `kubectl get pods -o json`; an exception class means kubectl could not run at all.
    if isinstance(rc, type):
        return {'side_effect': rc('kubectl')}
    out = json.dumps({'items': list(pods)}) if rc == 0 else ''
    return {'return_value': subprocess.CompletedProcess([], rc, stdout=out, stderr=stderr)}


def prow(id_, effort, content='```python\nx = 1\n```', reasoning='', finish='stop', error=None):
    return {'id': id_, 'effort': effort, 'content': content, 'reasoning': reasoning, 'finish_reason': finish,
            'error': error}


def rrow(id_, seed, ok, finish='stop', error=None):
    return {'id': id_, 'seed': seed, 'pass': ok, 'finish_reason': finish, 'error': error, 'content': 'x'}


class QualityGateTests(unittest.TestCase):
    """Codex P2: errors, gaps, empty answers and unfinished streams are INCOMPLETE, never a pass."""

    def setUp(self):
        self.gate = load(GATE, 'looped_quality_gate')
        self.good = [prow('a', 'none'), prow('a', 'high', reasoning='think')]

    def verdict(self, left, right, kind='parity'):
        return self.gate.compare(gate_file(kind, 'stock', left, build='control'), gate_file(kind, 't1', right))[0]

    def test_identical_finished_answers_pass(self):
        self.assertEqual(self.verdict(self.good, [dict(r) for r in self.good]), 'PASS')

    def test_a_different_answer_fails(self):
        other = [prow('a', 'none', content='```python\nx = 2\n```'), self.good[1]]
        self.assertEqual(self.verdict(self.good, other), 'FAIL')

    def test_broken_rows_are_incomplete_even_when_both_sides_match(self):
        cases = {
            'both HTTP 500': prow('a', 'none', content='', finish=None, error='HTTPError: HTTP Error 500'),
            'error with text': prow('a', 'none', error='URLError: reset'),
            'empty content': prow('a', 'none', content='  '),
            'no finish': prow('a', 'none', finish=None),
            'abort': prow('a', 'none', finish='abort'),
        }
        for name, bad in cases.items():
            with self.subTest(name):
                rows = [bad, self.good[1]]
                self.assertEqual(self.verdict(rows, [dict(r) for r in rows]), 'INCOMPLETE')

    def test_missing_results_are_incomplete(self):
        self.assertEqual(self.verdict(self.good, self.good[:1]), 'INCOMPLETE')
        self.assertEqual(self.verdict(self.good[:1], self.good), 'INCOMPLETE')
        self.assertEqual(self.verdict([], []), 'INCOMPLETE')

    def test_cap_truncated_answers_still_compare(self):
        rows = [prow('a', 'none', finish='length'), self.good[1]]
        self.assertEqual(self.verdict(rows, [dict(r) for r in rows]), 'PASS')

    def test_unequal_context_length_is_incomplete(self):
        result = self.gate.compare(gate_file('parity', 'stock', self.good, length=262144),
                                   gate_file('parity', 't1', self.good))
        self.assertEqual(result[0], 'INCOMPLETE')
        self.assertIn('max-model-len', result[1])

    def test_run_needs_every_pair_finished(self):
        left = [rrow('a', s, True) for s in (1, 2, 3)]
        gain = [rrow('a', 1, True), rrow('a', 2, True), rrow('a', 3, True)]
        left_fail = [rrow('a', 1, False), rrow('a', 2, True), rrow('a', 3, True)]
        self.assertEqual(self.verdict(left_fail, gain, 'run'), 'PASS')
        self.assertEqual(self.verdict(left, gain, 'run'), 'FAIL')
        self.assertEqual(self.verdict(left, gain[:2], 'run'), 'INCOMPLETE')
        errored = gain[:2] + [rrow('a', 3, False, finish=None, error='HTTPError 500')]
        self.assertEqual(self.verdict(left_fail, errored, 'run'), 'INCOMPLETE')
        # A cap-truncated answer is a real, failed result: it counts, it is not INCOMPLETE.
        capped = gain[:2] + [rrow('a', 3, False, finish='length')]
        self.assertEqual(self.verdict(left, capped, 'run'), 'FAIL')

    def test_compare_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = {}
            for name, data in (('ok', gate_file('parity', 'stock', self.good)), ('ok1', gate_file('parity', 't1', self.good)),
                               ('bad', gate_file('parity', 't1', [prow('a', 'none', error='500'), self.good[1]]))):
                paths[name] = Path(tmp) / f'{name}.json'
                paths[name].write_text(json.dumps(data))
            with patch('sys.stdout'):
                self.assertEqual(self.gate.main(['compare', str(paths['ok']), str(paths['ok1'])]), 0)
                self.assertEqual(self.gate.main(['compare', str(paths['ok']), str(paths['bad'])]), 2)

    def args(self, arm, expect_passes=None):
        return types.SimpleNamespace(base_url='http://x/v1', api_key='k', expect_max_model_len=131072, arm=arm,
                                     expect_passes=expect_passes, namespace='vllm')

    def check(self, arm, models, cluster=None, expect_passes=None):
        # cluster: the fake kubectl result; default is kubectl missing (UNAVAILABLE).
        cluster = cluster or kubectl(rc=FileNotFoundError)
        with patch.object(self.gate, 'served', return_value=models), \
                patch.object(self.gate.subprocess, 'run', **cluster), patch('sys.stderr'):
            args = self.args(arm, expect_passes)
            return self.gate.check_server(args), args

    def refused(self, *a, **kw):
        with self.assertRaises(SystemExit) as caught:
            self.check(*a, **kw)
        self.assertEqual(caught.exception.code, 2)  # INCOMPLETE

    def test_server_at_another_length_is_refused(self):
        self.refused('stock', served_as(length=262144))
        identity, _ = self.check('stock', served_as('qwen4-35b-a3b-control'))
        self.assertEqual(self.gate.build(identity), 'control')

    def test_recording_refuses_the_wrong_build(self):
        # A control server labelled t1, a looped server labelled stock, prod, or a free-form label.
        cases = [('t1', served_as('qwen4-35b-a3b-control')), ('stock', served_as('qwen4-35b-a3b-looped')),
                 ('stock', served_as()), ('t1', served_as()), ('control', served_as('qwen4-35b-a3b-control'))]
        for arm, models in cases:
            with self.subTest(arm=arm, models=[m['id'] for m in models]):
                self.refused(arm, models, expect_passes=1)

    def test_kubectl_unavailable_allows_expect_passes(self):
        looped = served_as('qwen4-35b-a3b-looped')
        for name, cluster in (('missing', kubectl(rc=FileNotFoundError)),
                              ('timeout', {'side_effect': subprocess.TimeoutExpired('kubectl', 30)}),
                              ('auth error', kubectl(rc=1, stderr='error: You must be logged in to the server')),
                              ('API down', kubectl(rc=1, stderr='Unable to connect to the server'))):
            with self.subTest(name):
                self.refused('t1', looped, cluster)  # no --expect-passes
                self.refused('t3', looped, cluster, expect_passes=1)
                _, args = self.check('t3', looped, cluster, expect_passes=3)
                self.assertEqual((args.passes, args.passes_source), (3, '--expect-passes'))

    def test_one_ready_pod_is_the_source_of_truth(self):
        looped = served_as('qwen4-35b-a3b-looped')
        cluster = kubectl(pod(3))
        _, args = self.check('t3', looped, cluster)
        self.assertEqual((args.passes, args.passes_source), (3, 'kubectl pod env'))
        _, args = self.check('t3', looped, cluster, expect_passes=3)
        self.assertEqual(args.passes_source, 'kubectl pod env')
        self.refused('t1', looped, cluster)  # pod says 3
        self.refused('t3', looped, cluster, expect_passes=1)  # operator and pod disagree
        with patch.object(self.gate.subprocess, 'run', **cluster) as run:
            self.gate.pod_passes('vllm')
        self.assertEqual(run.call_args.args[0][:5], ['kubectl', '-n', 'vllm', 'get', 'pods'])

    def test_ambiguous_or_invalid_live_state_cannot_be_overridden(self):
        # Codex re-review 2: --expect-passes must never paper over what kubectl can see.
        looped = served_as('qwen4-35b-a3b-looped')
        cases = {
            'two Ready pods, 1 and 3 passes': kubectl(pod(1, name='a'), pod(3, name='b')),
            'two Ready pods, same count': kubectl(pod(1, name='a'), pod(1, name='b')),
            'terminating pod plus a Ready one': kubectl(pod(1, terminating=True, name='old'), pod(1, name='new')),
            'only pod is terminating': kubectl(pod(1, terminating=True)),
            'pod not Ready': kubectl(pod(1, ready=False)),
            'no pods': kubectl(),
            'env missing on a looped arm': kubectl(pod(None)),
            'env not an integer': kubectl(pod('three')),
            'env zero': kubectl(pod(0)),
        }
        for name, cluster in cases.items():
            with self.subTest(name):
                with patch.object(self.gate.subprocess, 'run', **cluster):
                    self.assertEqual(self.gate.pod_passes('vllm')[0], self.gate.AMBIGUOUS)
                self.refused('t1', looped, cluster)
                self.refused('t1', looped, cluster, expect_passes=1)
                self.refused('t3', looped, cluster, expect_passes=3)

    def test_stock_arm_does_not_need_the_pod(self):
        _, args = self.check('stock', served_as('qwen4-35b-a3b-control'), kubectl(pod(None), pod(None, name='b')))
        self.assertEqual((args.passes, args.passes_source), (None, None))

    def test_compare_refuses_a_control_labelled_t1(self):
        # The exact Codex case: two control runs, one labelled t1, would otherwise PASS.
        fake = gate_file('parity', 't1', self.good, build='control', passes=None)
        verdict, report = self.gate.compare(gate_file('parity', 'stock', self.good), fake)
        self.assertEqual(verdict, 'INCOMPLETE')
        self.assertIn('needs the looped build', report)

    def test_compare_refuses_missing_or_wrong_identity(self):
        rows = [rrow('a', s, True) for s in (1, 2, 3)]
        t1, t3 = gate_file('run', 't1', rows), gate_file('run', 't3', rows)
        self.assertEqual(self.gate.compare(t1, t3)[0], 'FAIL')
        bad = {
            'no passes': gate_file('run', 't3', rows, passes=None),
            'old file without passes': {'meta': {k: v for k, v in t3['meta'].items() if k != 'passes'}, 'rows': rows},
            't3 recorded at 1 pass': gate_file('run', 't3', rows, passes=1),
            'no build': gate_file('run', 't3', rows, build=''),
            'unknown arm': gate_file('run', 'x', rows),
            'same arm twice': gate_file('run', 't1', rows),
        }
        for name, other in bad.items():
            with self.subTest(name):
                self.assertEqual(self.gate.compare(t1, other)[0], 'INCOMPLETE')


if __name__ == '__main__':
    unittest.main()
