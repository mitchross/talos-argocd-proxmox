"""Check the wiring that keeps healthy pods from running with missing telemetry."""
import importlib.util
import json
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile
from types import ModuleType
import unittest
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[2]
PASSTHROUGH = {'x-bf-passthrough-extra-params': 'true'}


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
            self.assertIn(name + '=http://bifrost.bifrost.svc.cluster.local:8080/v1', env)
        for name in ['DEFAULT_MODELS', 'VISION_MODELS', 'TASK_MODEL', 'TASK_MODEL_EXTERNAL']:
            self.assertIn(name + '=muse-glimmer-1.5-30b-uncensored', env)
        self.assertIn('ENABLE_PERSISTENT_CONFIG=False', env)
        configs = json.loads(next(line for line in env if line.startswith('OPENAI_API_CONFIGS=')).split('=', 1)[1])
        # Bifrost lists provider/model names; the reasoning filter and DEFAULT_MODELS match only the bare name.
        self.assertEqual(configs['0']['model_ids'], ['muse-glimmer-1.5-30b-uncensored'])
        self.assertEqual(configs['0']['headers'], PASSTHROUGH)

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

    def test_open_webui_tps_filter_handles_bifrost_final_chunk_and_strips_deltas(self):
        path = ROOT / 'my-apps/ai/open-webui/functions/tokens-per-second-function.py'
        fake_pydantic = ModuleType('pydantic')
        fake_pydantic.BaseModel = type('BaseModel', (), {})
        fake_pydantic.Field = lambda default=None, **kwargs: default
        with patch.dict(sys.modules, {'pydantic': fake_pydantic}):
            spec = importlib.util.spec_from_file_location('tps_filter', path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        filt = module.Filter()
        with patch.object(module.time, 'time', side_effect=[10.0, 11.0, 13.0, 13.0, 13.1]):
            filt.inlet({}, {'message_id': 'm1'})
            delta = {'id': 'm1', 'choices': [{'finish_reason': None, 'delta': {'content': 'hi'}}],
                     'usage': {'completion_tokens': 1, 'prompt_tokens': 10}}
            self.assertNotIn('usage', filt.stream(delta, {'message_id': 'm1'}))
            final = {'id': 'm1', 'choices': [{'finish_reason': 'stop', 'delta': {}}],
                     'usage': {'completion_tokens': 20, 'prompt_tokens': 10}}
            result = filt.stream(final, {'message_id': 'm1'})
            self.assertEqual(result['usage']['response_token/s'], 10.0)
            self.assertEqual(result['usage']['prompt_token/s'], 10.0)
            trailing = {'id': 'm1', 'choices': [],
                        'usage': {'completion_tokens': 20, 'prompt_tokens': 10}}
            self.assertNotIn('usage', filt.stream(trailing, {'message_id': 'm1'}))
        with patch.object(module.time, 'time', side_effect=[20.0, 21.0, 23.0]):
            filt.inlet({}, {'message_id': 'm2'})
            finish_no_usage = {'id': 'm2', 'choices': [{'finish_reason': 'stop', 'delta': {}}]}
            filt.stream(finish_no_usage, {'message_id': 'm2'})
            usage_only = {'id': 'm2', 'choices': [],
                          'usage': {'completion_tokens': 20, 'prompt_tokens': 10}}
            result2 = filt.stream(usage_only, {'message_id': 'm2'})
            self.assertEqual(result2['usage']['response_token/s'], 10.0)


class AllLLMClientsTests(unittest.TestCase):
    BIFROST = 'http://bifrost.bifrost.svc.cluster.local:8080'
    VLLM = 'http://vllm-service.vllm.svc.cluster.local:8080'
    BIFROST_APPS = [
        'my-apps/ai/open-webui', 'my-apps/knowledge/perplexica', 'my-apps/ai/presenton',
        'my-apps/ai/comfyui', 'my-apps/knowledge/karakeep',
        'my-apps/knowledge/hindsight',
        'my-apps/home-automation/home-assistant', 'my-apps/personal-projects/rustpit',
        'my-apps/personal-projects/worldmonitor',
    ]
    # These images hard-code a request Bifrost rejects or trims, and cannot add a header.
    VLLM_APPS = [
        'my-apps/personal-projects/deal-scout', 'my-apps/personal-projects/news-reader',
        'my-apps/personal-projects/radar-ng',
    ]

    @staticmethod
    def render(app):
        rendered = subprocess.check_output(['kustomize', 'build', str(ROOT / app), '--enable-helm'], text=True)
        return rendered, [d for d in yaml.safe_load_all(rendered) if d]

    def test_hindsight_plan_consent_at_startup(self):
        script = ROOT / 'my-apps/knowledge/hindsight/scripts/start.sh'
        with tempfile.TemporaryDirectory() as directory:
            admin = Path(directory) / 'hindsight-admin'
            admin.write_text('#!/bin/sh\necho "$STATUS"\nexit "$RESULT"\n')
            admin.chmod(0o700)
            for signed_in, consent, status, enabled in [
                ('yes', 'yes', 0, False),  # first boot, no login file
                ('no', 'yes', 0, False), ('yes', 'no', 0, False),
                ('yes', 'yes', 1, False), ('yes', 'yes', 0, True),
            ]:
                env = {'PATH': directory + ':/usr/bin:/bin', 'HINDSIGHT_API_LLM_CHATGPT_HOME': directory,
                       'STATUS': f'Account: private\nSigned in: {signed_in}\nPlan usage enabled: {consent}',
                       'RESULT': str(status)}
                output = subprocess.check_output(['bash', script, 'env', '-u', 'STATUS'], env=env, text=True)
                self.assertEqual('HINDSIGHT_API_RETAIN_LLM_PROVIDER=chatgpt' in output, enabled)
                self.assertEqual('HINDSIGHT_API_RETAIN_LLM_MODEL=gpt-6-luna' in output, enabled)
                self.assertEqual('HINDSIGHT_API_RETAIN_LLM_EXTRA_BODY={"store":false}' in output, enabled)
                self.assertNotIn('HINDSIGHT_API_LLM_PROVIDER=', output)
                self.assertNotIn('HINDSIGHT_API_REFLECT_LLM_MODEL=', output)
                self.assertNotIn('HINDSIGHT_API_CONSOLIDATION_LLM_MODEL=', output)
                self.assertNotIn('Account: private', output)

                local = {
                    'HINDSIGHT_API_LLM_PROVIDER': 'openai',
                    'HINDSIGHT_API_LLM_MODEL': 'amd',
                    'HINDSIGHT_API_LLM_BASE_URL': 'http://local',
                    'HINDSIGHT_API_LLM_API_KEY': 'no-key',
                    'HINDSIGHT_API_LLM_DEFAULT_HEADERS': 'bifrost',
                    'HINDSIGHT_API_LLM_EXTRA_BODY': 'cascade',
                    'HINDSIGHT_API_REFLECT_LLM_MODEL': 'nvidia',
                    'HINDSIGHT_API_REFLECT_LLM_EXTRA_BODY': 'muse',
                }
                for scope in ('retain', 'all', 'typo'):
                    trial = {**env, **local, 'HINDSIGHT_LUNA_SCOPE': scope}
                    out = subprocess.check_output(['bash', script, 'env', '-u', 'STATUS'], env=trial, text=True)
                    self.assertNotIn('Account: private', out)
                    values = dict(line.split('=', 1) for line in out.splitlines() if '=' in line)
                    if enabled and scope == 'all':
                        for suffix in ('PROVIDER', 'MODEL', 'EXTRA_BODY', 'REASONING_EFFORT'):
                            self.assertEqual(values['HINDSIGHT_API_LLM_' + suffix],
                                             values['HINDSIGHT_API_RETAIN_LLM_' + suffix])
                        for key in local:
                            if key.endswith(('BASE_URL', 'API_KEY', 'DEFAULT_HEADERS')) or 'REFLECT' in key:
                                self.assertNotIn(key, values)
                    else:
                        for key, value in local.items():
                            self.assertEqual(values[key], value)

                (Path(directory) / 'credentials.json').write_text('{}')

    def test_hermes_login_signals(self):
        app = ROOT / 'my-apps/ai/hermes'
        check = runpy.run_path(str(app / 'cron/login-check.py'))['check']
        metrics = runpy.run_path(str(app / 'scripts/usage-exporter.py'))['login_metrics']
        hermes = '/opt/hermes/bin/hermes'
        with patch('subprocess.run') as run:
            run.return_value.returncode = 0
            for output, expected in [('', False), ('  #1 device_code signed out', False),
                                     ('  #1 oauth auth failed (401)', False),
                                     ('  #1 oauth rate limit', True), ('unrecognized', None)]:
                run.return_value.stdout = output
                self.assertIs(check(hermes, 'auth', 'list', 'openai-codex'), expected)
            for message, expected in [('HTTP 401', False), ('timeout', None)]:
                run.return_value.stdout = json.dumps({'checks': {
                    'auth.credentials': {'status': 'ok'},
                    'network.websocket_reachability': {'status': 'fail', 'summary': message}}})
                self.assertIs(check('codex', 'doctor', '--json'), expected)
            run.return_value.stdout = '{"loggedIn":false}'
            self.assertFalse(check('claude', 'auth', 'status'))
            run.side_effect = subprocess.TimeoutExpired('agy', 60)
            self.assertIsNone(check('agy', 'login', '--status'))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'login-check.json'
            self.assertEqual(metrics(path), [])
            path.write_text('{"codex":false,"claude":true,"antigravity":null,"private":true}')
            self.assertEqual(metrics(path)[1:], ['hermes_login_ok{provider="codex"} 0',
                                                 'hermes_login_ok{provider="claude"} 1'])

    def test_hermes_and_hindsight_call_bifrost(self):
        bifrost = self.BIFROST + '/v1'
        providers = read('my-apps/ai/hermes/config/config.yaml')['providers']
        self.assertEqual(list(providers), ['homelab-vllm'])
        self.assertEqual(providers['homelab-vllm']['base_url'], bifrost)
        self.assertEqual(providers['homelab-vllm']['api_key'], 'no-key')
        for path in ['config/config.yaml', 'k8s-sre/config.yaml', 'codex-reviewer/config.yaml', 'qwen-lab/base.yaml']:
            provider = read('my-apps/ai/hermes/' + path)['providers']['homelab-vllm']
            self.assertEqual(provider['extra_headers'], PASSTHROUGH, path)
        rendered = subprocess.check_output(['kustomize', 'build', str(ROOT / 'my-apps/knowledge/hindsight')], text=True)
        documents = [d for d in yaml.safe_load_all(rendered) if d]
        self.assertFalse(any(entry.get('remoteRef', {}).get('key') == 'litellm'
                             for d in documents if d['kind'] == 'ExternalSecret'
                             for entry in d['spec'].get('data', [])))
        env = {e['name']: e for e in container(read('my-apps/knowledge/hindsight/app/deployment.yaml'))['env']}
        self.assertEqual(env['HINDSIGHT_API_LLM_BASE_URL']['value'], bifrost)
        self.assertEqual(json.loads(env['HINDSIGHT_API_LLM_DEFAULT_HEADERS']['value']), PASSTHROUGH)
        self.assertEqual(env['HINDSIGHT_API_LLM_MODEL']['value'], 'llamacpp-amd/nemotron-cascade-3-30b-a3b')
        self.assertEqual(json.loads(env['HINDSIGHT_API_LLM_EXTRA_BODY']['value']),
                         {'chat_template_kwargs': {'enable_thinking': False}})
        self.assertEqual(env['HINDSIGHT_API_REFLECT_LLM_MODEL']['value'],
                         'llamacpp-nvidia/muse-glimmer-1.5-30b-uncensored')
        self.assertEqual(json.loads(env['HINDSIGHT_API_REFLECT_LLM_EXTRA_BODY']['value']),
                         {'chat_template_kwargs': {'reasoning_effort': 'low'},
                          'dry_multiplier': 0.8,
                          'dry_penalty_last_n': 1024})
        self.assertEqual(env['HINDSIGHT_API_REFLECT_LLM_MAX_CONCURRENT']['value'], '1')
        self.assertEqual(env['HINDSIGHT_API_MENTAL_MODEL_REFRESH_LLM_MAX_CONCURRENT']['value'], '1')
        self.assertEqual(env['HINDSIGHT_API_LLM_MAX_CONCURRENT']['value'], '4')
        self.assertEqual(env['HINDSIGHT_API_RETAIN_LLM_MAX_CONCURRENT']['value'], '1')
        self.assertEqual(env['HINDSIGHT_API_CONSOLIDATION_LLM_MAX_CONCURRENT']['value'], '1')
        self.assertEqual(env['HINDSIGHT_API_REFLECT_MAX_COMPLETION_TOKENS']['value'], '16384')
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
        # The image skips the LLM when this is empty, so it gets a non-secret placeholder.
        self.assertEqual(env['LITELLM_API_KEY'], {'name': 'LITELLM_API_KEY', 'value': 'no-key'})
        self.assertEqual(env['DIGEST_LLM_URL']['value'], self.VLLM + '/v1/chat/completions')

    def test_bifrost_keeps_its_databases_on_the_volume(self):
        config = json.loads((ROOT / 'my-apps/ai/bifrost/config.json').read_text())
        mount = next(m['mountPath'] for m in container(read('my-apps/ai/bifrost/deployment.yaml'))['volumeMounts']
                     if m['name'] == 'data')
        for store in ['config_store', 'logs_store']:
            # A relative path resolves against /app, which is lost on restart.
            self.assertTrue(config[store]['config']['path'].startswith(mount + '/'), store)

    def test_migrated_clients_render_their_endpoint_and_no_gateway_credential(self):
        endpoints = {app: self.BIFROST for app in self.BIFROST_APPS} | {app: self.VLLM for app in self.VLLM_APPS}
        for app, endpoint in endpoints.items():
            with self.subTest(app=app):
                rendered, documents = self.render(app)
                for document in documents:
                    if document['kind'] != 'ExternalSecret':
                        continue
                    keys = [entry.get('remoteRef', {}).get('key') for entry in document['spec'].get('data', [])]
                    self.assertNotIn('litellm', keys, document['metadata']['name'])
                self.assertIn(endpoint, rendered)


if __name__ == '__main__':
    unittest.main()
