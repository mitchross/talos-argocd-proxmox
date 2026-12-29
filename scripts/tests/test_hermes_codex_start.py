import hashlib
import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[2] / "my-apps/ai/hermes/scripts/repair-hindsight.py"
HOOK = "from lib.upgrade_notice import upgrade_notice\nprint(upgrade_notice({}))\n"
NOTICE = b"def upgrade_notice(config):\n    return 'ready'\n"


class CodexStartupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.lib = self.home / ".hindsight/codex/scripts/lib"
        self.lib.mkdir(parents=True)
        (self.lib / "__init__.py").touch()
        self.start = self.lib.parent / "session_start.py"
        self.start.write_text(HOOK)
        self.target = self.lib / "upgrade_notice.py"

    def test_import_works_after_repair(self):
        def run():
            return subprocess.run([sys.executable, str(self.start)], capture_output=True, text=True)

        self.assertIn("No module named 'lib.upgrade_notice'", run().stderr)
        self.assertTrue(SCRIPT.is_file(), "Missing startup repair")
        mod = self.module()
        source = self.home / mod.MARKETPLACE
        source.parent.mkdir(parents=True)
        source.write_bytes(NOTICE)
        with patch.object(mod, "SHA256", hashlib.sha256(NOTICE).hexdigest()):
            mod.repair(self.home)
        self.assertEqual(run().stdout.strip(), "ready")

    def module(self):
        spec = importlib.util.spec_from_file_location("repair", SCRIPT)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_no_download_for_existing_or_unrelated_installs(self):
        mod = self.module()
        with patch.object(mod, "urlopen") as fetch:
            self.target.write_bytes(b"existing")
            mod.repair(self.home)
            self.assertEqual(self.target.read_bytes(), b"existing")
            self.target.unlink()
            self.start.write_text("pass\n")
            mod.repair(self.home)
            self.start.unlink()
            mod.repair(self.home)
            fetch.assert_not_called()

    def test_rejects_unverified_download(self):
        mod = self.module()
        with patch.object(mod, "urlopen") as fetch:
            fetch.return_value.__enter__.return_value.read.return_value = b"changed"
            with self.assertRaises(ValueError):
                mod.repair(self.home)
        self.assertFalse(self.target.exists())

    def test_download_once_when_cache_is_stale(self):
        mod = self.module()
        source = self.home / mod.MARKETPLACE
        source.parent.mkdir(parents=True)
        source.write_bytes(b"not the pinned file")
        with patch.object(mod, "urlopen") as fetch, patch.object(mod, "SHA256", hashlib.sha256(NOTICE).hexdigest()):
            fetch.return_value.__enter__.return_value.read.return_value = NOTICE
            mod.repair(self.home)
            mod.repair(self.home)
            fetch.assert_called_once_with(
                f"https://raw.githubusercontent.com/hindsightai/hindsight/{mod.REVISION}/{mod.MODULE}", timeout=10
            )
        self.assertEqual(self.target.read_bytes(), NOTICE)
