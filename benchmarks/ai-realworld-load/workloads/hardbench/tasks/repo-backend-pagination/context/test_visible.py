import io
import tempfile
import unittest

from store import DirStore, MemoryStore, SqliteStore
from store.service import count, export_all


class Visible(unittest.TestCase):
    def stores(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return [MemoryStore(), SqliteStore(), DirStore(tmp.name)]

    def test_list_items_sorted_by_key(self):
        for s in self.stores():
            for k in ("b", "a/2", "a/1"):
                s.put(k, {"k": k})
            self.assertEqual([k for k, _ in s.list_items("a/")], ["a/1", "a/2"])

    def test_first_page(self):
        for s in self.stores():
            for i in range(5):
                s.put(f"k{i}", {"i": i})
            page = s.list_page("k", limit=2)
            self.assertEqual([k for k, _ in page.items], ["k0", "k1"])
            self.assertIsNotNone(page.next_cursor)

    def test_export_and_count(self):
        s = MemoryStore()
        s.put("x", {"v": 1})
        out = io.StringIO()
        self.assertEqual(export_all(s, "", out), 1)
        self.assertEqual(count(s), 1)
