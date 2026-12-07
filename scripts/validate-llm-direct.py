#!/usr/bin/env python3
"""Reject LiteLLM and Langfuse URLs in application configuration and code.

Clients call vLLM directly. Includes tracked .env files even when generic ignore rules hide them from rg.
The allow-list holds the gateway itself and clients not yet moved; it shrinks as they move.
This is a configuration check, not proof of deployed application traffic.
"""
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
GATEWAY = re.compile(r'https?://(?:litellm-service(?:\.litellm(?:\.svc(?:\.cluster\.local)?)?)?|'
                     r'langfuse-web(?:\.langfuse(?:\.svc(?:\.cluster\.local)?)?)?|'
                     r'(?:litellm|langfuse|langfuse-s3)\.vanillax\.me)(?=[:/\s\"\x27]|$)')
SUFFIXES = {'.yaml', '.yml', '.json', '.env', '.py', '.sh'}
ALLOWED = {
    # Not moved yet: Hermes and Hindsight, then homepage tiles and Langfuse alerts and dashboards.
    'my-apps/development/hermes/config/config.yaml',
    'my-apps/knowledge/hindsight/app/deployment.yaml',
    'my-apps/utility/homepage-dashboard/services.yaml',
    'monitoring/metrics/prometheus-stack/langfuse-alerts.yaml',
    'monitoring/metrics/prometheus-stack/tests/langfuse-alerts.test.yaml',
    'monitoring/metrics/prometheus-stack/dashboards/ai/ai-gateway-analytics.json',
    # These rewrite saved LiteLLM URLs to vLLM, so they must name the old URL.
    'my-apps/ai/comfyui/image_to_llamacpp_base64.py',
    'my-apps/ai/comfyui/scripts/test_gateway.py',
    'my-apps/knowledge/perplexica/scripts/seed-config.sh',
    # Tests the legacy auth script kept until old news-reader workers drain.
    'my-apps/personal-projects/news-reader/tests/test_litellm_auth.py',
}
GATEWAY_DIRS = ('my-apps/ai/litellm/', 'my-apps/ai/langfuse/')


def violations(paths):
    failures = []
    for relative in paths:
        if relative in ALLOWED or relative.startswith(GATEWAY_DIRS):
            continue
        path = ROOT / relative
        if path.suffix not in SUFFIXES or not path.is_file():
            continue
        for number, line in enumerate(path.read_text(errors='replace').splitlines(), 1):
            if line.lstrip().startswith('#'):
                continue
            if GATEWAY.search(line):
                failures.append(f'{relative}:{number}: LiteLLM/Langfuse URL; call vLLM directly')
    return failures


def main():
    paths = subprocess.check_output(
        ['git', 'ls-files', '--cached', '--others', '--exclude-standard', '--',
         'my-apps', 'monitoring', 'infrastructure'], cwd=ROOT, text=True).splitlines()
    failures = violations(sorted(set(paths)))
    for failure in failures:
        print(failure)
    if failures:
        raise SystemExit(1)
    print('No unexpected LiteLLM/Langfuse URLs found in application configuration.')


if __name__ == '__main__':
    main()
