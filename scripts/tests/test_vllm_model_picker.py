"""Static contract for the vLLM model picker and the parked Qwen4 prestage hooks."""
import argparse
import importlib.util
import io
import json
from pathlib import Path
import re
import sys
import types
import unittest
from unittest.mock import patch

import yaml

APP = Path(__file__).resolve().parents[2] / 'my-apps/ai/vllm'
NEMO = APP / 'models/nemochonk-libershift-llamacpp'
QWEN4 = APP / 'models/tech2wild-qwen4-35b-a3b-w4a16'
LOOPED = APP / 'models/tech2wild-qwen4-35b-a3b-w4a16-looped'
PRESTAGE_JSON = '/opt/prestage/qwen4-35b-a3b.json'
# Qwen4 knows only these efforts (encoding_qwen4.py SUPPORTED_REASONING_EFFORTS).
QWEN4_EFFORTS = {'xhigh', 'high', 'low', 'off'}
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
        # looped-prestage is the only non-model component; it stages files and never picks the served model.
        active = [c for c in self.kustomization['components'] if c != 'looped-prestage']
        self.assertEqual(len(active), 1, active)
        self.assertTrue(active[0].startswith('models/'), active)
        listed = re.findall(r'^\s*(?:#\s*)?- models/(\S+)', (APP / 'kustomization.yaml').read_text(), re.M)
        folders = {p.name for p in (APP / 'models').iterdir() if p.is_dir()}
        self.assertEqual(sorted(listed), sorted(folders))

    def test_every_component_tests_the_model_placeholder_first(self):
        for component_dir in sorted(p for p in (APP / 'models').iterdir() if p.is_dir()):
            with self.subTest(component_dir.name):
                first = deployment_ops(component_dir)[0]
                self.assertEqual(first, {'op': 'test', 'path': '/spec/template/spec/containers/0/args/0',
                                         'value': PLACEHOLDER})

    def test_only_llamacpp_models_rename_the_jobs(self):
        for model in (APP / 'models').iterdir():
            with self.subTest(model.name):
                config = yaml.safe_load((model / 'kustomization.yaml').read_text())
                self.assertEqual('../../llamacpp-names' in config.get('components', []),
                                 model.name.endswith('-llamacpp'))

    def test_vllm_scripts_holds_only_model_cache(self):
        # Any file added here renames the ConfigMap and restarts the serving pod.
        self.assertEqual(self.generators['vllm-scripts']['files'], ['scripts/model_cache.py'])


def active_component():
    kustomization = yaml.safe_load((APP / 'kustomization.yaml').read_text())
    return APP / next(c for c in kustomization['components'] if c.startswith('models/'))


def replaced(component_dir, path):
    return next(op['value'] for op in deployment_ops(component_dir) if op['op'] == 'replace' and op['path'] == path)


def served_names(args):
    if '--alias' in args:
        return args[args.index('--alias') + 1].split(',')
    start = args.index('--served-model-name') + 1
    end = next(i for i in range(start, len(args)) if args[i].startswith('--'))
    return args[start:end]


def llama_alias(component):
    # llama-server sorts aliases. Advertise just the canonical ID in /v1/models.
    if component == NEMO:
        return 'nemochonk-nano-95b-libershift-iq3-xxs'
    return 'muse-glimmer-1.5-30b-uncensored'


# Old client model names; vLLM serves them all so clients keep working.
SERVED_NAMES = {'muse-glimmer-1.5-30b-uncensored', 'qwen4-35b-a3b', 'qwen4-35b-a3b-local', 'qwen4-35b-a3b-auto',
                'inkling-2-mini', 'inkling-2-mini-local', 'inkling-2-mini-auto',
                'qwen3.8-27b', 'qwen3.8-27b-local', 'qwen3.8-27b-auto'}


