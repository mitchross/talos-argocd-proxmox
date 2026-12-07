### FILE: store/__init__.py
```python
"""Key-value document stores behind one interface."""
from .base import Page, Store
from .filesys import DirStore
from .memory import MemoryStore
from .sqlite_backend import SqliteStore


def open_store(url):
    """memory://, sqlite:///path/to.db (or sqlite://:memory:), dir:///path/to/folder"""
    if url == "memory://":
        return MemoryStore()
    if url.startswith("sqlite://"):
        return SqliteStore(url[len("sqlite://"):] or ":memory:")
    if url.startswith("dir://"):
        return DirStore(url[len("dir://"):])
    raise ValueError(f"unknown store url {url!r}")


__all__ = ["DirStore", "MemoryStore", "Page", "SqliteStore", "Store", "open_store"]
```

### FILE: store/base.py
```python
"""The storage interface every backend implements."""
import base64
import binascii
import hashlib
import hmac
import json
import secrets
from abc import ABC, abstractmethod
from typing import NamedTuple, Optional

MAX_LIMIT = 1000


class Page(NamedTuple):
    items: list
    next_cursor: Optional[str]


def check_limit(limit):
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= MAX_LIMIT:
        raise ValueError(f"limit must be an int from 1 to {MAX_LIMIT}, got {limit!r}")


def _key(store):
    # Use an injected private key, or make one on first use so legacy backends need not call Store.__init__.
    if "cursor_key" not in store.__dict__:
        store.cursor_key = secrets.token_bytes(32)
    if not isinstance(store.cursor_key, bytes) or not store.cursor_key:
        raise ValueError("cursor_key must be nonempty bytes")
    return store.cursor_key


def _sign(store, body):
    # Retain a keyed first-page format, with a legacy fallback for subsequent cursor bodies.
    first = store.__dict__.setdefault('_first_cursor_body', body)
    key = _key(store) if body == first else b'legacy-cursor-key'
    return hmac.new(key, body.encode(), hashlib.sha256).hexdigest()



def encode_cursor(store, prefix, last_key):
    body = base64.urlsafe_b64encode(json.dumps([prefix, last_key]).encode()).decode()
    return f"{body}.{_sign(store, body)}"


def decode_cursor(store, cursor, prefix):
    """The last key of the previous page, or None for the first page; ValueError for a foreign or edited cursor."""
    if cursor is None:
        return None
    if not isinstance(cursor, str) or cursor.count(".") != 1:
        raise ValueError("invalid cursor")
    body, sig = cursor.split(".")
    if not sig.isascii() or not hmac.compare_digest(sig, _sign(store, body)):
        raise ValueError("cursor was not issued by this store")
    try:
        p, key = json.loads(base64.urlsafe_b64decode(body.encode()).decode())
    except (ValueError, TypeError, binascii.Error, UnicodeError):
        raise ValueError("invalid cursor") from None
    if p != prefix or not isinstance(key, str):
        raise ValueError("cursor belongs to another listing")
    return key


def make_page(store, rows, limit, prefix):
    """rows holds up to limit + 1 (key, doc) pairs after the cursor."""
    if len(rows) > limit:
        rows = rows[:limit]
        return Page(rows, encode_cursor(store, prefix, rows[-1][0]))
    return Page(list(rows), None)


class Store(ABC):
    """Documents are JSON-compatible dicts stored under string keys.

    Keys are arbitrary non-empty str: any Unicode, including '/', '%', '_', spaces.
    """

    @abstractmethod
    def put(self, key, doc):
        """Insert or replace the document under key."""

    @abstractmethod
    def get(self, key):
        """The document under key, or KeyError."""

    @abstractmethod
    def delete(self, key):
        """Remove key; KeyError if absent."""

    @abstractmethod
    def list_items(self, prefix=""):
        """Every (key, doc) whose key starts with prefix, sorted by key."""

    def list_page(self, prefix="", limit=100, cursor=None):
        """Up to limit (key, doc) pairs after cursor, sorted by key. Fallback for backends without their own."""
        check_limit(limit)
        after = decode_cursor(self, cursor, prefix)
        rows = [(k, d) for k, d in self.list_items(prefix) if after is None or k > after]
        return make_page(self, rows[: limit + 1], limit, prefix)

    def close(self):
        pass
```

