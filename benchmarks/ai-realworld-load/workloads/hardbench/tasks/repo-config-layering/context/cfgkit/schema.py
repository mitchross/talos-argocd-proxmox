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