class ServedNameTests(unittest.TestCase):
    def component_args(self, component_dir):
        try:
            return replaced(component_dir, '/spec/template/spec/containers/0/args')
        except StopIteration:  # Qwen3.8 components patch the base Deployment's args by index
            deployment = yaml.safe_load((APP / 'server/deployment.yaml').read_text())
            return deployment['spec']['template']['spec']['containers'][0]['args']

    def test_active_component_serves_the_canonical_name_first_and_every_alias(self):
        component = active_component()
        args = replaced(component, '/spec/template/spec/containers/0/args')
        names = served_names(args)
        if '--alias' in args:
            self.assertEqual(names, [llama_alias(component)])
        else:
            self.assertEqual(names[0], 'qwen4-35b-a3b')
            self.assertEqual(set(names), SERVED_NAMES)
            self.assertEqual(len(names), len(set(names)))

    def test_every_model_component_serves_every_alias(self):
        for component_dir in sorted(p for p in (APP / 'models').iterdir() if p.is_dir()):
            with self.subTest(component_dir.name):
                args = self.component_args(component_dir)
                if '--alias' in args:
                    self.assertEqual(served_names(args), [llama_alias(component_dir)])
                else:
                    self.assertLessEqual(SERVED_NAMES, set(served_names(args)))

    def test_atomic_single_card_vision(self):
        component = APP / 'models/muse-atomic-q4-llamacpp'
        self.check_single_card(component, ('--model', '--mmproj'))

    def test_muse_int4_dflash(self):
        component = APP / 'models/muse-int4-dflash-llamacpp'
        self.check_single_card(component, ('--model', '--lora', '--model-draft', '--mmproj'))
        args = self.component_args(component)
        for key, value in [('--spec-type', 'draft-dflash2'), ('--spec-draft-n-max', '7'),
                           ('--spec-draft-sampling', 'probabilistic'), ('--gpu-layers-draft', '999')]:
            self.assertEqual(args[args.index(key) + 1], value)

    def test_nemochonk_disconnects_shared_service(self):
        component = yaml.safe_load((NEMO / 'kustomization.yaml').read_text())
        service = yaml.safe_load((APP / 'server/service.yaml').read_text())
        target = {'kind': 'Service', 'name': service['metadata']['name']}
        patch = next(p for p in component['patches'] if p['target'] == target)
        self.assertIn({'op': 'replace', 'path': '/spec/selector/app', 'value': 'muse-paused-for-trial'},
                      yaml.safe_load(patch['patch']))

    def test_nemochonk_isolated_vision_trial(self):
        self.check_single_card(NEMO, ('--model', '--mmproj'), context='65536', slots='1')
        args = self.component_args(NEMO)
        self.assertIn('--cpu-moe', args)
        self.assertNotIn('--lora', args)
        self.assertNotIn('--model-draft', args)
        self.assertNotIn('--spec-type', args)
        for key, value in [('--host', '127.0.0.1'), ('--reasoning-effort', 'low'),
                           ('--cache-type-k', 'q8_0'), ('--cache-type-v', 'q8_0')]:
            self.assertEqual(args[args.index(key) + 1], value)
        pod = '/spec/template/spec'
        self.assertEqual(replaced(NEMO, pod + '/priorityClassName'), 'gpu-workload-no-preempt')
        self.assertEqual(replaced(NEMO, pod + '/containers/0/resources/requests/memory'), '40Gi')
        ops = {(op['op'], op['path']): op.get('value') for op in deployment_ops(NEMO)}
        for probe in ('startupProbe', 'readinessProbe', 'livenessProbe'):
            path = f'{pod}/containers/0/{probe}'
            self.assertIn(('remove', path + '/httpGet'), ops)
            self.assertIn('http://127.0.0.1:8000/health', ops['add', path + '/exec']['command'])

    def check_single_card(self, component, flags, context='262144', slots='3'):
        patch = yaml.safe_load((component / 'manifest-patch.yaml').read_text())
        spec = json.loads(patch['data']['model-manifest.json'])
        args = self.component_args(component)
        paths = [f"/models/{spec['directory']}/{f['name']}" for f in spec['files']]
        self.assertEqual([args[args.index(k) + 1] for k in flags], paths)
        self.assertIn('--no-mmproj-offload', args)
        self.assertIn('--no-context-shift', args)
        self.assertIn('--kv-unified', args)
        for key, value in [('--ctx-size', context), ('--parallel', slots), ('--port', '8000'), ('--fit', 'off'),
                           ('--n-predict', '16384'), ('--alias', llama_alias(component))]:
            self.assertEqual(args[args.index(key) + 1], value)
        image = replaced(component, '/spec/template/spec/containers/0/image')
        self.assertIn('@sha256:', image)
        for group in ('requests', 'limits'):
            path = f'/spec/template/spec/containers/0/resources/{group}/nvidia.com~1gpu'
            self.assertEqual(replaced(component, path), '1')

    def test_qwen4_components_cap_output_at_16384(self):
        for component_dir in (QWEN4, LOOPED, APP / 'models/tech2wild-qwen4-35b-a3b-w4a16-control'):
            with self.subTest(component_dir.name):
                args = replaced(component_dir, '/spec/template/spec/containers/0/args')
                config = json.loads(args[args.index('--override-generation-config') + 1])
                self.assertEqual(config, {'max_new_tokens': 16384})


