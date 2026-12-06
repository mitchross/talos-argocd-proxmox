"""Built-in defaults: the lowest layer."""

DEFAULTS = {
    "app": {"name": "inventory", "debug": False},
    "db": {
        "host": "localhost",
        "port": 5432,
        "user": "app",
        "password": "",
        "pool": {"min": 1, "max": 10},
        "timeout_s": 5.0,
    },
    "log": {"level": "info", "max_size_mb": 50, "targets": ["stderr"]},
    "features": {"beta_search": False, "regions": ["eu"]},
}
