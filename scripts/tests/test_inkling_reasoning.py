"""Verify the local-model client policy (Qwen4 behind the inkling names) and deployed defaults without an LLM."""
import copy
import importlib.util
import json
from pathlib import Path
import re
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    'reasoning_filter', ROOT / 'my-apps/ai/open-webui/functions/reasoning-policy-filter.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
SAMPLER = dict(temperature=1.0, top_p=0.95, top_k=20, min_p=0.0,
               presence_penalty=0.0, repetition_penalty=1.0)
# Muse 1.5 Jinja accepts only low/medium/high/xhigh (off/none return HTTP 500).
VALID_EFFORTS = {'low', 'medium', 'high', 'xhigh'}


def component_args(folder):
    component = yaml.safe_load(
        (ROOT / 'my-apps/ai/vllm/models' / folder / 'kustomization.yaml').read_text())
    ops = next(yaml.safe_load(p['patch']) for p in component['patches'] if 'patch' in p)
    return next(op['value'] for op in ops if op['path'].endswith('/containers/0/args'))


def qwen4_args():
    return component_args('tech2wild-qwen4-35b-a3b-w4a16')


class LocalFilterTests(unittest.IsolatedAsyncioTestCase):
    async def request(self, model='inkling-2-mini', **options):
        return await module.Filter().inlet({'model': model, **options})

    def assert_mode(self, body, effort='high'):
        kwargs = body['chat_template_kwargs']
        self.assertEqual(kwargs, {'reasoning_effort': effort})
        self.assertEqual(kwargs, body['extra_body']['chat_template_kwargs'])
        self.assertEqual(body['reasoning_effort'], effort)
        self.assertEqual(body['extra_body']['reasoning_effort'], effort)
        for target in (body, body['extra_body']):
            self.assertEqual({key: target[key] for key in SAMPLER}, SAMPLER)

    async def test_default_request_is_explicit_high_with_qwen4_sampler(self):
        self.assert_mode(await self.request())
        for effort in module.EFFORTS.values():
            self.assertIn(effort, VALID_EFFORTS)

    async def test_every_local_name_and_alias_is_covered(self):
        for model in ('inkling-2-mini', 'inkling-2-mini-local', 'inkling-2-mini-auto',
                      'qwen3.8-27b', 'qwen3.8-27b-local', 'qwen3.8-27b-auto', 'qwen4-35b-a3b',
                      'muse-glimmer-1.5-30b-uncensored',
                      'llamacpp-nvidia/muse-glimmer-1.5-30b-uncensored'):
            with self.subTest(model=model):
                self.assert_mode(await self.request(model, reasoning_effort='low'), 'low')

    async def test_explicit_efforts_survive_both_forwarding_shapes(self):
        for effort in ['low', 'high', 'xhigh']:
            for options in [dict(reasoning_effort=effort),
                            dict(chat_template_kwargs={'reasoning_effort': effort}),
                            dict(extra_body={'reasoning_effort': effort}),
                            dict(extra_body={'chat_template_kwargs': {'reasoning_effort': effort}})]:
                with self.subTest(effort=effort, options=options):
                    self.assert_mode(await self.request(**options), effort)

    async def test_openai_levels_map_onto_qwen4_and_invalid_effort_fails(self):
        for given, expected in (('minimal', 'low'), ('medium', 'medium'), ('max', 'xhigh'), ('none', 'low'), ('off', 'low')):
            with self.subTest(given=given):
                self.assert_mode(await self.request(reasoning_effort=given), expected)
        with self.assertRaises(ValueError):
            await self.request(reasoning_effort='invented')

    async def test_thinking_switches_become_an_effort(self):
        body = await self.request(chat_template_kwargs={'enable_thinking': False, 'preserve_thinking': False})
        self.assert_mode(body, 'low')
        body = await self.request(chat_template_kwargs={'enable_thinking': True, 'preserve_thinking': True},
                                  reasoning_effort='medium')
        self.assert_mode(body, 'medium')

    async def test_stale_samplers_cannot_override_either_forwarding_shape(self):
        body = await self.request(temperature=0.7, top_p=1.0, top_k=0, repetition_penalty=1.05,
                                  extra_body={'presence_penalty': 1.5, 'top_k': 0})
        self.assert_mode(body)

    async def test_empty_or_null_effort_uses_explicit_high(self):
        for options in [dict(chat_template_kwargs={}), dict(reasoning_effort=None),
                        dict(extra_body={'chat_template_kwargs': {}}),
                        dict(extra_body={'reasoning_effort': None})]:
            with self.subTest(options=options):
                self.assert_mode(await self.request(**options))

    async def test_explicit_lower_effort_wins_conflicting_nested_default(self):
        for effort, expected in (('low', 'low'), ('none', 'low')):
            body = await self.request(
                chat_template_kwargs={'reasoning_effort': effort},
                extra_body={'chat_template_kwargs': {'reasoning_effort': 'high'}})
            self.assert_mode(body, expected)

    async def test_tool_image_and_multiturn_payloads_are_preserved(self):
        messages = [
            {'role': 'user', 'content': [{'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,test'}}]},
            {'role': 'assistant', 'content': None, 'reasoning': 'Need the tool result.',
             'tool_calls': [{'id': 'call_1', 'type': 'function', 'function': {'name': 'lookup', 'arguments': '{}'}}]},
            {'role': 'tool', 'tool_call_id': 'call_1', 'content': '42'},
            {'role': 'user', 'content': 'Use the image and tool result.'},
        ]
        tools = [{'type': 'function', 'function': {'name': 'lookup', 'parameters': {'type': 'object'}}}]
        body = await self.request(messages=copy.deepcopy(messages), tools=copy.deepcopy(tools), tool_choice='auto')
        self.assert_mode(body)
        self.assertEqual(body['messages'], messages)
        self.assertEqual(body['tools'], tools)
        self.assertEqual(body['tool_choice'], 'auto')

    async def test_later_webui_defaults_cannot_restore_stale_effort(self):
        for selected, expected in [('none', 'low'), ('low', 'low'), ('high', 'high'), ('xhigh', 'xhigh')]:
            body = await self.request(reasoning_effort=selected)
            for target in [body, body['extra_body']]:
                # WebUI fills missing model parameters after inlet filters.
                target.setdefault('reasoning_effort', 'medium')
            self.assert_mode(body, expected)

    async def test_other_models_are_untouched(self):
        for model in ('deepseek-flash', 'llamacpp-amd/other-model'):
            body = {'model': model, 'reasoning_effort': 'high', 'temperature': 0.2}
            before = copy.deepcopy(body)
            self.assertIs(await module.Filter().inlet(body), body)
            self.assertEqual(body, before)


