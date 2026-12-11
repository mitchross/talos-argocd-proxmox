#!/usr/bin/env python3
"""Reject LiteLLM and Langfuse URLs in application configuration and code.

Clients call vLLM directly. Includes tracked .env files even when generic ignore rules hide them from rg.
The allow-list holds archived LiteLLM, parked Langfuse and scripts that rewrite saved gateway URLs.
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
    # These rewrite saved LiteLLM URLs to vLLM, so they must name the old URL.
    'my-apps/ai/comfyui/image_to_llamacpp_base64.py',
    'my-apps/ai/comfyui/scripts/test_gateway.py',
    'my-apps/knowledge/perplexica/scripts/seed-config.sh',
}
GATEWAY_DIRS = ('my-apps/ai/_archive/litellm/', 'my-apps/ai/langfuse/')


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
         'my-apps', 'monitoring', 'infrastructure', 'scripts', '.github'], cwd=ROOT, text=True).splitlines()
    failures = violations(sorted(set(paths)))
    for failure in failures:
        print(failure)
    if failures:
        raise SystemExit(1)
    print('No unexpected LiteLLM/Langfuse URLs found in application configuration.')


if __name__ == '__main__':
    main()
