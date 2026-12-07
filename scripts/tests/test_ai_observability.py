"""Check the wiring that keeps healthy pods from running with missing telemetry."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import re
import subprocess
import unittest
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[2]


def read(path):
    return yaml.safe_load((ROOT / path).read_text())


def container(document):
    return document['spec']['template']['spec']['containers'][0]


def environment(document):
    return {entry['name']: entry.get('value') for entry in container(document)['env']}


def active_args():
    active = read('my-apps/ai/vllm/kustomization.yaml')['components'][0]
    component = read(f'my-apps/ai/vllm/{active}/kustomization.yaml')
    ops = next(yaml.safe_load(p['patch']) for p in component['patches'] if 'patch' in p)
    return next(op['value'] for op in ops if op['path'].endswith('/containers/0/args'))


class AIObservabilityTests(unittest.TestCase):
    def test_langfuse_uses_v4_otel_and_shared_project_credentials(self):
        app = 'my-apps/ai/litellm/'
        config = read(app + 'config.yaml')['litellm_settings']
        self.assertEqual(config['callbacks'], [
            'prometheus', 'langfuse_otel', 'transcription_metrics.proxy_handler_instance'])
        self.assertNotIn('success_callback', config)
        self.assertNotIn('failure_callback', config)
        env = environment(read(app + 'deployment.yaml'))
        self.assertEqual(env['LANGFUSE_HOST'], 'http://langfuse-web.langfuse.svc.cluster.local:3000')
        self.assertNotIn('POSTHOG_API_URL', env)
        fields = {x['secretKey']: x['remoteRef'] for x in read(app + 'externalsecret.yaml')['spec']['data']}
        for field in ['PUBLIC', 'SECRET']:
            self.assertEqual(fields['LANGFUSE_' + field + '_KEY'],
                             {'key': 'langfuse', 'property': field.lower() + '-key'})
        self.assertNotIn('POSTHOG_API_KEY', fields)
        # An old Secret must not start the new callback without project credentials.
        deployment = container(read(app + 'deployment.yaml'))
        refs = {x['name']: x.get('valueFrom', {}).get('secretKeyRef') for x in deployment['env']}
        for name in ['LANGFUSE_PUBLIC_KEY', 'LANGFUSE_SECRET_KEY']:
            self.assertEqual(refs[name], {'name': 'litellm-secrets', 'key': name})

    def test_metrics_auth_uses_the_actual_gateway_secret_source(self):
        app = 'my-apps/ai/litellm/'
        config = read(app + 'config.yaml')['litellm_settings']
        self.assertIn('prometheus', config['callbacks'])
        self.assertTrue(config['require_auth_for_metrics_endpoint'])
        self.assertEqual(sorted(set(config['prometheus_latency_buckets'])), config['prometheus_latency_buckets'])
        self.assertGreaterEqual(max(config['prometheus_latency_buckets']), 1800)
        endpoint = read(app + 'servicemonitor.yaml')['spec']['endpoints'][0]
        secret = read(app + 'externalsecret.yaml')
        auth = endpoint['authorization']['credentials']
        self.assertEqual(auth['name'], secret['spec']['target']['name'])
        gateway_key = next(x for x in secret['spec']['data'] if x['secretKey'] == auth['key'])
        self.assertEqual(gateway_key['remoteRef'], {'key': 'litellm', 'property': 'master_key'})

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
            self.assertIn(name + '=qwen4-35b-a3b', env)
        self.assertIn('ENABLE_PERSISTENT_CONFIG=False', env)

    def test_config_rollout_and_service_monitor_port_match_after_render(self):
        rendered = subprocess.check_output(['kustomize', 'build', str(ROOT / 'my-apps/ai/litellm')], text=True)
        docs = list(yaml.safe_load_all(rendered))
        deployment = next(d for d in docs if d['kind'] == 'Deployment')
        pod = deployment['spec']['template']['spec']
        volumes = {v['name']: v['configMap']['name'] for v in pod['volumes'] if 'configMap' in v}
        configmaps = {d['metadata']['name'] for d in docs if d['kind'] == 'ConfigMap'}
        volume = volumes['config']
        self.assertIn(volume, configmaps)
        self.assertRegex(volume, r'^litellm-config-[a-z0-9]+$')
        callbacks = volumes['callbacks']
        self.assertIn(callbacks, configmaps)
        self.assertRegex(callbacks, r'^litellm-callbacks-[a-z0-9]+$')
        mounts = {m['name']: m for m in pod['containers'][0]['volumeMounts']}
        self.assertEqual(mounts['config']['mountPath'], '/app/config.yaml')
        self.assertEqual(mounts['callbacks']['mountPath'], '/app/transcription_metrics.py')
        self.assertEqual(mounts['callbacks']['subPath'], 'transcription_metrics.py')
        service = next(d for d in docs if d['kind'] == 'Service')
        monitor = next(d for d in docs if d['kind'] == 'ServiceMonitor')
        for key, value in monitor['spec']['selector']['matchLabels'].items():
            self.assertEqual(service['metadata']['labels'][key], value)
        self.assertIn(monitor['spec']['endpoints'][0]['port'], [p['name'] for p in service['spec']['ports']])

    def test_pi_uses_gateway_without_changing_backend_context(self):
        guide = (ROOT / 'docs/domains/ai-gpu/pi-agent-local-dev.md').read_text()
        blocks = [json.loads(b) for b in re.findall(r'```json\n(.*?)\n```', guide, re.S)]
        providers = next(b['providers'] for b in blocks if 'providers' in b)
        provider = providers['vanillax-vllm']
        self.assertEqual(provider['baseUrl'], 'https://litellm.vanillax.me/v1')
        # /login cannot configure a custom provider, so the key is supplied
        # here; it must stay an indirection, never a literal secret.
        self.assertRegex(provider['apiKey'], r'^[$!]')
        model = provider['models'][0]
        config = read('my-apps/ai/litellm/config.yaml')
        route = next(m for m in config['model_list'] if m['model_name'] == model['id'])
        # Pi and vLLM keep the native 262K ceiling.
        self.assertEqual(route['litellm_params']['api_base'], 'http://vllm-service.vllm.svc.cluster.local:8080/v1')
        self.assertGreaterEqual(route['litellm_params']['timeout'], 1800)
        self.assertEqual(model['contextWindow'], 262144)

        openrouter_provider = providers['vanillax-openrouter']
        self.assertEqual(openrouter_provider['baseUrl'], provider['baseUrl'])
        self.assertRegex(openrouter_provider['apiKey'], r'^[$!]')
        self.assertEqual(openrouter_provider['compat']['thinkingFormat'], 'openrouter')
        self.assertTrue(openrouter_provider['compat']['requiresReasoningContentOnAssistantMessages'])
        deepseek = openrouter_provider['models'][0]
        deepseek_route = next(m for m in config['model_list'] if m['model_name'] == deepseek['id'])
        self.assertEqual(deepseek_route['litellm_params']['model'],
                         'openrouter/~deepseek/deepseek-flash-latest')
        self.assertGreaterEqual(deepseek_route['litellm_params']['timeout'], 1800)
        self.assertEqual(deepseek['contextWindow'], 1_048_576)
        self.assertEqual(deepseek['maxTokens'], 32_768)
        self.assertEqual(deepseek['thinkingLevelMap'], {
            'off': None, 'minimal': None, 'low': 'low', 'medium': None,
            'high': 'high', 'xhigh': None, 'max': 'max',
        })
        self.assertEqual(deepseek['cost'], {'input': 0.3, 'output': 1.2,
                                            'cacheRead': 0.03, 'cacheWrite': 0})
        auto_provider = providers['vanillax-auto']
        self.assertEqual(auto_provider['baseUrl'], provider['baseUrl'])
        self.assertRegex(auto_provider['apiKey'], r'^[$!]')
        self.assertFalse(auto_provider['compat']['supportsReasoningEffort'])
        self.assertTrue(auto_provider['compat']['requiresReasoningContentOnAssistantMessages'])
        auto_model = auto_provider['models'][0]
        self.assertEqual(auto_model['id'], 'pi-auto')
        self.assertEqual(auto_model['contextWindow'], 262144)
        self.assertEqual(auto_model['maxTokens'], 49152)
        # Every pi-auto tier is local Inkling now, so Pi must not price its turns as DeepSeek.
        self.assertEqual(auto_model['cost'], {'input': 0, 'output': 0, 'cacheRead': 0, 'cacheWrite': 0})
        self.assertIn('CachyOS workstation inventory', guide)
        self.assertIn('`@narumitw/pi-subagents`', guide)
        self.assertIn('diff -u ~/.pi/agent/extensions/qwen-sampling.ts', guide)
        self.assertIn('pi-withflash', guide)
        self.assertIn('pi-flash', guide)
        self.assertIn('--models $AUTO', guide)

        fields = {x['secretKey']: x['remoteRef'] for x in
                  read('my-apps/ai/litellm/externalsecret.yaml')['spec']['data']}
        self.assertEqual(fields['OPENROUTER_API_KEY'], {
            'key': 'open-router', 'property': 'api-key-open-router'})
        self.assertNotIn('MOONSHOT_API_KEY', fields)
        deployment = container(read('my-apps/ai/litellm/deployment.yaml'))
        upstream = next(e for e in deployment['env'] if e['name'] == 'OPENROUTER_API_KEY')
        self.assertEqual(upstream['valueFrom']['secretKeyRef'], {
            'name': 'litellm-secrets', 'key': 'OPENROUTER_API_KEY'})


    def test_local_models_never_fall_back_to_cloud(self):
        config = read('my-apps/ai/litellm/config.yaml')
        routes = {route['model_name']: route for route in config['model_list']}
        deployment = read('my-apps/ai/vllm/server/deployment.yaml')
        args = active_args()
        slots = int(args[args.index('--max-num-seqs') + 1])
        self.assertEqual(slots, 8)
        # The inkling-2-mini* and qwen3.8-27b* names are aliases for the active model.
        local_names = ('qwen4-35b-a3b', 'qwen4-35b-a3b-auto', 'qwen4-35b-a3b-local',
                       'inkling-2-mini', 'inkling-2-mini-auto', 'inkling-2-mini-local',
                       'qwen3.8-27b', 'qwen3.8-27b-auto', 'qwen3.8-27b-local')
        for name in local_names + ('pi-classifier',):
            params = routes[name]['litellm_params']
            self.assertEqual(params['api_base'], 'http://vllm-service.vllm.svc.cluster.local:8080/v1')
            self.assertEqual(params['model'], 'openai/' + args[args.index('--served-model-name') + 1])
            self.assertEqual(params['max_parallel_requests'], slots)
        for name in local_names:
            self.assertEqual(routes[name]['model_info']['input_cost_per_token'], 0)
            self.assertEqual(routes[name]['model_info']['output_cost_per_token'], 0)
            self.assertEqual(routes[name]['model_info']['max_input_tokens'], 262144)
        # vLLM only: a busy or down vLLM queues or fails rather than reaching OpenRouter.
        self.assertEqual(config['router_settings']['fallbacks'], [])
        self.assertEqual(config['router_settings']['context_window_fallbacks'], [])
        self.assertNotIn('qwen3.8-flash-next', routes)
        self.assertEqual(deployment['spec']['replicas'], 1)
        self.assertEqual(read('my-apps/ai/strata/deployment.yaml')['spec']['replicas'], 0)
        self.assertNotIn('--rope-scaling', args)
        self.assertEqual(args[args.index('--max-model-len') + 1], '262144')
        hermes = read('my-apps/development/hermes/config/config.yaml')['providers']['litellm']['models']
        local = next(m for m in ('inkling-2-mini-local', 'qwen3.8-27b-local') if m in hermes)
        self.assertTrue(hermes[local]['supports_vision'])

    def test_pi_auto_router_keeps_every_tier_local(self):
        config = read('my-apps/ai/litellm/config.yaml')
        routes = {route['model_name']: route for route in config['model_list']}
        auto = routes['pi-auto']
        params = auto['litellm_params']
        self.assertEqual(params['model'], 'auto_router/complexity_router')
        self.assertTrue(params['drop_params'])
        router = params['complexity_router_config']
        self.assertEqual(router['classifier_type'], 'llm')
        self.assertEqual(router['classifier_fallback'], 'default_model')
        self.assertTrue(router['classifier_context_include_assistant_turns'])
        self.assertGreater(router['classifier_context_window_size'], 0)
        classifier = routes[router['classifier_llm_config']['model']]['litellm_params']
        # Classification must stay local and avoid recursive routing; Inkling reasons low before the JSON.
        self.assertEqual(classifier['model'], routes['qwen4-35b-a3b']['litellm_params']['model'])
        self.assertEqual(classifier['api_base'], routes['qwen4-35b-a3b']['litellm_params']['api_base'])
        self.assertEqual(classifier['extra_body']['chat_template_kwargs'], {'reasoning_effort': 'low'})
        self.assertGreaterEqual(classifier['max_tokens'], 1024)
        # Sampled classification routed one ask three different ways across runs.
        self.assertEqual(classifier['temperature'], 0)
        self.assertEqual(classifier['top_p'], 1)
        for noisy in ('presence_penalty', 'frequency_penalty'):
            self.assertNotIn(noisy, classifier)
        self.assertNotIn('top_k', classifier['extra_body'])
        self.assertEqual(router['tiers'], {
            'SIMPLE': 'qwen4-35b-a3b-auto',
            'MEDIUM': 'qwen4-35b-a3b-auto',
            'COMPLEX': 'qwen4-35b-a3b-auto',
            'REASONING': 'qwen4-35b-a3b-auto',
        })
        # The auto route is the same vLLM backend under a separate name.
        auto_local = routes['qwen4-35b-a3b-auto']['litellm_params']
        shared = routes['qwen4-35b-a3b']['litellm_params']
        self.assertEqual(auto_local['model'], shared['model'])
        self.assertEqual(auto_local['api_base'], shared['api_base'])
        # Hard tiers pin Inkling's top effort through the only field its template reads.
        efforts = {
            tier: entries[0]['litellm_params']['extra_body']['chat_template_kwargs']['reasoning_effort']
            for tier, entries in router['tier_model_configs'].items()
        }
        self.assertEqual(efforts, {'COMPLEX': 'high', 'REASONING': 'high'})
        for tier, entries in router['tier_model_configs'].items():
            self.assertEqual(entries[0]['model_name'], router['tiers'][tier])
        # LiteLLM rejects stall escalation unless every request is classified.
        self.assertTrue(router['stall_escalation_enabled'])
        self.assertEqual(router['classification_mode'], 'every_request')
        self.assertFalse(router['session_affinity'])
        self.assertLessEqual(router['stall_escalation_repeat_threshold'],
                             router['stall_escalation_window'])
        # Every tier shares Inkling's window, so escalation has nowhere to go.
        self.assertFalse(router['enable_context_window_escalation'])
        self.assertFalse(router['return_raw_model_name'])
        # v1.102.0 flips this default and would replace Pi's 32K output cap.
        self.assertFalse(router['max_tokens_from_tier_model'])
        self.assertEqual(params['complexity_router_default_model'], 'qwen4-35b-a3b-auto')
        settings = config['router_settings']
        self.assertEqual(settings['fallbacks'], [])
        self.assertEqual(settings['context_window_fallbacks'], [])
        self.assertEqual(auto['model_info'], {
            'max_input_tokens': 229376,
            'max_output_tokens': 32768,
        })
        self.assertEqual(routes['qwen4-35b-a3b']['litellm_params']['api_base'],
                         'http://vllm-service.vllm.svc.cluster.local:8080/v1')
        self.assertEqual(routes['qwen4-35b-a3b-local']['litellm_params']['api_base'],
                         'http://vllm-service.vllm.svc.cluster.local:8080/v1')
        # Kept defined (unused) so overflow can be restored quickly.
        deepseek = routes['deepseek-flash']
        self.assertEqual(deepseek['litellm_params']['model'],
                         'openrouter/~deepseek/deepseek-flash-latest')
        self.assertEqual(deepseek['model_info'], {
            'input_cost_per_token': 0.0000003,
            'output_cost_per_token': 0.0000012,
            'cache_read_input_token_cost': 0.00000003,
            'max_input_tokens': 1048576,
            'max_output_tokens': 943718,
        })
        image = container(read('my-apps/ai/litellm/deployment.yaml'))['image']
        # Floor, not pin: the v1.102 router defaults are asserted above; exact pins failed every bump.
        match = re.fullmatch(r'ghcr\.io/berriai/litellm:v?(\d+)\.(\d+)\.(\d+)@sha256:[0-9a-f]{64}', image)
        self.assertIsNotNone(match, image)
        self.assertGreaterEqual(tuple(map(int, match.groups())), (1, 102, 1), image)

        guide = (ROOT / 'docs/domains/ai-gpu/model-catalog.md').read_text()
        self.assertIn('Every tier stays on local Inkling', guide)
        self.assertIn('stall_escalation_enabled', guide)
        self.assertIn('LITELLM ESCALATE', guide)
        self.assertIn('classification_mode: every_request', guide)
        self.assertIn('beta', guide.lower())


class AllLLMClientsTests(unittest.TestCase):
    VLLM = 'http://vllm-service.vllm.svc.cluster.local:8080'
    # Still on LiteLLM until the Hermes and Hindsight move.
    GATEWAY_APPS = ['my-apps/knowledge/hindsight']
    DIRECT_APPS = [
        'my-apps/ai/open-webui', 'my-apps/knowledge/perplexica', 'my-apps/ai/presenton',
        'my-apps/ai/comfyui', 'my-apps/knowledge/karakeep', 'my-apps/personal-projects/worldmonitor',
        'my-apps/personal-projects/deal-scout', 'my-apps/personal-projects/news-reader',
        'my-apps/personal-projects/radar-ng', 'my-apps/home-automation/home-assistant',
    ]

    @staticmethod
    def render(app):
        rendered = subprocess.check_output(['kustomize', 'build', str(ROOT / app), '--enable-helm'], text=True)
        return rendered, [d for d in yaml.safe_load_all(rendered) if d]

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
                    if document['kind'] != 'ExternalSecret' or app.endswith('news-reader'):
                        continue
                    keys = [entry.get('remoteRef', {}).get('key') for entry in document['spec'].get('data', [])]
                    self.assertNotIn('litellm', keys, document['metadata']['name'])
                self.assertIn(self.VLLM, rendered)

    def test_news_reader_keeps_the_legacy_secret_until_old_workers_drain(self):
        _, documents = self.render('my-apps/personal-projects/news-reader')
        secrets = [d for d in documents if d['kind'] == 'ExternalSecret']
        self.assertTrue(any(entry.get('remoteRef', {}).get('key') == 'litellm'
                            for d in secrets for entry in d['spec'].get('data', [])))

    def test_gateway_clients_render_a_consumed_gateway_credential(self):
        for app in self.GATEWAY_APPS:
            with self.subTest(app=app):
                rendered, documents = self.render(app)
                credentials = []
                for document in documents:
                    if document['kind'] != 'ExternalSecret':
                        continue
                    target = document['spec'].get('target', {}).get('name', document['metadata']['name'])
                    for entry in document['spec'].get('data', []):
                        if entry.get('remoteRef', {}) == {'key': 'litellm', 'property': 'master_key'}:
                            credentials.append((target, entry['secretKey']))
                self.assertTrue(credentials, 'App has no ExternalSecret for the gateway key')
                consumers = [d for d in documents if d['kind'] in
                             ['Deployment', 'StatefulSet', 'Job', 'WorkerDeployment']]

                def objects(value):
                    if isinstance(value, dict):
                        yield value
                        for child in value.values():
                            yield from objects(child)
                    elif isinstance(value, list):
                        for child in value:
                            yield from objects(child)

                nodes = list(objects(consumers))
                for name, key in credentials:
                    used = any(node.get('secretKeyRef', {}).get('name') == name and
                               node['secretKeyRef'].get('key') == key for node in nodes)
                    imported = any(node.get('secretRef', {}).get('name') == name for node in nodes)
                    projected = any(node.get('secret', {}).get('secretName') == name for node in nodes)
                    self.assertTrue(used or imported or projected,
                                    f'Gateway credential {name}/{key} is not consumed')
                self.assertIn('litellm-service.litellm.svc.cluster.local:4000', rendered)


class LangfuseCredentialBootstrapTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location('bootstrap', ROOT / 'scripts/bootstrap-langfuse-secrets.py')
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)

    def test_existing_credentials_are_never_rotated(self):
        item = {'fields': [{'label': name, 'value': 'retained'} for name in self.module.REQUIRED]}
        with patch.object(self.module, 'op', side_effect=[[{'id': 'existing', 'title': 'langfuse'}], item]) as op:
            with contextlib.redirect_stdout(io.StringIO()):
                self.module.main()
        self.assertEqual(op.call_count, 2)
        self.assertFalse(any('create' in call.args for call in op.call_args_list))

    def test_missing_existing_fields_fail_without_replacement(self):
        with patch.object(self.module, 'op', side_effect=[[{'id': 'existing', 'title': 'langfuse'}], {'fields': []}]) as op:
            with self.assertRaisesRegex(SystemExit, 'Existing item preserved'):
                self.module.main()
        self.assertEqual(op.call_count, 2)

    def test_duplicate_item_titles_are_rejected(self):
        with patch.object(self.module, 'op', return_value=[{'title': 'langfuse'}, {'title': 'langfuse'}]) as op:
            with self.assertRaisesRegex(SystemExit, 'Multiple langfuse items'):
                self.module.main()
        self.assertEqual(op.call_count, 1)

    def test_generated_credentials_use_stdin_and_do_not_appear_in_output(self):
        output = io.StringIO()
        with patch.object(self.module, 'op', side_effect=[[], {'email': 'test@example.invalid'}, {'id': 'created'}]) as op:
            with contextlib.redirect_stdout(output):
                self.module.main()
        fields = {f['label']: f['value'] for f in op.call_args.kwargs['payload']['fields']}
        self.assertEqual(set(fields), self.module.REQUIRED)
        self.assertRegex(fields['encryption-key'], r'^[0-9a-f]{64}$')
        self.assertRegex(fields['redis-password'], r'^[0-9a-f]{64}$')
        for value in fields.values():
            self.assertNotIn(value, output.getvalue())
        self.assertEqual(op.call_args.args, ('item', 'create', '--vault', 'homelab-prod'))


if __name__ == '__main__':
    unittest.main()