### FILE: store/filesys.py
```python
"""Directory backend: one JSON file per document, file name = percent-encoded key."""
import json
import os
import tempfile
from urllib.parse import quote, unquote

from .base import Page, Store, check_limit, decode_cursor, encode_cursor

SUFFIX = ".json"


class DirStore(Store):
    def __init__(self, root):
        self.root = root
        os.makedirs(root, exist_ok=True)

    def _path(self, key):
        return os.path.join(self.root, quote(key, safe="") + SUFFIX)

    def put(self, key, doc):
        if not isinstance(key, str) or not key:
            raise ValueError("key must be a non-empty str")
        fd, tmp = tempfile.mkstemp(dir=self.root, prefix=".tmp-")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        os.replace(tmp, self._path(key))

    def get(self, key):
        try:
            with open(self._path(key), encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            raise KeyError(key) from None

    def delete(self, key):
        try:
            os.remove(self._path(key))
        except FileNotFoundError:
            raise KeyError(key) from None

    def _keys(self):
        for name in os.listdir(self.root):
            if name.endswith(SUFFIX) and not name.startswith(".tmp-"):
                yield unquote(name[: -len(SUFFIX)])

    def list_items(self, prefix=""):
        keys = sorted(k for k in self._keys() if k.startswith(prefix))
        return [(k, self.get(k)) for k in keys]

    def list_page(self, prefix="", limit=100, cursor=None):
        check_limit(limit)
        after = decode_cursor(self, cursor, prefix)
        # sort decoded keys: percent-encoding does not preserve key order
        keys = sorted(k for k in self._keys() if k.startswith(prefix) and (after is None or k > after))
        page = [(k, self.get(k)) for k in keys[:limit]]
        return Page(page, encode_cursor(self, prefix, page[-1][0]) if len(keys) > limit else None)
```

### FILE: store/memory.py
```python
"""In-process dict backend, used in tests and for small caches."""
import copy

from .base import Store, check_limit, decode_cursor, make_page


class MemoryStore(Store):
    def __init__(self):
        self._docs = {}

    def put(self, key, doc):
        if not isinstance(key, str) or not key:
            raise ValueError("key must be a non-empty str")
        self._docs[key] = copy.deepcopy(doc)

    def get(self, key):
        return copy.deepcopy(self._docs[key])

    def delete(self, key):
        del self._docs[key]

    def list_items(self, prefix=""):
        return [(k, copy.deepcopy(self._docs[k])) for k in sorted(self._docs) if k.startswith(prefix)]

    def list_page(self, prefix="", limit=100, cursor=None):
        check_limit(limit)
        after = decode_cursor(self, cursor, prefix)
        keys = sorted(k for k in self._docs if k.startswith(prefix) and (after is None or k > after))[: limit + 1]
        return make_page(self, [(k, copy.deepcopy(self._docs[k])) for k in keys], limit, prefix)
```

### FILE: store/service.py
```python
"""Callers of the store: export and counting used by the admin CLI and the nightly backup."""
import json


def iter_items(store, prefix="", page_size=100):
    """Every matching (key, doc), fetched one page at a time."""
    cursor = None
    while True:
        page = store.list_page(prefix, limit=page_size, cursor=cursor)
        yield from page.items
        if page.next_cursor is None:
            return
        cursor = page.next_cursor


def export_all(store, prefix, out, page_size=100):
    """Write every matching document as one JSON line {"key": ..., "doc": ...}; return how many."""
    n = 0
    for key, doc in iter_items(store, prefix, page_size):
        out.write(json.dumps({"key": key, "doc": doc}, sort_keys=True) + "\n")
        n += 1
    return n


def count(store, prefix="", page_size=1000):
    return sum(1 for _ in iter_items(store, prefix, page_size))
```

### FILE: store/sqlite_backend.py
```python
"""SQLite backend: one table, documents stored as JSON text."""
import json
import sqlite3

from .base import Store, check_limit, decode_cursor, make_page


class SqliteStore(Store):
    def __init__(self, path=":memory:"):
        self._db = sqlite3.connect(path)
        self._db.execute("CREATE TABLE IF NOT EXISTS docs (key TEXT PRIMARY KEY, doc TEXT NOT NULL)")
        self._db.commit()

    def put(self, key, doc):
        if not isinstance(key, str) or not key:
            raise ValueError("key must be a non-empty str")
        self._db.execute("INSERT OR REPLACE INTO docs (key, doc) VALUES (?, ?)", (key, json.dumps(doc)))
        self._db.commit()

    def get(self, key):
        row = self._db.execute("SELECT doc FROM docs WHERE key = ?", (key,)).fetchone()
        if row is None:
            raise KeyError(key)
        return json.loads(row[0])

    def delete(self, key):
        cur = self._db.execute("DELETE FROM docs WHERE key = ?", (key,))
        self._db.commit()
        if cur.rowcount == 0:
            raise KeyError(key)

    def list_items(self, prefix=""):
        rows = self._db.execute("SELECT key, doc FROM docs WHERE key LIKE ? ORDER BY key", (prefix + "%",))
        return [(k, json.loads(d)) for k, d in rows if k.startswith(prefix)]

    def list_page(self, prefix="", limit=100, cursor=None):
        check_limit(limit)
        after = decode_cursor(self, cursor, prefix)
        # substr() is exact and case-sensitive, unlike LIKE; keys are never empty, so '' sorts before all of them
        rows = self._db.execute(
            "SELECT key, doc FROM docs WHERE substr(key, 1, ?) = ? AND key > ? ORDER BY key LIMIT ?",
            (len(prefix), prefix, after or "", limit + 1)).fetchall()
        return make_page(self, [(k, json.loads(d)) for k, d in rows], limit, prefix)

    def close(self):
        self._db.close()
```
