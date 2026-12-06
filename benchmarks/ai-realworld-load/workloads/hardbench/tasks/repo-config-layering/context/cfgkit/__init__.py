"""cfgkit: layered configuration for the inventory service."""
from .loader import Config, load
from .schema import ConfigError

__all__ = ["Config", "ConfigError", "load"]
