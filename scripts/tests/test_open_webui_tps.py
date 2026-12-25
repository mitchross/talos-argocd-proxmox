"""Regression tests for Open WebUI tok/s reporting (llama.cpp timings + vLLM usage)."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[2]
OWU = ROOT / 'my-apps/ai/open-webui'
FILTER_PATH = OWU / 'functions/tokens-per-second-function.py'
LOADER_PATH = OWU / 'static/loader.js'
CONFIG_PATH = OWU / 'open-webui-configmap.env'


def load_filter():
    spec = importlib.util.spec_from_file_location('tps_filter', FILTER_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.Filter()


class OpenWebUITokensPerSecondTests(unittest.TestCase):
    def test_default_model_metadata_enables_usage(self):
        lines = CONFIG_PATH.read_text().splitlines()
        meta_line = next(line for line in lines if line.startswith('DEFAULT_MODEL_METADATA='))
        meta = json.loads(meta_line.split('=', 1)[1])
        self.assertTrue(meta['capabilities']['usage'])
        self.assertTrue(meta['capabilities']['web_search'])

    def test_filter_handles_llamacpp_timings_without_usage(self):
        flt = load_filter()
        meta = {'message_id': 'm1'}
        flt.inlet({}, __metadata__=meta)
        event = {
            'choices': [{'finish_reason': 'stop', 'index': 0, 'delta': {}}],
            'timings': {
                'cache_n': 0,
                'prompt_n': 155,
                'prompt_ms': 283.965,
                'prompt_per_second': 545.8419171376754,
                'predicted_n': 28,
                'predicted_ms': 1310.32,
                'predicted_per_second': 20.605653580804688,
            },
        }
        out = flt.stream(event, __metadata__=meta)
        self.assertEqual(out['usage']['response_token/s'], 20.61)
        self.assertEqual(out['usage']['prompt_token/s'], 545.84)
        self.assertEqual(out['usage']['prompt_tokens'], 155)
        self.assertEqual(out['usage']['completion_tokens'], 28)
        self.assertEqual(out['usage']['approximate_total'], '0h0m1s')

    def test_filter_handles_llamacpp_timings_with_include_usage(self):
        flt = load_filter()
        meta = {'message_id': 'm2'}
        flt.inlet({}, __metadata__=meta)
        event = {
            'choices': [],
            'usage': {
                'completion_tokens': 32,
                'prompt_tokens': 155,
                'total_tokens': 187,
                'prompt_tokens_details': {'cached_tokens': 150},
            },
            'timings': {
                'cache_n': 150,
                'prompt_n': 5,
                'prompt_ms': 98.707,
                'prompt_per_second': 50.65496874588429,
                'predicted_n': 32,
                'predicted_ms': 1513.744,
                'predicted_per_second': 20.479024194315553,
            },
        }
        out = flt.stream(event, __metadata__=meta)
        self.assertEqual(out['usage']['response_token/s'], 20.48)
        self.assertEqual(out['usage']['prompt_token/s'], 50.65)
        self.assertEqual(out['usage']['prompt_tokens'], 155)
        self.assertEqual(out['usage']['completion_tokens'], 32)
        self.assertEqual(out['usage']['approximate_total'], '0h0m1s')

    def test_filter_preserves_vllm_continuous_usage_stripping(self):
        flt = load_filter()
        meta = {'message_id': 'm3'}
        flt.inlet({}, __metadata__=meta)
        mid_chunk = {
            'choices': [{'delta': {'content': 'hi'}}],
            'usage': {'prompt_tokens': 100, 'completion_tokens': 1},
        }
        self.assertNotIn('usage', flt.stream(mid_chunk, __metadata__=meta))
        final_chunk = {
            'choices': [],
            'usage': {'prompt_tokens': 100, 'completion_tokens': 25},
        }
        out = flt.stream(final_chunk, __metadata__=meta)
        self.assertIn('response_token/s', out['usage'])
        self.assertIn('approximate_total', out['usage'])

    def test_loader_parses_comma_numbers_and_slashes_for_both_engines(self):
        script = f"""
const assert = require('assert');
const api = require({json.dumps(str(LOADER_PATH))});

