"""In-process dict backend, used in tests and for small caches."""
import copy

from .base import Store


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
