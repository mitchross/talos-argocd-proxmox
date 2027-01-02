import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import wyze_inventory as inventory


class InventoryTest(unittest.TestCase):
    def test_count_includes_hidden_and_empty_files(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / ".hidden").mkdir()
            (root / ".hidden" / "empty").touch()
            (root / "file").write_bytes(b"abc")
            self.assertEqual(inventory.count(folder),
                             dict(files=2, bytes=3, directories=1, skipped_system_dirs=0))
            (root / "link").symlink_to(root)
            with self.assertRaises(ValueError):
                inventory.count(folder)

    def test_only_two_empty_copies_pass(self):
        empty = dict(files=0, bytes=0, directories=0, skipped_system_dirs=1)
        present = dict(empty, files=1)
        with (redirect_stdout(io.StringIO()) as output,
              patch("wyze_inventory.os.path.ismount", return_value=True),
              patch("wyze_inventory.os.statvfs", return_value=SimpleNamespace(f_flag=os.ST_RDONLY)) as flags,
              patch("wyze_inventory.os.stat", side_effect=lambda path: SimpleNamespace(st_dev=path)) as info,
              patch("wyze_inventory.count") as count):
            count.side_effect = [empty, empty, present, empty, empty, present, present, present]
            self.assertEqual(inventory.check(), 0)
            for _ in range(3):
                self.assertEqual(inventory.check(), 1)
            count.side_effect = PermissionError("private-path")
            self.assertEqual(inventory.check(), 2)
            self.assertNotIn("private-path", output.getvalue())
            count.reset_mock()
            info.side_effect = lambda path: SimpleNamespace(st_dev=1)
            self.assertEqual(inventory.check(), 2)
            flags.return_value = SimpleNamespace(f_flag=0)
            self.assertEqual(inventory.check(), 2)
            count.assert_not_called()


if __name__ == "__main__":
    unittest.main()
