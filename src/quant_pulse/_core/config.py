"""
Configuration normalization for Context.from_dict().

Pure functions only - no file I/O, no YAML. The library takes plain dicts;
callers are responsible for loading them from wherever (YAML, JSON, code).
"""

from typing import Any, Dict, Tuple

from quant_pulse.errors import ConfigError, HandlerNotFound


def _flatten_section(section: Any, section_name: str) -> Dict[str, Any]:
    """
    Flatten a 'signals'/'services' section into a name -> config mapping.

    Accepts either a list of single-key dicts ([{name: {...}}, ...]) or an
    already-flat mapping ({name: {...}, ...}).

    Args:
        section: Raw value of the 'signals' or 'services' key
        section_name: 'signals' or 'services' (for error messages)
    Returns:
        Flat dict of name -> config
    Raises:
        ConfigError: If the section shape is invalid
    """
    if section is None:
        return {}

    if isinstance(section, dict):
        return dict(section)

    if isinstance(section, list):
        flattened: Dict[str, Any] = {}
        for item in section:
            if not isinstance(item, dict):
                raise ConfigError(f"Each {section_name[:-1]} entry must be a dictionary, got {type(item)}")
            if len(item) != 1:
                raise ConfigError(f"Each {section_name[:-1]} entry must have exactly one key, got {list(item.keys())}")

            name = list(item.keys())[0]
            flattened[name] = item[name]

        return flattened

    raise ConfigError(f"'{section_name}' must be a list or a dictionary, got {type(section)}")


def normalize(cfg: dict) -> Tuple[dict, dict]:
    """
    Normalize a raw config dict into (signals, services) flat-mapping dicts.

    Accepts, for both 'signals' and 'services' top-level keys:
      - list-of-single-key-dicts: [{name: {...cfg...}}, ...]
      - flat mapping: {name: {...cfg...}, ...}

    Args:
        cfg: Raw configuration dict
    Returns:
        Tuple of (signals, services) flat dicts
    Raises:
        ConfigError: On any structural problem
    """
    if not cfg:
        raise ConfigError("Configuration is empty")

    signals = _flatten_section(cfg.get('signals'), 'signals')
    services = _flatten_section(cfg.get('services'), 'services')

    for name, service_config in services.items():
        if not isinstance(service_config, dict):
            raise ConfigError(f"Service '{name}' configuration must be a dictionary")
        if '_service' not in service_config:
            raise ConfigError(f"Service '{name}' must have '_service' field")
        if '_binding' not in service_config:
            raise ConfigError(f"Service '{name}' must have '_binding' field")

    return signals, services


def is_profile_binding(binding_config: Dict[str, Any]) -> bool:
    """
    Check if a binding configuration is a valid profile (has _binding field).

    Args:
        binding_config: Configuration dictionary for a binding
    Returns:
        True if it's a profile binding with _binding field
    """
    return isinstance(binding_config, dict) and '_binding' in binding_config


def strip_system_fields(config: Dict[str, Any]) -> Dict[str, Any]:
    """
    Remove all system fields (prefixed with '_') from configuration.

    Args:
        config: Configuration dictionary
    Returns:
        New dictionary with system fields removed
    """
    return {k: v for k, v in config.items() if not k.startswith('_')}


def resolve_signal(profile_name: str, signals: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    """
    Resolve a signal profile name to (handler_module_name, clean_handler_config).

    Args:
        profile_name: The profile name used to reference the signal (e.g., 'rsi_hyperliquid')
        signals: Flat signals mapping, as returned by normalize()
    Returns:
        Tuple of (handler_module_name, handler_config_without_system_fields).
        handler_module_name is the '_binding' value (e.g. 'rsi_signal').
    Raises:
        HandlerNotFound: If profile_name isn't in signals, or has no valid _binding
    """
    binding_config = signals.get(profile_name)

    if binding_config is None:
        raise HandlerNotFound(f"Signal profile '{profile_name}' not found")

    if not is_profile_binding(binding_config):
        raise HandlerNotFound(f"Signal profile '{profile_name}' has no valid '_binding' field")

    handler_module_name = binding_config['_binding']
    handler_config = strip_system_fields(binding_config)

    return handler_module_name, handler_config
