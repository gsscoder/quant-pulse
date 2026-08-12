"""
market_volume_signal
Produces the list of tradeable markets on a venue, ranked by 24h quote volume

Example config.yaml:
kraken_markets:
  _binding: market_volume_signal
  exchange_service: kraken_spot

Example request:
{
  "top": 20
}
target='ZUSD' (venue-native quote code) or target='*' for all markets
"""

from quant_pulse._core.handler_abc import Outcome, SignalHandler, HandlerInput
from quant_pulse._core.metadata import HandlerDescriptor
import logging
from typing import Optional, List, Type, Union, TYPE_CHECKING

if TYPE_CHECKING:
    from quant_pulse.context import Context
    from quant_pulse._core.service_abc import Service


class MarketVolumeSignal(SignalHandler):
    """Tradeable markets on a venue, ranked by 24h quote volume"""

    def __init__(self, config: dict, logger: logging.Logger, context: 'Context'):
        super().__init__(config, logger, context)
        self._config = config
        self.logger = logger
        self._ctx = context

        # Get ExchangeClient service name from configuration
        self._exchange_service_name = config.get('exchange_service')
        if not self._exchange_service_name:
            raise ValueError("MarketVolumeSignal requires 'exchange_service' in configuration")

    def __enter__(self):
        """Enter context manager"""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Exit context manager"""
        return False

    def get_metadata(self):
        """Return module metadata."""
        return {
            'unique_id': 'e3f0b8a1-4c1d-4e2f-9a7b-6d5c8f2a1b90',
            'name': 'market_volume',
            'version': '0.1.0',
            'author': 'koder0x'
        }

    @staticmethod
    def requires() -> List[Type[Union['Service', 'SignalHandler']]]:
        """
        No declared dependencies: ExchangeClient is an abstract base class and is
        never returned by ServiceRegistry.get_service_types() (which returns
        concrete instance types like KrakenClient/BinanceClient), so declaring
        ExchangeClient here would fail HandlerRegistry's name-matching dependency
        validation (see _core/handler_registry.py `_validate_all_dependencies`).
        Same reason price_struct_signal.py and mntm_quality_signal.py declare [].
        """
        return []

    def generate_input(self) -> List[HandlerInput]:
        """
        Generate test inputs for handler verification.

        Returns:
            List with one HandlerInput requesting the top 10 markets across all quotes
        """
        return [
            HandlerInput(
                target='*',
                signal_op='list_markets',
                request={'top': 10}
            )
        ]

    def get_descriptor(self) -> HandlerDescriptor:
        """Return a hand-authored descriptor reflecting the real _validate_impl rules."""
        return HandlerDescriptor(
            tells="Tradeable markets on a venue, ranked by 24h quote volume",
            ops={
                'list_markets': {
                    'top': {
                        'type': 'int', 'default': 100, 'required': False
                    },
                }
            },
            returns={
                'exchange': "Venue name (e.g. 'Kraken')",
                'quote': "Venue-native quote code filtered on, or None for all",
                'count': "Number of markets returned",
                'markets': "List of {'symbol','quote_volume_24h','quote'} dicts, sorted descending by volume",
            },
        )

    def _validate_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Optional[Outcome]:
        """
        Validate request parameters

        Args:
            target: Target identifier (venue-native quote code, or '*' for all markets)
            signal_op: Operation to perform
            request: Request data with optional parameters

        Returns:
            None if valid, Outcome with error if invalid
        """

        # Validate operation
        if signal_op.lower() != 'list_markets':
            return self._invalid_op(
                f"Unsupported operation '{signal_op}', only 'list_markets' is supported")

        # Validate target
        if not target or not isinstance(target, str) or not target.strip():
            return self._invalid_target(
                "Target must be a non-empty string (venue-native quote code, or '*' for all markets)")

        # Store quote filter (None means all markets)
        self._quote = None if target == '*' else target

        # Validate 'top'
        top = 100 if not request else request.get('top', 100)

        try:
            top = int(top)
        except (ValueError, TypeError):
            return self._invalid_req(f"'top' must be an integer, got {request.get('top')}")

        if top != -1 and top <= 0:
            return self._invalid_req(f"'top' must be positive or -1 (no cap), got {top}")

        self._top = top

        return None

    def _compute_signal_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Outcome:
        """
        Compute markets signal

        Args:
            target: Target identifier (venue-native quote code, or '*' for all markets)
            signal_op: Operation to perform
            request: Request data with parameters

        Returns:
            Outcome with exchange, quote, count and markets in result field
        """
        exchange_client = self._ctx.get_service(self._exchange_service_name)

        # Check service exists and has required method (duck typing to avoid class identity issues)
        if not exchange_client or not hasattr(exchange_client, 'list_markets'):
            return self._error(f"Exchange service '{self._exchange_service_name}' not found or invalid")

        try:
            markets = exchange_client.list_markets(quote=self._quote)
        except Exception as e:
            return self._error(str(e))

        if self._top != -1:
            markets = markets[:self._top]

        result_obj = {
            'exchange': exchange_client.get_exchange_name(),
            'quote': self._quote,
            'count': len(markets),
            'markets': markets
        }

        return Outcome(
            result=result_obj,
            computation=self.get_metadata()['name']
        )
