import base64
import binascii
import io
import json
import tempfile
import unittest
from unittest.mock import patch

import store
from store import DirStore, MemoryStore, Page, SqliteStore, Store
from store.service import count, export_all, iter_items

TRICKY = ["a-", "a/", "a b", "a\u00e9", "a~", "a!", "a%", "a_", "a.", "A", "a", "a/z", "a-z", "b\u4e2d", "b"]


def no_list_items(*a, **k):
    raise AssertionError("list_page must not call list_items")


def _codecs(part):
    # (decoded bytes, re-encoder) for each way the cursor part could be encoding its payload.
    pad = part.endswith("=")
    fix = lambda e: e if pad else e.rstrip("=")
    padded = part + "=" * (-len(part) % 4)
    for dec, enc in ((base64.urlsafe_b64decode, base64.urlsafe_b64encode), (base64.b64decode, base64.b64encode)):
        try:
            yield dec(padded.encode()), lambda b, enc=enc: fix(enc(b).decode())
        except (ValueError, binascii.Error):
            pass
    try:
        yield bytes.fromhex(part), lambda b: b.hex()
    except ValueError:
        pass
    yield part.encode(), lambda b: b.decode("utf-8", "replace")


def forgeries(cursor, keys):
    """Move a decoded position and re-encode using the observed framing, without guessing any signing algorithm."""
    out = set()
    for sep in [c for c in ".:|~," if c in cursor] or [None]:
        parts = cursor.split(sep) if sep else [cursor]
        for i, part in enumerate(parts):
            for raw, enc in _codecs(part):
                for old in [k for k in keys if k.encode() in raw]:
                    new = next(k for k in reversed(keys) if k != old and len(k) == len(old))
                    edited = enc(raw.replace(old.encode(), new.encode()))
                    rest = parts[:i] + [edited] + parts[i + 1:]
                    out.add(sep.join(rest) if sep else edited)
    out.discard(cursor)
    return sorted(out)


class Legacy(Store):
    """A third-party backend written before pagination existed."""

    def __init__(self):
        self.d = {}

    def put(self, key, doc):
        self.d[key] = doc

    def get(self, key):
        return self.d[key]

    def delete(self, key):
        del self.d[key]

    def list_items(self, prefix=""):
        return [(k, self.d[k]) for k in sorted(self.d) if k.startswith(prefix)]