class Qwen4PrestageTests(unittest.TestCase):
    def setUp(self):
        self.ops = {(op['op'], op['path']): op.get('value') for op in deployment_ops(QWEN4)}
        self.jobs = {j['metadata']['name']: j for j in load_all(APP / 'prestage' / 'jobs.yaml')}
        self.manifest = json.loads((QWEN4 / 'model-manifest.json').read_text())
        kustomization = yaml.safe_load((APP / 'kustomization.yaml').read_text())
        self.prestage = next(g for g in kustomization['configMapGenerator'] if g['name'] == 'vllm-prestage')

    def test_prestage_ships_the_component_manifest_byte_for_byte(self):
        self.assertIn('qwen4-35b-a3b.json=models/tech2wild-qwen4-35b-a3b-w4a16/model-manifest.json',
                      self.prestage['files'])
        for component_dir in (QWEN4,):
            with self.subTest(component_dir.name):
                patch = yaml.safe_load((component_dir / 'manifest-patch.yaml').read_text())
                self.assertEqual(patch['data']['model-manifest.json'],
                                 (component_dir / 'model-manifest.json').read_text())

    def test_manifest_is_flat_pinned_and_matches_the_served_path(self):
        self.assertRegex(self.manifest['revision'], r'^[0-9a-f]{40}$')
        self.assertTrue(self.manifest['directory'].endswith(self.manifest['revision'][:12]))
        for f in self.manifest['files']:
            self.assertNotIn('/', f['name'])
            self.assertRegex(f['sha256'], r'^[0-9a-f]{64}$')
        args = self.ops[('replace', '/spec/template/spec/containers/0/args')]
        self.assertEqual(args[0], '/models/' + self.manifest['directory'])

    def test_preflight_runs_the_component_image_and_flags(self):
        container = self.jobs['vllm-qwen4-preflight']['spec']['template']['spec']['containers'][0]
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
                if re.search(r'(model|prestage)_cache\.py', ' '.join(c.get('command', []))):
                    with self.subTest(f'{name}/{c["name"]}'):
                        self.assertIn(PRESTAGE_JSON, c['command'])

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

    def test_qwen4_and_muse_capacity(self):
        for component, slots, context in (
            (QWEN4, '8', '262144'),
            (APP / 'models/muse-glimmer-15-unbound', '3', '131072'),
        ):
            with self.subTest(component.name):
                args = replaced(component, '/spec/template/spec/containers/0/args')
                self.assertEqual(args[args.index('--max-num-seqs') + 1], slots)
                self.assertEqual(args[args.index('--max-model-len') + 1], context)

    def test_other_models_compile_caches_are_left_alone(self):
        for component_dir, prefix in ((QWEN4, 'qwen4'),):
            with self.subTest(component_dir.name):
                self.assertEqual(replaced(component_dir, '/spec/template/spec/containers/0/volumeMounts/2/subPath'),
                                 f'{prefix}/torch_compile')
                self.assertEqual(replaced(component_dir, '/spec/template/spec/containers/0/volumeMounts/3/subPath'),
                                 f'{prefix}/triton')
        # The plugin moves VLLM_CACHE_ROOT under ~/.cache/vllm, so the looped build persists the whole folder.
        self.assertEqual(replaced(LOOPED, '/spec/template/spec/containers/0/volumeMounts/2/mountPath'),
                         '/root/.cache/vllm')
        for index, sub in ((2, 'vllm'), (3, 'triton')):
            with self.subTest(f'looped/{sub}'):
                self.assertEqual(replaced(LOOPED, f'/spec/template/spec/containers/0/volumeMounts/{index}/subPath'),
                                 f'qwen4-looped/{sub}')

    def test_every_openai_effort_reaches_one_qwen4_knows(self):
        # Top-level efforts go through --reasoning-effort-map; chat_template_kwargs efforts do not, see the README.
        module, _ = Qwen4PreflightScriptTests().load(None)
        args = self.ops[('replace', '/spec/template/spec/containers/0/args')]
        effort_map = json.loads(args[args.index('--reasoning-effort-map') + 1])
        for requested in module.OPENAI_EFFORTS:
            with self.subTest(requested):
                self.assertIn(module.effective_effort(requested, effort_map)[1], QWEN4_EFFORTS)


