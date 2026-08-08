class ConfigError(Exception):
    """Raised for invalid or malformed Context configuration."""


class HandlerNotFound(Exception):
    """Raised when a signal profile or handler cannot be resolved."""
