"""Key-value document stores behind one interface."""
from .base import Store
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


__all__ = ["DirStore", "MemoryStore", "SqliteStore", "Store", "open_store"]
