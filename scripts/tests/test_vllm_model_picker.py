"""Static contract for the vLLM model picker and the parked Inkling prestage hooks."""
import json
from pathlib import Path
import re
import unittest

import yaml

APP = Path(__file__).resolve().parents[2] / 'my-apps/ai/vllm'
INKLING = APP / 'models/thinkingmachines-inkling-2-mini'
PLACEHOLDER = '/models/SET-BY-MODEL-COMPONENT'


def load_all(path):
    return [d for d in yaml.safe_load_all(path.read_text()) if d]


def deployment_ops(component_dir):
    component = yaml.safe_load((component_dir / 'kustomization.yaml').read_text())
    for patch in component.get('patches', []):
        if patch.get('target', {}).get('kind') == 'Deployment':
            return yaml.safe_load(patch['patch'])
    raise AssertionError(f'{component_dir.name} has no Deployment patch')


class ModelPickerTests(unittest.TestCase):
    def setUp(self):
        self.kustomization = yaml.safe_load((APP / 'kustomization.yaml').read_text())
        self.generators = {g['name']: g for g in self.kustomization['configMapGenerator']}

    def test_exactly_one_model_is_active(self):
        active = self.kustomization['components']
        self.assertEqual(len(active), 1, active)
        listed = re.findall(r'^\s*(?:#\s*)?- models/(\S+)', (APP / 'kustomization.yaml').read_text(), re.M)
        folders = {p.name for p in (APP / 'models').iterdir() if p.is_dir()}
        self.assertEqual(sorted(listed), sorted(folders))

    def test_every_component_tests_the_model_placeholder_first(self):
        for component_dir in sorted(p for p in (APP / 'models').iterdir() if p.is_dir()):
            with self.subTest(component_dir.name):
                first = deployment_ops(component_dir)[0]
                self.assertEqual(first, {'op': 'test', 'path': '/spec/template/spec/containers/0/args/0',
                                         'value': PLACEHOLDER})

    def test_vllm_scripts_holds_only_model_cache(self):
        # Any file added here renames the ConfigMap and restarts the serving pod.
        self.assertEqual(self.generators['vllm-scripts']['files'], ['scripts/model_cache.py'])


class InklingPrestageTests(unittest.TestCase):
    def setUp(self):
        self.ops = {(op['op'], op['path']): op.get('value') for op in deployment_ops(INKLING)}
        self.jobs = {j['metadata']['name']: j for j in load_all(APP / 'prestage-inkling-jobs.yaml')}
        self.manifest = json.loads((INKLING / 'model-manifest.json').read_text())
        kustomization = yaml.safe_load((APP / 'kustomization.yaml').read_text())
        self.prestage = next(g for g in kustomization['configMapGenerator'] if g['name'] == 'vllm-prestage')

    def test_prestage_ships_the_component_manifest_byte_for_byte(self):
        self.assertIn('inkling-2-mini.json=models/thinkingmachines-inkling-2-mini/model-manifest.json',
                      self.prestage['files'])
        component = yaml.safe_load((INKLING / 'kustomization.yaml').read_text())
        self.assertEqual(component['configMapGenerator'],
                         [{'name': 'vllm-scripts', 'behavior': 'merge', 'files': ['model-manifest.json']}])

    def test_manifest_is_flat_pinned_and_matches_the_served_path(self):
        self.assertRegex(self.manifest['revision'], r'^[0-9a-f]{40}$')
        self.assertTrue(self.manifest['directory'].endswith(self.manifest['revision'][:12]))
        for f in self.manifest['files']:
            self.assertNotIn('/', f['name'])
            self.assertRegex(f['sha256'], r'^[0-9a-f]{64}$')
        args = self.ops[('replace', '/spec/template/spec/containers/0/args')]
        self.assertEqual(args[0], '/models/' + self.manifest['directory'])

    def test_preflight_runs_the_component_image_and_flags(self):
        container = self.jobs['vllm-inkling-preflight']['spec']['template']['spec']['containers'][0]
        self.assertEqual(container['image'], self.ops[('replace', '/spec/template/spec/containers/0/image')])
        self.assertEqual(container['args'], self.ops[('replace', '/spec/template/spec/containers/0/args')])
        self.assertIn('@sha256:', container['image'])

    def test_hooks_never_touch_a_gpu(self):
        for name, job in self.jobs.items():
            with self.subTest(name):
                notes = job['metadata']['annotations']
                self.assertEqual(notes['argocd.argoproj.io/hook'], 'Sync')
                self.assertEqual(notes['argocd.argoproj.io/hook-delete-policy'], 'BeforeHookCreation')
                spec = job['spec']['template']['spec']
                self.assertNotIn('runtimeClassName', spec)
                for c in spec['containers'] + spec.get('initContainers', []):
                    self.assertNotIn('nvidia.com/gpu', json.dumps(c.get('resources', {})))

    def test_hooks_read_the_prestage_manifest(self):
        for name, job in self.jobs.items():
            spec = job['spec']['template']['spec']
            for c in spec.get('initContainers', []) + spec['containers']:
                if 'model_cache.py' in ' '.join(c.get('command', [])):
                    with self.subTest(f'{name}/{c["name"]}'):
                        self.assertIn('/opt/prestage/inkling-2-mini.json', c['command'])

    def test_hooks_mount_nothing_from_a_later_wave(self):
        # #3948: a wave -1 hook mounting a wave 0 PVC hung the whole sync.
        kustomization = yaml.safe_load((APP / 'kustomization.yaml').read_text())
        wave = {}
        for f in kustomization['resources']:
            for d in load_all(APP / f):
                notes = d['metadata'].get('annotations') or {}
                wave[(d['kind'], d['metadata']['name'])] = int(notes.get('argocd.argoproj.io/sync-wave', '0'))
        for g in kustomization['configMapGenerator']:
            wave[('ConfigMap', g['name'])] = int(g['options']['annotations']['argocd.argoproj.io/sync-wave'])
        for name, job in self.jobs.items():
            hook_wave = int(job['metadata']['annotations']['argocd.argoproj.io/sync-wave'])
            for v in job['spec']['template']['spec']['volumes']:
                key = (('ConfigMap', v['configMap']['name']) if 'configMap' in v
                       else ('PersistentVolumeClaim', v['persistentVolumeClaim']['claimName']))
                with self.subTest(f'{name}/{key[1]}'):
                    self.assertLessEqual(wave[key], hook_wave)

    def test_qwen_compile_cache_is_left_alone(self):
        self.assertEqual(self.ops[('replace', '/spec/template/spec/containers/0/volumeMounts/2/subPath')],
                         'inkling/torch_compile')
        self.assertEqual(self.ops[('replace', '/spec/template/spec/containers/0/volumeMounts/3/subPath')],
                         'inkling/triton')


if __name__ == '__main__':
    unittest.main()