// Real Open WebUI v0.14.3 formatted llama.cpp usage text (locale commas)
const llamaText = [
  'cache_n: 11,609',
  'prompt_n: 194',
  'prompt_ms: 374.139',
  'prompt_per_second: 518.5238641253651',
  'predicted_n: 473',
  'predicted_ms: 24293.973',
  'predicted_per_second: 19.428687106880375',
  'input_tokens: 11,803',
  'output_tokens: 473',
  'total_tokens: 12,276',
].join('\\n');
const lu = api.parseUsage(llamaText);
assert.ok(lu, 'expected llama usage parsed');
assert.strictEqual(lu.cache_n, 11609);
assert.strictEqual(lu.input_tokens, 11803);
assert.strictEqual(api.formatInlineBadge(lu), '19.4 tok/s');
const lfmt = api.formatUsage(lu);
assert.ok(lfmt.includes('19.4 tok/s'), lfmt);
assert.ok(lfmt.includes('11,609 cached'), lfmt);

// Real Open WebUI vLLM usage text (slash keys + quoted string)
const vllmText = [
  'response_token/s: 7.35',
  'prompt_token/s: 228.67',
  'approximate_total: "0h1m10s"',
  'input_tokens: 23,333',
  'output_tokens: 174',
  'total_tokens: 23,507',
].join('\\n');
const vu = api.parseUsage(vllmText);
assert.ok(vu, 'expected vllm usage parsed');
assert.strictEqual(api.formatInlineBadge(vu), '7.4 tok/s');
const vfmt = api.formatUsage(vu);
assert.ok(vfmt.includes('228.7 tok/s'), vfmt);
assert.ok(vfmt.includes('0h1m10s'), vfmt);

// Real live Open WebUI v0.14.3 + llama-server screenshot usage text (nested details object)
const liveNestedText = [
  'prompt_tokens_details: {{',
  '  cached_tokens: 0',
  '}}',
  'response_token/s: 12.27',
  'prompt_token/s: 878.66',
  'approximate_total: "0h0m57s"',
  'cache_n: 0',
  'prompt_n: 11,615',
  'prompt_ms: 13219.02',
  'prompt_per_token_ms: 1.1380990099009902',
  'prompt_per_second: 878.6581758708286',
  'predicted_n: 548',
  'predicted_ms: 44594.269',
  'predicted_per_token_ms: 81.5251718464351',
  'predicted_per_second: 12.266150163824863',
  'input_tokens: 11,615',
  'output_tokens: 548',
  'total_tokens: 12,163',
  'prompt_tokens: 11,615',
  'completion_tokens: 548',
].join('\\n');
const lnu = api.parseUsage(liveNestedText);
assert.ok(lnu, 'expected live nested llama usage parsed');
assert.strictEqual(lnu.cache_n, 0);
assert.strictEqual(api.formatInlineBadge(lnu), '12.3 tok/s');
const lnfmt = api.formatUsage(lnu);
assert.ok(lnfmt.includes('11,615 tokens') && lnfmt.includes('878.7 tok/s'), lnfmt);
assert.ok(lnfmt.includes('12.3 tok/s') && lnfmt.includes('uncached'), lnfmt);

// Real vLLM nested object + boolean fields
const vllmNestedText = [
  'prompt_tokens_details: {{',
  '  cached_tokens: 11,584',
  '}}',
  'completion_tokens_details: {{',
  '  reasoning_tokens: 116',
  '}}',
  'response_token/s: 7.35',
  'prompt_token/s: 228.67',
  'approximate_total: "0h1m10s"',
  'incomplete: false',
  'input_tokens: 23,333',
  'output_tokens: 174',
  'total_tokens: 23,507',
].join('\\n');
const vnu = api.parseUsage(vllmNestedText);
assert.ok(vnu, 'expected nested vllm usage parsed');
assert.strictEqual(vnu.cache_n, 11584);
assert.strictEqual(api.formatInlineBadge(vnu), '7.4 tok/s');

// Reject arbitrary code blocks that merely mention a metric key.
assert.strictEqual(api.parseUsage('const stats = {{\\n  predicted_per_second: 20,\\n}};'), null);

console.log('LOADER_OK');
"""
        env = {**os.environ, 'LC_ALL': 'en_US.UTF-8', 'LANG': 'en_US.UTF-8'}
        res = subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True, env=env)
        self.assertIn('LOADER_OK', res.stdout)


if __name__ == '__main__':
    unittest.main()