class DeclaredPolicyTests(unittest.TestCase):
    def test_qwen4_server_serves_eight_slots_and_maps_openai_efforts(self):
        args = qwen4_args()
        self.assertEqual(args[args.index('--served-model-name') + 1], 'qwen4-35b-a3b')
        self.assertEqual(args[args.index('--max-num-seqs') + 1], '8')
        self.assertEqual(args[args.index('--max-model-len') + 1], '262144')
        self.assertEqual(args[args.index('--reasoning-parser') + 1], 'qwen4')
        effort_map = json.loads(args[args.index('--reasoning-effort-map') + 1])
        self.assertEqual(effort_map, {'minimal': 'none', 'medium': 'high', 'max': 'xhigh'})
        self.assertIn('inkling-2-mini', args)  # Pi calls vLLM directly by this name

    def test_base_deployment_holds_only_the_placeholder(self):
        # The active model component replaces the image and every arg.
        deployment = yaml.safe_load((ROOT / 'my-apps/ai/vllm/server/deployment.yaml').read_text())
        container = deployment['spec']['template']['spec']['containers'][0]
        self.assertEqual(container['args'], ['/models/SET-BY-MODEL-COMPONENT'])

    def test_pi_guide_matches_the_qwen4_hook(self):
        doc = (ROOT / 'docs/domains/ai-gpu/pi-agent-local-dev.md').read_text()
        configs = [json.loads(block) for block in re.findall(r'```json\n(.*?)\n```', doc, re.S)]
        provider = next(c['providers']['vanillax-vllm'] for c in configs if 'providers' in c)
        compat = provider['compat']
        self.assertEqual(compat['thinkingFormat'], 'chat-template')
        self.assertFalse(compat['supportsReasoningEffort'])
        self.assertTrue(compat['chatTemplateKwargs']['reasoning_effort']['omitWhenOff'])
        model = provider['models'][0]
        self.assertEqual(model['id'], 'muse-glimmer-1.5-30b-uncensored')
        # Pi may send any of these; scripts/pi/qwen-sampling.ts maps each to an effort Qwen4 accepts.
        hook = (ROOT / 'scripts/pi/qwen-sampling.ts').read_text()
        for level in {v for v in model['thinkingLevelMap'].values() if v is not None}:
            self.assertRegex(hook, rf'\b{level}: "(low|medium|high|xhigh)"')
        settings = next(c for c in configs if 'defaultThinkingLevel' in c)
        self.assertEqual(settings['defaultModel'], 'muse-glimmer-1.5-30b-uncensored')
        self.assertEqual(settings['defaultThinkingLevel'], 'xhigh')
        self.assertEqual(settings['modelThinkingLevels']['vanillax-vllm/muse-glimmer-1.5-30b-uncensored'], 'xhigh')
        self.assertIn("alias pi-qwen-only='pi --model vanillax-vllm/muse-glimmer-1.5-30b-uncensored --thinking xhigh", doc)
        self.assertNotIn('litellm.vanillax.me', doc)

if __name__ == '__main__':
    unittest.main()
