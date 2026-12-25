"""Check the wiring that keeps healthy pods from running with missing telemetry."""
import json
from pathlib import Path
import re
import subprocess
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]


def read(path):
    return yaml.safe_load((ROOT / path).read_text())


def container(document):
    return document['spec']['template']['spec']['containers'][0]


def active_args():
    active = read('my-apps/ai/vllm/kustomization.yaml')['components'][0]
    component = read(f'my-apps/ai/vllm/{active}/kustomization.yaml')
    ops = next(yaml.safe_load(p['patch']) for p in component['patches'] if 'patch' in p)
    return active, next(op['value'] for op in ops if op['path'].endswith('/containers/0/args'))


class AIObservabilityTests(unittest.TestCase):
    def test_webui_uses_direct_vllm_without_gateway_credentials(self):
        app = 'my-apps/ai/open-webui/'
        webui = container(read(app + 'deployment.yaml'))
        credentials = {item['name']: item for item in webui['env']}
        for name in ['OPENAI_API_KEY', 'OPENAI_API_KEYS']:
            self.assertEqual(credentials[name], {'name': name, 'value': 'no-key'})
        self.assertNotIn('externalsecret.yaml', read(app + 'kustomization.yaml')['resources'])
        env = (ROOT / (app + 'open-webui-configmap.env')).read_text().splitlines()
        for name in ['OPENAI_API_BASE_URL', 'OPENAI_API_BASE_URLS']:
            self.assertIn(name + '=http://vllm-service.vllm.svc.cluster.local:8080/v1', env)
        for name in ['DEFAULT_MODELS', 'VISION_MODELS', 'TASK_MODEL', 'TASK_MODEL_EXTERNAL']:
            self.assertIn(name + '=muse-glimmer-1.5-30b-uncensored', env)
        self.assertIn('ENABLE_PERSISTENT_CONFIG=False', env)

    def test_pi_keeps_the_vllm_context_window(self):
        guide = (ROOT / 'docs/domains/ai-gpu/pi-agent-local-dev.md').read_text()
        blocks = [json.loads(b) for b in re.findall(r'```json\n(.*?)\n```', guide, re.S)]
        providers = next(b['providers'] for b in blocks if 'providers' in b)
        provider = providers['vanillax-vllm']
        # vLLM takes no key; anything else here would be a literal secret in a doc.
        self.assertEqual(provider['apiKey'], 'not-needed')
        model = provider['models'][0]
        self.assertEqual(model['contextWindow'], 262144)
        active, args = active_args()
        if '--alias' in args:
            served = args[args.index('--alias') + 1].split(',')
            ctx = int(args[args.index('--ctx-size') + 1])
        else:
            start = args.index('--served-model-name') + 1
            served = args[start:next(i for i in range(start, len(args)) if args[i].startswith('--'))]
            ctx = int(args[args.index('--max-model-len') + 1])
        self.assertIn(model['id'], served)
        if active == 'models/muse-glimmer-15-unbound':
            override = next(b for b in blocks if b.get('id') == model['id'])
            model = model | override
        self.assertEqual(model['contextWindow'], ctx)
        self.assertIn('CachyOS workstation inventory', guide)
        self.assertIn('`@narumitw/pi-subagents`', guide)
        self.assertIn('diff -u ~/.pi/agent/extensions/qwen-sampling.ts', guide)

    def test_vllm_is_the_only_local_engine_with_expected_capacity(self):
        deployment = read('my-apps/ai/vllm/server/deployment.yaml')
        active, args = active_args()
        if active in ('models/muse-atomic-q4-llamacpp', 'models/muse-int4-dflash-llamacpp'):
            slots, context = 3, '262144'
            actual_slots = int(args[args.index('--parallel') + 1])
            actual_context = args[args.index('--ctx-size') + 1]
        else:
            slots, context = (3, '131072') if active == 'models/muse-glimmer-15-unbound' else (8, '262144')
            actual_slots = int(args[args.index('--max-num-seqs') + 1])
            actual_context = args[args.index('--max-model-len') + 1]
        self.assertEqual(actual_slots, slots)
        self.assertEqual(deployment['spec']['replicas'], 1)
        self.assertEqual(read('my-apps/ai/strata/deployment.yaml')['spec']['replicas'], 0)
        self.assertNotIn('--rope-scaling', args)
        self.assertEqual(actual_context, context)
        hermes = read('my-apps/ai/hermes/config/config.yaml')['providers']
        self.assertTrue(hermes['homelab-vllm']['models']['muse-glimmer-1.5-30b-uncensored']['supports_vision'])

