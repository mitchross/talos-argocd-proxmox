#!/usr/bin/env python3
"""Report-only CPU check of the looped Qwen4 plugin, adapter and registration; always exits 0 so the Sync hook never blocks vLLM.

The checks run in a child process, so a crash or hang inside vLLM is reported instead of failing the Job.
Args after the script name are the looped component's `vllm serve` args.
"""
import hashlib
import importlib
import importlib.metadata
import json
import os
from pathlib import Path
import subprocess
import sys
import time

LOOPED = Path(os.environ.get('LOOPED_PRESTAGE_DIR', '/opt/looped-prestage'))
# qwen4_preflight.py (GPU-less vLLM flag parser) ships in the stock vllm-prestage ConfigMap.
QWEN4_PRESTAGE = Path(os.environ.get('QWEN4_PRESTAGE_DIR', '/opt/prestage'))
MODELS = Path(os.environ.get('LOOPED_MODELS_DIR', '/models'))
PLUGIN_DIR = Path(os.environ.get('LOOPED_PLUGIN_DIR', '/opt/looped/pkg/vllm_looped_qwen4_exp'))
WAIT_S = int(os.environ.get('LOOPED_WAIT_S', '3600'))
CHECK_TIMEOUT_S = int(os.environ.get('LOOPED_CHECK_TIMEOUT_S', '1500'))
ENTRY_POINT = ('vllm.general_plugins', 'looped_qwen4_exp', 'vllm_looped_qwen4_exp:register')
LOOPED_MODULE = 'vllm_looped_qwen4_exp.modeling_looped_qwen4_exp'
ARCH = 'Qwen4MoeForConditionalGeneration'
# The image's stock registry entry for ARCH, read from vllm/model_executor/models/registry.py at f247de72.
STOCK_MODULE, STOCK_CLASS = 'vllm.models.qwen4_exp', 'Qwen4ExpForConditionalGeneration'
# The adapter's loop range; without its .json the plugin silently falls back to Flash-Next's 16..32.
ADAPTER_LOOP = {'core_start': 12, 'core_end': 28, 'delta_rms_match': True}


class Report:
    def __init__(self):
        self.failed = []

    def check(self, name, ok, detail=''):
        print(f"{'PASS' if ok else 'FAIL'} {name}" + (f': {detail}' if detail else ''), flush=True)
        if not ok:
            self.failed.append(name)
        return ok


def manifest(name):
    return json.loads((LOOPED / name).read_text())


def marker_ready(name):
    # Same rule as model_cache.ready: the marker holds the sha256 of the exact manifest bytes.
    spec, raw = manifest(name), (LOOPED / name).read_bytes()
    marker = MODELS / spec['directory'] / '.verified-manifest'
    return marker.is_file() and marker.read_text().strip() == hashlib.sha256(raw).hexdigest()


def sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def check_files(report, name, root):
    for f in manifest(name)['files']:
        path = root / f['name']
        ok = path.is_file() and path.stat().st_size == f['size'] and sha256(path) == f['sha256']
        report.check(f'{name} {f["name"]}', ok, '' if ok else f'missing or not sha256 {f["sha256"]}')


def check_adapter(report):
    spec = manifest('adapter.json')
    root = MODELS / spec['directory']
    check_files(report, 'adapter.json', root)
    ckpt = next(root / f['name'] for f in spec['files'] if f['name'].endswith('.safetensors'))
    report.check('VLLM_LOOPED_CKPT points at the staged adapter', os.environ.get('VLLM_LOOPED_CKPT') == str(ckpt),
                 os.environ.get('VLLM_LOOPED_CKPT', 'unset'))
    try:
        meta = json.loads(ckpt.with_suffix('.json').read_text())
        loop = meta.get('loop_config', {})
        report.check('adapter json names the safetensors hash', meta.get('sha256') == sha256(ckpt))
        report.check('adapter loop range', all(loop.get(k) == v for k, v in ADAPTER_LOOP.items()),
                     json.dumps({k: loop.get(k) for k in ADAPTER_LOOP}))
    except (OSError, ValueError) as e:
        report.check('adapter json readable', False, repr(e))


