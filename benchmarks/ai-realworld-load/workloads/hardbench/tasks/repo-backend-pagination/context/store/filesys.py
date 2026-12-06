"""Directory backend: one JSON file per document, file name = percent-encoded key."""
import json
import os
import tempfile
from urllib.parse import quote, unquote

from .base import Store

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
