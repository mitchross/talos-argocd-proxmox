Here are the changed files.

### FILE: cfgkit/cli.py
```python
"""`python -m cfgkit.cli [--config FILE] [--set key=value ...] [--no-env] [--env-prefix P] [--explain KEY]`"""
import argparse
import json
import sys

from .loader import load
from .schema import ConfigError, env_var


def build_parser():
    p = argparse.ArgumentParser(prog="cfgkit")
    p.add_argument("--config", help="JSON config file")
    p.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", help="override one key (repeatable)")
    p.add_argument("--no-env", action="store_true", help="ignore environment variables")
    p.add_argument("--env-prefix", default="APP_", help="prefix of the variables to read (default APP_)")
    p.add_argument("--explain", metavar="KEY", help="print one key, its value and where it came from")
    return p


def main(argv=None, out=None, environ=None):
    out = out or sys.stdout
    args = build_parser().parse_args(argv)
    try:
        cfg = load(args.config, args.set, environ=environ, env_prefix=args.env_prefix, use_env=not args.no_env)
    except ConfigError as e:
        print(f"config error: {e}", file=sys.stderr)
        return 2
    if args.explain:
        key = args.explain
        entry = cfg.dump().get(key)
        if entry is None:
            print(f"config error: unknown key {key!r}", file=sys.stderr)
            return 2
        print(f"{key} = {json.dumps(entry['value'])} ({entry['source']}) [env: {env_var(key, args.env_prefix)}]", file=out)
        return 0
    json.dump(cfg.dump(), out, indent=2, sort_keys=True)
    out.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

### FILE: cfgkit/loader.py
```python
"""Build a Config from defaults, an optional JSON file, the environment and command-line overrides."""
import json
import os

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


def read_env(environ, prefix):
    """Flat typed values and per-key origins from prefixed variables; unknown names are skipped."""
    values, origins = {}, {}
    for name in sorted(environ):
        if not name.startswith(prefix):
            continue
        key = name[len(prefix):].lower().replace("__", ".")
        if key not in SCHEMA:
            continue
        if key in origins:
            raise ConfigError(f"{origins[key][4:]} and {name} both set {key}")
        values[key] = coerce(key, environ[name], origin=name)
        origins[key] = f"env:{name}"
    return values, origins


def load(path=None, overrides=(), environ=None, env_prefix="APP_", use_env=True):
    """defaults < file < environment < command line."""
    layers = [Layer("default", flatten(DEFAULTS))]
    if use_env:
        values, origins = read_env(os.environ if environ is None else environ, env_prefix)
        layers.append(Layer("env", values, origins))
    if path:
        layers.append(Layer(f"file:{path}", read_file(path)))
    if overrides:
        layers.append(Layer("cli", parse_overrides(overrides)))
    values, provenance = merge(layers)
    validate(values)
    return Config(values, provenance)
```

### FILE: cfgkit/schema.py
```python
"""Types for every known key, string coercion and cross-field validation."""

SCHEMA = {
    "app.name": "str",
    "app.debug": "bool",
    "db.host": "str",
    "db.port": "int",
    "db.user": "str",
    "db.password": "secret",
    "db.pool.min": "int",
    "db.pool.max": "int",
    "db.timeout_s": "float",
    "log.level": "choice:debug|info|warning|error",
    "log.max_size_mb": "int",
    "log.targets": "list",
    "features.beta_search": "bool",
    "features.regions": "list",
}
TRUE = {"1", "true", "yes", "on"}
FALSE = {"0", "false", "no", "off"}


class ConfigError(Exception):
    """Any problem with configuration input. The message names where the bad value came from."""


def env_var(key, prefix="APP_"):
    """The environment variable that sets key: db.pool.max -> APP_DB__POOL__MAX."""
    if key not in SCHEMA:
        raise ConfigError(f"unknown key {key!r}")
    return prefix + key.upper().replace(".", "__")


def coerce(key, raw, origin=None):
    """Turn a string (from the command line) into the typed value for key."""
    where = origin or key
    kind = SCHEMA.get(key)
    if kind is None:
        raise ConfigError(f"{where}: unknown key {key!r}")
    text = raw.strip()
    try:
        if kind == "int":
            return int(text, 10)
        if kind == "float":
            return float(text)
        if kind == "bool":
            low = text.lower()
            if low in TRUE:
                return True
            if low in FALSE:
                return False
            raise ValueError(f"not a boolean: {raw!r}")
        if kind == "list":
            return [part.strip() for part in text.split(",") if part.strip()]
        if kind.startswith("choice:"):
            allowed = kind.split(":", 1)[1].split("|")
            if text.lower() not in allowed:
                raise ValueError(f"{raw!r} is not one of {allowed}")
            return text.lower()
        return raw  # str and secret keep the raw text, spaces included
    except ValueError as e:
        raise ConfigError(f"{where}: {e}") from None


def check_type(key, value, origin):
    """Check a value that arrived already typed (from a JSON file)."""
    kind = SCHEMA.get(key)
    if kind is None:
        raise ConfigError(f"{origin}: unknown key {key!r}")
    ok = {
        "int": isinstance(value, int) and not isinstance(value, bool),
        "float": isinstance(value, (int, float)) and not isinstance(value, bool),
        "bool": isinstance(value, bool),
        "list": isinstance(value, list) and all(isinstance(v, str) for v in value),
    }.get(kind.split(":")[0], isinstance(value, str))
    if not ok:
        raise ConfigError(f"{origin}: {key} must be {kind}, got {value!r}")
    if kind.startswith("choice:") and value not in kind.split(":", 1)[1].split("|"):
        raise ConfigError(f"{origin}: {key}={value!r} is not allowed")
    return float(value) if kind == "float" else value


def validate(flat):
    """Rules that span keys; run once on the final merged values."""
    if not 1 <= flat["db.port"] <= 65535:
        raise ConfigError(f"db.port {flat['db.port']} out of range")
    if flat["db.pool.min"] > flat["db.pool.max"]:
        raise ConfigError(f"db.pool.min {flat['db.pool.min']} > db.pool.max {flat['db.pool.max']}")
    if flat["log.max_size_mb"] <= 0:
        raise ConfigError("log.max_size_mb must be positive")
```