class Qwen4PreflightScriptTests(unittest.TestCase):
    """Runs qwen4_preflight.py against stub vLLM modules that behave like a GPU-less node."""

    def load(self, make_arg_parser):
        platform = types.SimpleNamespace(device_type='')
        stubs = {
            'vllm': types.ModuleType('vllm'),
            'vllm.platforms': types.SimpleNamespace(current_platform=platform),
            'vllm.entrypoints.common.cli_args': types.SimpleNamespace(
                make_arg_parser=make_arg_parser, validate_parsed_serve_args=lambda args: None),
            'vllm.reasoning': types.SimpleNamespace(ReasoningParserManager=types.SimpleNamespace(
                get_reasoning_parser=lambda name: None)),
            'vllm.tool_parsers': types.SimpleNamespace(ToolParserManager=types.SimpleNamespace(
                get_tool_parser=lambda name: None)),
            'vllm.utils.argparse_utils': types.SimpleNamespace(FlexibleArgumentParser=lambda **kw: None),
        }
        with patch.dict(sys.modules, stubs):
            spec = importlib.util.spec_from_file_location('qwen4_preflight', APP / 'scripts/qwen4_preflight.py')
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        return module, platform

    def test_parser_sees_a_device_type_without_a_gpu(self):
        # vLLM's DeviceConfig raises 'Failed to infer device type' while building the parser if this is ''.
        seen = []

        def parser(_):
            seen.append(platform.device_type)
            raise SystemExit(0)
        module, platform = self.load(parser)
        with self.assertRaises(SystemExit):
            module.check_flags(['/models/x'])
        self.assertEqual(seen, ['cuda'])

    def test_a_wrong_flag_still_fails_the_job(self):
        def parser(_):
            p = argparse.ArgumentParser()
            p.add_argument('model_tag')
            return p
        module, _ = self.load(parser)
        with patch('sys.stderr', io.StringIO()), self.assertRaises(SystemExit) as caught:
            module.check_flags(['/models/x', '--no-such-flag'])
        self.assertEqual(caught.exception.code, 2)


if __name__ == '__main__':
    unittest.main()
