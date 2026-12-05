"""Static contract for the opt-in looped Qwen4 component (#4219 B′) and its report-only preflight."""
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

APP = Path(__file__).resolve().parents[2] / 'my-apps/ai/vllm'
STOCK = APP / 'models/tech2wild-qwen4-35b-a3b-w4a16'
LOOPED = APP / 'models/tech2wild-qwen4-35b-a3b-w4a16-looped'
PREFLIGHT = APP / 'scripts/looped_preflight.py'
CONTAINER = '/spec/template/spec/containers/0'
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
    return {j['metadata']['name']: j for j in yaml.safe_load_all((APP / 'prestage-qwen4-jobs.yaml').read_text()) if j}


class LoopedComponentTests(unittest.TestCase):
    def setUp(self):
        self.plugin = json.loads((LOOPED / 'plugin-manifest.json').read_text())
        self.adapter = json.loads((LOOPED / 'adapter-manifest.json').read_text())

    def test_same_checkpoint_and_image_as_stock(self):
        self.assertEqual((LOOPED / 'manifest-patch.yaml').read_bytes(), (STOCK / 'manifest-patch.yaml').read_bytes())
        self.assertEqual(replaced(LOOPED, CONTAINER + '/image'), replaced(STOCK, CONTAINER + '/image'))

    def test_args_differ_from_stock_only_where_intended(self):
        stock, looped = replaced(STOCK, CONTAINER + '/args'), replaced(LOOPED, CONTAINER + '/args')
        spec = stock.index('--speculative-config')
        expected = stock[:spec] + stock[spec + 2:]
        names = expected.index('--served-model-name')
        expected.insert(names + 3, 'qwen4-35b-a3b-looped')
        self.assertEqual(looped, expected)
        # LiteLLM routes on the first name and the slot count (test_vllm_model_picker).
        self.assertEqual(looped[looped.index('--served-model-name') + 1], 'qwen4-35b-a3b')
        self.assertNotIn('--hf-overrides', looped)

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
        self.assertEqual((LOOPED / 'plugin-entry_points.txt').read_text(),
                         '[vllm.general_plugins]\nlooped_qwen4_exp = vllm_looped_qwen4_exp:register\n')

    def test_serving_pod_waits_for_plugin_and_adapter(self):
        waits = {c['name']: c['command'] for c in added(LOOPED, '/spec/template/spec/initContainers/-')}
        self.assertEqual({w[-1] for w in waits.values()},
                         {'/opt/prestage/looped-plugin.json', '/opt/prestage/looped-adapter.json'})

    def test_prestage_ships_the_component_files(self):
        kustomization = yaml.safe_load((APP / 'kustomization.yaml').read_text())
        files = next(g for g in kustomization['configMapGenerator'] if g['name'] == 'vllm-prestage')['files']
        rel = LOOPED.relative_to(APP)
        for entry in ('looped-plugin.json=%s/plugin-manifest.json', 'looped-adapter.json=%s/adapter-manifest.json',
                      'looped-entry_points.txt=%s/plugin-entry_points.txt', 'looped-METADATA=%s/plugin-METADATA'):
            self.assertIn(entry % rel, files)
        self.assertIn('scripts/looped_preflight.py', files)

    def test_preflight_job_matches_the_component(self):
        container = jobs()['vllm-looped-preflight']['spec']['template']['spec']['containers'][0]
        self.assertEqual(container['image'], replaced(LOOPED, CONTAINER + '/image'))
        self.assertEqual(container['args'], replaced(LOOPED, CONTAINER + '/args'))
        looped = env(replaced(LOOPED, CONTAINER + '/env'))
        job_env = env(container['env'])
        for name in [n for n in looped if n.startswith('VLLM_LOOPED_')] + ['PYTHONPATH']:
            self.assertEqual(job_env[name], looped[name], name)
        self.assertEqual(job_env['NVIDIA_VISIBLE_DEVICES'], 'void')


def load_preflight():
    spec = importlib.util.spec_from_file_location('looped_preflight', PREFLIGHT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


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
        self.ckpt = self.stage('looped-adapter.json', 'adapter-abc', {'a.safetensors': adapter_bytes, 'a.json': adapter_json})
        self.stage('looped-plugin.json', 'plugin-abc', plugin_files, package=self.pkg)
        patcher = patch.dict(os.environ, {'VLLM_LOOPED_CKPT': str(self.ckpt), 'VLLM_LOOPED_NUM_PASSES': '1'})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.module = load_preflight()
        for name, value in (('PRESTAGE', self.prestage), ('MODELS', self.models), ('PLUGIN_DIR', self.pkg),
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

    def vllm_stubs(self, registered_module):
        registry = types.SimpleNamespace(models={'Qwen4MoeForConditionalGeneration': types.SimpleNamespace(
            module_name=registered_module)})

        class Base:
            pass

        class Looped(Base):
            pass

        looped = types.SimpleNamespace(LoopedQwen4ExpForConditionalGeneration=Looped,
                                       _import_vllm_qwen4_exp_module=lambda: types.SimpleNamespace(
                                           Qwen4ExpForConditionalGeneration=Base))
        return {
            'vllm': types.SimpleNamespace(ModelRegistry=registry),
            'vllm.plugins': types.SimpleNamespace(load_general_plugins=lambda: os.environ.__setitem__(
                'VLLM_CACHE_ROOT', '/root/.cache/vllm/loop_T1_ctrl0')),
            'qwen4_preflight': types.SimpleNamespace(check_flags=lambda argv: None),
            self.module.LOOPED_MODULE: looped,
        }

    def entry_points(self, group):
        return [types.SimpleNamespace(name='looped_qwen4_exp', value='vllm_looped_qwen4_exp:register')]

    def test_all_checks_pass_on_a_good_stage(self):
        with patch.dict(sys.modules, self.vllm_stubs(self.module.LOOPED_MODULE)), \
                patch.object(self.module.importlib.metadata, 'entry_points', self.entry_points), \
                patch('sys.stdout'):
            self.assertEqual(self.module.run_checks(['/models/x']), 0)

    def test_stock_registration_and_bad_hash_are_reported_not_raised(self):
        (self.pkg / '__init__.py').write_bytes(b'tampered')
        with patch.dict(sys.modules, self.vllm_stubs('vllm.models.qwen4_exp.nvidia.model')), \
                patch.object(self.module.importlib.metadata, 'entry_points', self.entry_points), \
                patch('sys.stdout') as out:
            self.assertEqual(self.module.run_checks(['/models/x']), 1)
        printed = ''.join(c.args[0] for c in out.write.call_args_list)
        self.assertIn('FAIL looped-plugin.json __init__.py', printed)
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


if __name__ == '__main__':
    unittest.main()
