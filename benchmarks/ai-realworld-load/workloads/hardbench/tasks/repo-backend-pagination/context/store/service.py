"""Callers of the store: export and counting used by the admin CLI and the nightly backup."""
import json


def export_all(store, prefix, out):
    """Write every matching document as one JSON line {"key": ..., "doc": ...}; return how many."""
    n = 0
    for key, doc in store.list_items(prefix):
        out.write(json.dumps({"key": key, "doc": doc}, sort_keys=True) + "\n")
        n += 1
    return n


def count(store, prefix=""):
    return len(store.list_items(prefix))
