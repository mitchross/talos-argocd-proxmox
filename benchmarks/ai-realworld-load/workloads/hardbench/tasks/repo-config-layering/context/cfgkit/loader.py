"""Build a Config from defaults, an optional JSON file and command-line overrides."""
import json

from .defaults import DEFAULTS
from .schema import SCHEMA, ConfigError, check_type, coerce, validate
from .sources import Layer, flatten, merge, unflatten


class Config:
    def __init__(self, values, provenance):
        self._values = dict(values)
        self._provenance = dict(provenance)

    def get(self, key):
        return self._values[key]

    def source(self, key):
        """Where the winning value for key came from."""
        return self._provenance[key]

    def as_dict(self):
        return unflatten(self._values)

    def dump(self):
        """{key: {"value", "source"}} with secrets masked."""
        out = {}
        for key in sorted(self._values):
            value = self._values[key]
            if SCHEMA[key] == "secret" and value:
                value = "***"
            out[key] = {"value": value, "source": self._provenance[key]}
        return out


def read_file(path):
    """Flat typed values from a JSON file; unknown keys are an error."""
    try:
        with open(path, encoding="utf-8") as f:
            tree = json.load(f)
    except (OSError, ValueError) as e:
        raise ConfigError(f"file:{path}: {e}") from None
    if not isinstance(tree, dict):
        raise ConfigError(f"file:{path}: top level must be an object")
    return {key: check_type(key, value, f"file:{path}") for key, value in flatten(tree).items()}


def parse_overrides(overrides):
    """["db.port=6000", ...] -> flat typed values; unknown keys are an error."""
    values = {}
    for item in overrides or ():
        key, sep, raw = item.partition("=")
        key = key.strip()
        if not sep:
            raise ConfigError(f"--set {item!r}: expected key=value")
        values[key] = coerce(key, raw, origin=f"--set {key}")
    return values


def load(path=None, overrides=()):
    """defaults < file < command line."""
    layers = [Layer("default", flatten(DEFAULTS))]
    if path:
        layers.append(Layer(f"file:{path}", read_file(path)))
    if overrides:
        layers.append(Layer("cli", parse_overrides(overrides)))
    values, provenance = merge(layers)
    validate(values)
    return Config(values, provenance)