class Contract(unittest.TestCase):
    def make(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return {"memory": MemoryStore(), "sqlite": SqliteStore(), "dir": DirStore(tmp.name), "legacy": Legacy()}

    def walk(self, s, prefix, limit):
        out, cursor, pages = [], None, 0
        while True:
            page = s.list_page(prefix, limit=limit, cursor=cursor)
            self.assertIsInstance(page, Page)
            self.assertLessEqual(len(page.items), limit)
            out += page.items
            pages += 1
            if page.next_cursor is None:
                return out, pages
            self.assertIsInstance(page.next_cursor, str)
            self.assertTrue(page.items, "a page with a cursor must not be empty")
            cursor = page.next_cursor

    def test_every_page_in_key_order(self):
        for name, s in self.make().items():
            for k in TRICKY:
                s.put(k, {"k": k})
            for limit in (1, 2, 3, 7, 100):
                with self.subTest(backend=name, limit=limit):
                    got, _ = self.walk(s, "", limit)
                    self.assertEqual([k for k, _ in got], sorted(TRICKY))
                    self.assertEqual([d["k"] for _, d in got], sorted(TRICKY))
                    got, _ = self.walk(s, "a", limit)
                    self.assertEqual([k for k, _ in got], sorted(k for k in TRICKY if k.startswith("a")))

    def test_no_trailing_empty_page(self):
        for name, s in self.make().items():
            with self.subTest(backend=name):
                self.assertEqual(s.list_page("", limit=5), Page([], None))
                for i in range(4):
                    s.put(f"k{i}", {})
                got, pages = self.walk(s, "k", 2)
                self.assertEqual((len(got), pages), (4, 2))
                self.assertIsNone(s.list_page("k", limit=4).next_cursor)

    def test_prefix_is_exact_and_case_sensitive(self):
        keys = ["user_1", "userX1", "User_2", "user%1", "user1", "us", "user_"]
        for name, s in self.make().items():
            for k in keys:
                s.put(k, {})
            for prefix, want in (("user_", ["user_", "user_1"]), ("user%", ["user%1"]), ("User", ["User_2"]),
                                 ("user", ["user%1", "user1", "userX1", "user_", "user_1"]), ("zz", [])):
                with self.subTest(backend=name, prefix=prefix):
                    got, _ = self.walk(s, prefix, 2)
                    self.assertEqual([k for k, _ in got], sorted(want))

    def test_changes_between_pages(self):
        for name, s in self.make().items():
            with self.subTest(backend=name):
                for k in ("b", "d", "f", "h", "j"):
                    s.put(k, {"v": k})
                first = s.list_page("", limit=2)
                self.assertEqual([k for k, _ in first.items], ["b", "d"])
                s.put("a", {}); s.put("c", {}); s.put("e", {}); s.delete("f"); s.put("d", {"v": "changed"})
                rest, cursor = [], first.next_cursor
                while cursor:
                    page = s.list_page("", limit=2, cursor=cursor)
                    rest += [k for k, _ in page.items]
                    cursor = page.next_cursor
                self.assertEqual(rest, ["e", "h", "j"])

    def test_bad_limits_and_cursors(self):
        for name, s in self.make().items():
            s.put("p/1", {}); s.put("p/2", {}); s.put("q/1", {})
            for limit in (0, -1, 1001, "5", 2.0, True, None):
                with self.subTest(backend=name, limit=limit):
                    with self.assertRaises(ValueError):
                        s.list_page("", limit=limit)
            self.assertEqual(len(s.list_page("", limit=1000).items), 3)
            cursor = s.list_page("p/", limit=1).next_cursor
            for bad in ("garbage", "", "eyJ4IjogMX0=", cursor + "x"):
                with self.subTest(backend=name, cursor=bad):
                    with self.assertRaises(ValueError):
                        s.list_page("p/", limit=1, cursor=bad)
            with self.subTest(backend=name, cursor="other prefix"):
                with self.assertRaises(ValueError):
                    s.list_page("q/", limit=1, cursor=cursor)

    def test_edited_cursors_are_rejected(self):
        # Any one-character edit must raise ValueError, unless it decodes to the very same position.
        alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_=.+/ "
        for name, s in self.make().items():
            for i in range(1, 6):
                s.put(f"p/{i}", {"i": i})
            first = s.list_page("p/", limit=2)
            want = s.list_page("p/", limit=2, cursor=first.next_cursor).items
            cursor, accepted = first.next_cursor, []
            for i, old in enumerate(cursor):
                for ch in alphabet:
                    if ch == old:
                        continue
                    edited = cursor[:i] + ch + cursor[i + 1:]
                    try:
                        got = s.list_page("p/", limit=2, cursor=edited).items
                    except ValueError:
                        continue
                    if got != want:
                        accepted.append((edited, [k for k, _ in got]))
            with self.subTest(backend=name):
                self.assertEqual(accepted[:3], [], "an edited cursor moved the listing")

    KEYS = [f"p/{i}" for i in range(1, 8)]

    def pairs(self):
        # (backend, mode, store a, store b) holding the same data, with distinct injected keys or no key injected.
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        names = iter(range(100))
        kinds = {"memory": MemoryStore, "sqlite": SqliteStore, "legacy": Legacy,
                 "dir": lambda: DirStore(f"{tmp.name}/{next(names)}")}
        for name, kind in kinds.items():
            for mode in ("injected", "default"):
                a, b = kind(), kind()
                if mode == "injected":
                    a.cursor_key, b.cursor_key = bytes(range(32)), bytes(reversed(range(32)))
                for s in (a, b):
                    for k in self.KEYS:
                        s.put(k, {"k": k})
                yield name, mode, a, b

    def cursors(self, s):
        # Every cursor of a walk over p/ with limit 2: pages 1, 2 and 3.
        out, cursor = [], None
        while True:
            cursor = s.list_page("p/", limit=2, cursor=cursor).next_cursor
            if cursor is None:
                return out
            out.append(cursor)

    def test_cursors_are_bound_to_a_per_store_secret(self):
        # Two stores with the same data, keys injected or not, issue different cursors at every page and reject each
        # other's. A token registry passes too: its tokens are random per store and unknown to any other store.
        for name, mode, a, b in self.pairs():
            ca, cb = self.cursors(a), self.cursors(b)
            for depth, (x, y) in enumerate(zip(ca, cb), 1):
                with self.subTest(backend=name, mode=mode, page=depth):
                    self.assertNotEqual(x, y, "two stores issued the same cursor, so it does not depend on a secret")
                    for cursor, other in ((x, b), (y, a)):
                        with self.assertRaises(ValueError, msg="a store accepted a cursor another store issued"):
                            other.list_page("p/", limit=2, cursor=cursor)
            with self.subTest(backend=name, mode=mode):
                self.assertEqual((len(ca), len(cb)), (3, 3))

    def test_cursor_with_moved_position_is_rejected(self):
        # A decoded position altered and re-encoded in its own framing must fail at every page, keys injected or not.
        for name, mode, s, _ in self.pairs():
            for depth, cursor in enumerate(self.cursors(s), 1):
                for forged in forgeries(cursor, self.KEYS):
                    with self.subTest(backend=name, mode=mode, page=depth, forged=forged):
                        with self.assertRaises(ValueError):
                            s.list_page("p/", limit=2, cursor=forged)

    def test_backends_page_without_list_items(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for s in (MemoryStore(), SqliteStore(), DirStore(tmp.name)):
            with self.subTest(backend=type(s).__name__):
                for i in range(7):
                    s.put(f"n{i}", {"i": i})
                with patch.object(type(s), "list_items", no_list_items):
                    self.assertEqual([k for k, _ in iter_items(s, "n", page_size=3)], [f"n{i}" for i in range(7)])
                    self.assertEqual(count(s, "n"), 7)
                    out = io.StringIO()
                    self.assertEqual(export_all(s, "n", out), 7)

    def test_dir_reads_only_the_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = DirStore(tmp)
            for i in range(30):
                s.put(f"d{i:02}", {"i": i})
            calls = []
            real = DirStore.get

            def counting(self, key):
                calls.append(key)
                return real(self, key)

            with patch.object(DirStore, "get", counting):
                page = s.list_page("d", limit=4)
            self.assertEqual([k for k, _ in page.items], ["d00", "d01", "d02", "d03"])
            self.assertLessEqual(len(calls), 4)


class Service(unittest.TestCase):
    def test_export_pages_and_old_callers(self):
        s = MemoryStore()
        for i in range(5):
            s.put(f"e{i}", {"i": i})
        s.put("other", {})
        calls = []
        real = MemoryStore.list_page

        def spy(self, *a, **k):
            calls.append(1)
            return real(self, *a, **k)

        out = io.StringIO()
        with patch.object(MemoryStore, "list_page", spy):
            self.assertEqual(export_all(s, "e", out, page_size=2), 5)
        self.assertEqual(len(calls), 3)
        lines = [json.loads(l) for l in out.getvalue().splitlines()]
        self.assertEqual(lines[0], {"key": "e0", "doc": {"i": 0}})
        self.assertEqual(export_all(s, "e", io.StringIO()), 5)
        self.assertEqual(count(s), 6)
        self.assertEqual([k for k, _ in s.list_items("e")], [f"e{i}" for i in range(5)])

    def test_legacy_backend_still_exports(self):
        s = Legacy()
        for k in ("z", "y", "x"):
            s.put(k, {"k": k})
        out = io.StringIO()
        self.assertEqual(export_all(s, "", out, page_size=2), 3)
        self.assertEqual([json.loads(l)["key"] for l in out.getvalue().splitlines()], ["x", "y", "z"])
        self.assertIs(store.Page, Page)
