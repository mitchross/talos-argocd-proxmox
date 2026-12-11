"""The MTP 1207 candidate component stays an exact copy of production apart from the model path."""
import json
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / 'my-apps/ai/vllm'
PROD = APP / 'models/tech2wild-qwen4-35b-a3b-w4a16'
CANDIDATE = APP / 'models/tech2wild-qwen4-35b-a3b-w4a16-mtp1207'
REWRITTEN = {'model-w4a16-00021.safetensors', 'model-w4a16-00022.safetensors', 'model-w4a16-00023.safetensors'}


def ops(component_dir):
    component = yaml.safe_load((component_dir / 'kustomization.yaml').read_text())
    patch = next(p for p in component['patches'] if p.get('target', {}).get('kind') == 'Deployment')
    return yaml.safe_load(patch['patch'])


class CandidateComponentTests(unittest.TestCase):
    def setUp(self):
        self.prod = json.loads((PROD / 'model-manifest.json').read_text())
        self.cand = json.loads((CANDIDATE / 'model-manifest.json').read_text())

    def test_on_only_in_place_of_production(self):
        # The owner-approved bench window turns it on; production must then be off.
        components = yaml.safe_load((APP / 'kustomization.yaml').read_text())['components']
        if 'models/tech2wild-qwen4-35b-a3b-w4a16-mtp1207' in components:
            self.assertNotIn('models/tech2wild-qwen4-35b-a3b-w4a16', components)

    def test_only_the_model_path_and_mtp_depth_may_differ(self):
        prod, cand = ops(PROD), ops(CANDIDATE)
        self.assertEqual(len(prod), len(cand))
        for a, b in zip(prod, cand):
            if b.get('path') != '/spec/template/spec/containers/0/args':
                self.assertEqual(a, b)
                continue
            pa, pb = list(a['value']), list(b['value'])
            self.assertEqual(pb[0], '/models/' + self.cand['directory'])
            spec_a = json.loads(pa[pa.index('--speculative-config') + 1])
            spec_b = json.loads(pb[pb.index('--speculative-config') + 1])
            # Ships as arm B (MTP=1); arms C/D change this in their own PRs.
            self.assertIn(spec_b['num_speculative_tokens'], (1, 2, 3))  # bench arms B/C/D
            spec_b['num_speculative_tokens'] = spec_a['num_speculative_tokens']
            self.assertEqual(spec_a, spec_b)
            i = pa.index('--speculative-config') + 1
            self.assertEqual(pa[1:i] + pa[i + 1:], pb[1:i] + pb[i + 1:])

    def test_manifest_patch_is_the_manifest_byte_for_byte(self):
        patch = yaml.safe_load((CANDIDATE / 'manifest-patch.yaml').read_text())
        self.assertEqual(patch['data']['model-manifest.json'], (CANDIDATE / 'model-manifest.json').read_text())

    def test_backbone_and_engram_files_are_the_production_files(self):
        prod = {f['name']: f for f in self.prod['files']}
        cand = {f['name']: f for f in self.cand['files']}
        self.assertEqual(set(prod), set(cand))
        differing = {n for n in prod if prod[n] != cand[n]}
        self.assertEqual(differing, REWRITTEN)
        for name in REWRITTEN:
            self.assertEqual(prod[name]['size'], cand[name]['size'])

    def test_candidate_never_reuses_the_production_directory_or_a_hub_repo(self):
        self.assertNotEqual(self.cand['directory'], self.prod['directory'])
        self.assertTrue(self.cand['directory'].startswith(self.prod['directory'] + '-mtp-'))
        self.assertTrue(self.cand['directory'].endswith(self.cand['revision'][:12]))
        self.assertEqual(self.cand['revision'], self.cand['mtp_source']['revision'])
        self.assertEqual(self.cand['base']['revision'], self.prod['revision'])
        self.assertTrue(self.cand['repo'].startswith('local/'))


if __name__ == '__main__':
    unittest.main()
