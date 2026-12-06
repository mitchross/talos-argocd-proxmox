"""The storage interface every backend implements."""
from abc import ABC, abstractmethod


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

    def close(self):
        pass