class AllLLMClientsTests(unittest.TestCase):
    VLLM = 'http://vllm-service.vllm.svc.cluster.local:8080'
    DIRECT_APPS = [
        'my-apps/ai/open-webui', 'my-apps/knowledge/perplexica', 'my-apps/ai/presenton',
        'my-apps/ai/comfyui', 'my-apps/knowledge/karakeep', 'my-apps/personal-projects/worldmonitor',
        'my-apps/knowledge/hindsight',
        'my-apps/personal-projects/deal-scout', 'my-apps/personal-projects/news-reader',
        'my-apps/personal-projects/radar-ng', 'my-apps/home-automation/home-assistant',
    ]

    @staticmethod
    def render(app):
        rendered = subprocess.check_output(['kustomize', 'build', str(ROOT / app), '--enable-helm'], text=True)
        return rendered, [d for d in yaml.safe_load_all(rendered) if d]

    def test_hermes_and_hindsight_call_vllm_directly(self):
        vllm = 'http://vllm-service.vllm.svc.cluster.local:8080/v1'
        providers = read('my-apps/ai/hermes/config/config.yaml')['providers']
        self.assertEqual(list(providers), ['homelab-vllm'])
        self.assertEqual(providers['homelab-vllm']['base_url'], vllm)
        self.assertEqual(providers['homelab-vllm']['api_key'], 'no-key')
        rendered = subprocess.check_output(['kustomize', 'build', str(ROOT / 'my-apps/knowledge/hindsight')], text=True)
        documents = [d for d in yaml.safe_load_all(rendered) if d]
        self.assertFalse(any(entry.get('remoteRef', {}).get('key') == 'litellm'
                             for d in documents if d['kind'] == 'ExternalSecret'
                             for entry in d['spec'].get('data', [])))
        env = {e['name']: e for e in container(read('my-apps/knowledge/hindsight/app/deployment.yaml'))['env']}
        self.assertEqual(env['HINDSIGHT_API_LLM_BASE_URL']['value'], vllm)
        self.assertEqual(env['HINDSIGHT_API_LLM_MODEL']['value'], 'muse-glimmer-1.5-30b-uncensored')
        self.assertEqual(env['HINDSIGHT_API_LLM_API_KEY'], {'name': 'HINDSIGHT_API_LLM_API_KEY', 'value': 'no-key'})

    def test_no_client_calls_litellm_or_langfuse_outside_the_allow_list(self):
        subprocess.run(['python3', str(ROOT / 'scripts/validate-llm-direct.py')], check=True)

    def test_deal_scout_calls_vllm_without_a_source_overlay(self):
        # An init-container app.py overlay would fail the image's pinned source-hash check.
        pod = read('my-apps/personal-projects/deal-scout/deployment.yaml')['spec']['template']['spec']
        app = next(c for c in pod['containers'] if c['name'] == 'deal-scout')
        self.assertEqual(pod.get('initContainers', []), [])
        self.assertFalse(any(m['mountPath'].startswith('/app') for m in app['volumeMounts']))
        env = {e['name']: e for e in app['env']}
        # The image skips the LLM when this is empty, so vLLM gets a non-secret placeholder.
        self.assertEqual(env['LITELLM_API_KEY'], {'name': 'LITELLM_API_KEY', 'value': 'no-key'})
        self.assertEqual(env['DIGEST_LLM_URL']['value'], self.VLLM + '/v1/chat/completions')

    def test_migrated_clients_render_vllm_and_no_gateway_credential(self):
        for app in self.DIRECT_APPS:
            with self.subTest(app=app):
                rendered, documents = self.render(app)
                for document in documents:
                    if document['kind'] != 'ExternalSecret':
                        continue
                    keys = [entry.get('remoteRef', {}).get('key') for entry in document['spec'].get('data', [])]
                    self.assertNotIn('litellm', keys, document['metadata']['name'])
                self.assertIn(self.VLLM, rendered)


if __name__ == '__main__':
    unittest.main()
