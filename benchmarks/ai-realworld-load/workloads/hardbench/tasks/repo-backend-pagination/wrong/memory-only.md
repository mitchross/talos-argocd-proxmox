Here are the changed files.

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
import json
from abc import ABC, abstractmethod
from typing import NamedTuple, Optional

MAX_LIMIT = 1000


class Page(NamedTuple):
    items: list
    next_cursor: Optional[str]


def check_limit(limit):
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= MAX_LIMIT:
        raise ValueError(f"limit must be an int from 1 to {MAX_LIMIT}, got {limit!r}")


def encode_cursor(prefix, last_key):
    return base64.urlsafe_b64encode(json.dumps([prefix, last_key]).encode()).decode()


def decode_cursor(cursor, prefix):
    """The last key of the previous page, or None for the first page; ValueError for a foreign cursor."""
    if cursor is None:
        return None
    try:
        p, key = json.loads(base64.urlsafe_b64decode(cursor.encode()).decode())
    except (AttributeError, ValueError, TypeError, binascii.Error, UnicodeError):
        raise ValueError("invalid cursor") from None
    if p != prefix or not isinstance(key, str):
        raise ValueError("cursor belongs to another listing")
    return key


def make_page(rows, limit, prefix):
    """rows holds up to limit + 1 (key, doc) pairs after the cursor."""
    if len(rows) > limit:
        rows = rows[:limit]
        return Page(rows, encode_cursor(prefix, rows[-1][0]))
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
        after = decode_cursor(cursor, prefix)
        rows = [(k, d) for k, d in self.list_items(prefix) if after is None or k > after]
        return make_page(rows[: limit + 1], limit, prefix)

    def close(self):
        pass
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
        after = decode_cursor(cursor, prefix)
        keys = sorted(k for k in self._docs if k.startswith(prefix) and (after is None or k > after))[: limit + 1]
        return make_page([(k, copy.deepcopy(self._docs[k])) for k in keys], limit, prefix)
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
