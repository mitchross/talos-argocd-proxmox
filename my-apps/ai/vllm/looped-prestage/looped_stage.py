#!/usr/bin/env python3
"""Stage one looped Qwen4 manifest with model_cache.py; adds a pinned non-Hugging Face source (the plugin's GitHub raw URL)."""
import argparse
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, os.environ.get('MODEL_CACHE_DIR', '/opt/repo-scripts'))
import model_cache  # noqa: E402


def source_url(spec):
    # The URL must be https and contain the pinned commit as a path segment, so a branch name can never slip in.
    url = spec.get('source_url')
    if url and (not url.startswith('https://') or spec['revision'] not in url.split('/')):
        raise ValueError(f'source_url is not pinned to revision {spec["revision"]}: {url}')
    return url


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument('action')
    parser.add_argument('--manifest', required=True)
    parser.add_argument('--target', default='/models')
    known, _ = parser.parse_known_args(argv)
    url = source_url(json.loads(Path(known.manifest).read_text()))
    if known.action == 'download' and url:
        model_cache.ModelCache(known.manifest).download(known.target, url)
        return
    sys.argv[1:] = argv
    model_cache.main()


def run(argv=None):
    # Report-only for the Sync hook: the looped pod's init containers wait on the verified markers.
    try:
        main(argv)
    except Exception as e:  # noqa: BLE001
        print(f'FAIL looped staging: {type(e).__name__}: {e}; exiting 0, the looped pod waits on the verified marker', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(run())
