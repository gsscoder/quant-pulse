"""Quant Pulse — reusable Python library for on-demand financial market signals."""

from quant_pulse.context import Context
from quant_pulse.builder import ConfigBuilder
from quant_pulse._core.handler_abc import Outcome, OutcomeError
from quant_pulse.errors import ConfigError, HandlerNotFound

__version__ = "0.2.0"
__app_name__ = "Quant Pulse"

__all__ = [
    "Context", "ConfigBuilder", "Outcome", "OutcomeError",
    "ConfigError", "HandlerNotFound", "__version__",
]