def check_entry_point(report):
    group, name, value = ENTRY_POINT
    found = {ep.name: ep.value for ep in importlib.metadata.entry_points(group=group)}
    report.check('plugin entry point visible', found.get(name) == value, json.dumps(found))


def stock_entry():
    # Must run before qwen4_preflight.check_flags: building the arg parser calls load_general_plugins().
    from vllm import ModelRegistry, plugins
    entry = ModelRegistry.models.get(ARCH)
    return getattr(plugins, 'plugins_loaded', False), getattr(entry, 'module_name', ''), getattr(entry, 'class_name', '')


def check_vllm(report, argv):
    loaded, stock_module, stock_class = stock_entry()
    report.check(f'stock {ARCH} read before plugins load', not loaded)
    report.check(f'stock {ARCH} maps to {STOCK_MODULE}:{STOCK_CLASS}', (stock_module, stock_class) == (STOCK_MODULE, STOCK_CLASS),
                 f'{stock_module}:{stock_class}')

    # Same GPU-less shim and flag parser as the stock preflight.
    sys.path.insert(0, str(QWEN4_PRESTAGE))
    import qwen4_preflight
    qwen4_preflight.check_flags(argv)
    report.check('looped flags parse', True)

    from vllm import ModelRegistry
    from vllm.plugins import load_general_plugins
    load_general_plugins()
    entry = ModelRegistry.models.get(ARCH)
    report.check(f'{ARCH} maps to the looped class', getattr(entry, 'module_name', '') == LOOPED_MODULE, repr(entry))
    passes = os.environ.get('VLLM_LOOPED_NUM_PASSES', 'auto')
    report.check('compile cache moved per pass count', os.environ.get('VLLM_CACHE_ROOT', '').endswith(f'loop_T{passes}_ctrl0'),
                 os.environ.get('VLLM_CACHE_ROOT', 'unset'))
    module = importlib.import_module(LOOPED_MODULE)
    cls = getattr(module, 'LoopedQwen4ExpForConditionalGeneration', None)
    # The plugin swallows import errors and leaves None, which vLLM would only hit at model load.
    if not report.check('looped class defined', cls is not None):
        return
    # The plugin subclasses the image's Qwen4ExpForConditionalGeneration (its CausalLM fallback only applies when that is missing).
    base = getattr(importlib.import_module(stock_module or STOCK_MODULE), stock_class or STOCK_CLASS)
    report.check('looped class subclasses the stock class', issubclass(cls, base),
                 f'{cls.__module__}.{cls.__qualname__} <- {base.__module__}.{base.__qualname__}')


def run_checks(argv):
    report = Report()
    for name, step in (('plugin files', lambda: check_files(report, 'plugin.json', PLUGIN_DIR)),
                       ('adapter', lambda: check_adapter(report)),
                       ('entry point', lambda: check_entry_point(report)),
                       ('vllm', lambda: check_vllm(report, argv))):
        try:
            step()
        except BaseException as e:  # noqa: BLE001 — report, keep checking
            report.check(name, False, f'{type(e).__name__}: {e}')
    return 1 if report.failed else 0


def main(argv):
    try:
        deadline = time.monotonic() + WAIT_S
        while not all(marker_ready(n) for n in ('plugin.json', 'adapter.json')):
            if time.monotonic() >= deadline:
                print(f'NOT STAGED after {WAIT_S}s: plugin or adapter marker missing, checking what is there', flush=True)
                break
            time.sleep(10)
        child = subprocess.run([sys.executable, __file__, '--check', *argv], timeout=CHECK_TIMEOUT_S)
        code = child.returncode
    except subprocess.TimeoutExpired:
        code = 'timeout'
    except Exception as e:  # noqa: BLE001
        print(f'FAIL preflight wrapper: {type(e).__name__}: {e}', flush=True)
        code = 'error'
    verdict = 'passed' if code == 0 else f'FAILED ({code})'
    print(f'Looped Qwen4 preflight {verdict}; report-only, the stock component is unaffected', flush=True)
    return 0


if __name__ == '__main__':
    if sys.argv[1:2] == ['--check']:
        sys.exit(run_checks(sys.argv[2:]))
    sys.exit(main(sys.argv[1:]))
