"""SQLite backend: one table, documents stored as JSON text."""
import json
import sqlite3

from .base import Store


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

    def close(self):
        self._db.close()
