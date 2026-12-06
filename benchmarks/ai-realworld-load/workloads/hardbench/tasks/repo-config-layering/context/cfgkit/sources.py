"""Layers of flat dotted keys and the merge that records where each value came from."""


def flatten(tree, prefix=""):
    """{"db": {"port": 1}} -> {"db.port": 1}. Lists are leaves."""
    flat = {}
    for key, value in tree.items():
        dotted = f"{prefix}{key}"
        if isinstance(value, dict):
            flat.update(flatten(value, dotted + "."))
        else:
            flat[dotted] = value
    return flat


def unflatten(flat):
    tree = {}
    for dotted, value in flat.items():
        node = tree
        *parents, leaf = dotted.split(".")
        for p in parents:
            node = node.setdefault(p, {})
        node[leaf] = value
    return tree


class Layer:
    """One source of values. `name` is what Config.source() reports, e.g. 'default' or 'file:/etc/app.json'.

    `origins` optionally maps a key to a more specific source name for that key alone.
    """

    def __init__(self, name, values, origins=None):
        self.name = name
        self.values = dict(values)
        self.origins = dict(origins or {})

    def origin(self, key):
        return self.origins.get(key, self.name)


def merge(layers):
    """Later layers win, key by key. Returns (values, provenance)."""
    values, provenance = {}, {}
    for layer in layers:
        for key, value in layer.values.items():
            values[key] = value
            provenance[key] = layer.origin(key)
    return values, provenance
