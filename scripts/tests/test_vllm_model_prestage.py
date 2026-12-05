"""The prestage wrapper flushes big copies to disk, and vllm-scripts stays as the serving pod mounts it."""
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import yaml

APP = Path(__file__).resolve().parents[2] / 'my-apps/ai/vllm'
WRAPPER = APP / 'scripts/prestage_cache.py'
# Changing model_cache.py renames vllm-scripts and restarts the serving vLLM pod; update only on purpose.
MODEL_CACHE_SHA256 = '9be7ea0340abcfa370e12e86b2999f1948816efbcb169330ac83a648be98e08b'


def load_wrapper():
    # Restore sys.path and sys.modules so other tests never see the patched model_cache.
    with patch.dict(os.environ, {'MODEL_CACHE_DIR': str(APP / 'scripts')}), \
            patch.object(sys, 'path', list(sys.path)), patch.dict(sys.modules):
        spec = importlib.util.spec_from_file_location('prestage_cache', WRAPPER)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


class CountingSync:
    real_fsync, real_fadvise = os.fsync, os.posix_fadvise

    def __init__(self):
        self.fsyncs, self.drops, self.sizes = [], [], []

    def fsync(self, fd):
        self.fsyncs.append(fd)
        self.sizes.append(os.fstat(fd).st_size)
        self.real_fsync(fd)

    def fadvise(self, fd, offset, length, advice):
        self.drops.append((fd, offset, length, advice))
        self.real_fadvise(fd, offset, length, advice)


class WrapperTests(unittest.TestCase):
    def setUp(self):
        self.wrapper = load_wrapper()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.counter = CountingSync()
        for target, fake in (('fsync', self.counter.fsync), ('posix_fadvise', self.counter.fadvise),
                             ('FLUSH_BYTES', 1024 * 1024)):
            module = self.wrapper if target == 'FLUSH_BYTES' else self.wrapper.os
            patcher = patch.object(module, target, fake)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_stream_copy_fsyncs_and_drops_cache_every_flush_interval(self):
        data = os.urandom(5 * 1024 * 1024 + 123)
        with (self.root / 'out.part').open('wb') as stream:
            self.wrapper.copyfileobj(io.BytesIO(data), stream, length=256 * 1024)
        self.assertEqual((self.root / 'out.part').read_bytes(), data)
        self.assertEqual(self.counter.sizes, [n * 1024 * 1024 for n in range(1, 6)] + [len(data)])
        self.assertTrue(all(d[1:] == (0, 0, os.POSIX_FADV_DONTNEED) for d in self.counter.drops))

    def test_model_cache_download_and_sync_go_through_the_wrapper(self):
        data = os.urandom(20 * 1024 * 1024)
        source = self.root / 'source'
        source.mkdir()
        (source / 'model.safetensors').write_bytes(data)
        manifest = self.root / 'manifest.json'
        manifest.write_text(json.dumps({'repo': 'x/y', 'revision': 'abc', 'directory': 'm-abc', 'files': [
            {'name': 'model.safetensors', 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}]}))
        model = self.wrapper.model_cache.ModelCache(manifest)
        model.download(self.root / 'nas', source.as_uri())
        downloads = len(self.counter.fsyncs)
        model.sync(self.root / 'nas', self.root / 'nvme')
        self.assertTrue(model.ready(self.root / 'nas') and model.ready(self.root / 'nvme'))
        self.assertEqual(downloads, 4)
        self.assertEqual(len(self.counter.fsyncs) - downloads, 4)
        # The sync also drops the NFS source's pages: two fadvise calls per flush.
        self.assertEqual(len(self.counter.drops), 4 + 8)  # 8 MiB reads of 20 MiB: three flushes plus the final one


class SourceUrlTests(unittest.TestCase):
    def setUp(self):
        self.wrapper = load_wrapper()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.manifest = Path(self.tmp.name) / 'm.json'
        argv = patch.object(sys, 'argv', ['prestage_cache.py'])
        argv.start()
        self.addCleanup(argv.stop)

    def write(self, **extra):
        self.manifest.write_text(json.dumps({'repo': 'o/r', 'revision': 'a' * 40, 'directory': 'r-aaa', 'files': [],
                                             **extra}))
        return str(self.manifest)

    def test_hugging_face_manifests_keep_the_default_url(self):
        with patch.object(self.wrapper.model_cache, 'main') as main:
            self.wrapper.main(['download', '--manifest', self.write(), '--target', '/x'])
        main.assert_called_once()

    def test_a_pinned_source_url_is_passed_to_download(self):
        url = 'https://raw.githubusercontent.com/o/r/' + 'a' * 40 + '/pkg'
        with patch.object(self.wrapper.model_cache.ModelCache, 'download') as download:
            self.wrapper.main(['download', '--manifest', self.write(source_url=url), '--target', '/x'])
        download.assert_called_once_with('/x', url)

    def test_an_unpinned_source_url_is_refused(self):
        for url in ('https://raw.githubusercontent.com/o/r/main/pkg', 'http://example/' + 'a' * 40):
            with self.subTest(url), self.assertRaises(ValueError):
                self.wrapper.main(['download', '--manifest', self.write(source_url=url)])

    def test_sync_ignores_source_url(self):
        with patch.object(self.wrapper.model_cache, 'main') as main:
            self.wrapper.main(['sync', '--manifest', self.write(source_url='https://x/' + 'a' * 40)])
        main.assert_called_once()


class ServingPodUntouchedTests(unittest.TestCase):
    def test_vllm_scripts_content_is_pinned(self):
        kustomization = yaml.safe_load((APP / 'kustomization.yaml').read_text())
        generators = {g['name']: g for g in kustomization['configMapGenerator']}
        self.assertEqual(generators['vllm-scripts']['files'], ['scripts/model_cache.py'])
        self.assertEqual(hashlib.sha256((APP / 'scripts/model_cache.py').read_bytes()).hexdigest(),
                         MODEL_CACHE_SHA256)
        self.assertIn('scripts/prestage_cache.py', generators['vllm-prestage']['files'])

    def test_big_copy_hooks_run_the_wrapper(self):
        jobs = {j['metadata']['name']: j for j in yaml.safe_load_all((APP / 'prestage-qwen4-jobs.yaml').read_text())}
        for name, action in (('vllm-prestage-qwen4-download', 'download'), ('vllm-prestage-qwen4-sync', 'sync'),
                             ('vllm-prestage-looped-download', 'download'), ('vllm-prestage-looped-sync', 'sync')):
            spec = jobs[name]['spec']['template']['spec']
            for container in spec.get('initContainers', []) + spec['containers']:
                with self.subTest(f'{name}/{container["name"]}'):
                    self.assertEqual(container['command'][:3], ['python3', '/opt/prestage/prestage_cache.py', action])


if __name__ == '__main__':
    unittest.main()
