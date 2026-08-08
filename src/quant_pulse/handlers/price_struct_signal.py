"""
Price Structure Signal Handler
Produces price position metrics relative to recent history

Answers: "Where is price relative to its recent range?"

This handler produces sequences, not point values); it is a pure metric
with no predictive claim, therefore not backtestable.

Configuration example:
price_struct_hyperliquid:
  _binding: price_struct_signal
  ohlcv_service: ohlcv_hyperliquid

Example request:
{
  "timeframe": "1h",
  "lookback_candles": 20,
  "sequence_length": 5
}
"""

from quant_pulse._core.handler_abc import Outcome, SignalHandler, OutcomeError, HandlerInput
from quant_pulse._core.service_abc import Service
import logging
from typing import Optional, List, Type, Union, TYPE_CHECKING

if TYPE_CHECKING:
    from quant_pulse.context import Context


class PriceStructSignal(SignalHandler):
    """Price structure metric handler"""

    def __init__(self, config: dict, logger: logging.Logger, context: 'Context'):
        super().__init__(config, logger, context)
        self._config = config
        self.logger = logger
        self._ctx = context

        # Get OHLCVFetcher service from configuration
        self._ohlcv_service_name = config.get('ohlcv_service')
        if not self._ohlcv_service_name:
            raise ValueError("Price structure signal requires 'ohlcv_service' in configuration")

    def __enter__(self):
        """Enter context manager"""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Exit context manager"""
        return False

    def get_metadata(self):
        """Return module metadata."""
        return {
            'unique_id': 'a7f3d8c9-4b2e-4f1a-9c5d-8e3a7b6f4d2c',
            'name': 'price_structure',
            'version': '1.0.0',
            'author': 'koder0x'
        }

    def generate_input(self) -> List[HandlerInput]:
        """
        Generate test inputs for handler verification.

        Returns:
            List with one HandlerInput containing default price structure parameters
        """
        from quant_pulse._core.handler_utils import get_target_for_ohlcv_service

        # Get target from OHLCV service name
        target = get_target_for_ohlcv_service(self._ohlcv_service_name)

        # Default price structure parameters
        request = {
            "timeframe": "1h",
            "lookback_candles": 20,
            "sequence_length": 5
        }

        return [
            HandlerInput(
                target=target,
                signal_op="compute_struct",
                request=request
            )
        ]

    @staticmethod
    def requires() -> List[Type[Union['Service', 'SignalHandler']]]:
        """Return handler dependencies (none for this handler)"""
        return []  # Only needs OHLCV service, no handler dependencies

    def _validate_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Optional[Outcome]:
        """
        Validate request parameters

        Args:
            target: Target identifier (symbol, e.g., \'BTC/USDT\')
            signal_op: Operation to perform
            request: Request data with required parameters

        Returns:
            None if valid, Outcome with error if invalid
        """

        # Store symbol
        self._symbol = target

        # Validate operation
        if signal_op.lower() != 'compute_struct':
            return self._invalid_op(
                f"Unsupported operation '{signal_op}', only 'compute_struct' is supported")

        # Validate request exists
        if not request:
            return self._invalid_req('Request data is required')

        # Validate required fields
        required_fields = ['timeframe', 'lookback_candles', 'sequence_length']
        missing_fields = [field for field in required_fields if field not in request]

        if missing_fields:
            return self._invalid_req(f"Missing required fields: {', '.join(missing_fields)}")

        # Validate lookback_candles is positive integer
        try:
            lookback_candles = int(request['lookback_candles'])
            if lookback_candles <= 0:
                return self._invalid_req(f"lookback_candles must be positive, got {lookback_candles}")
        except (ValueError, TypeError):
            return self._invalid_req(f"lookback_candles must be an integer, got {request.get('lookback_candles')}")

        # Validate sequence_length is positive integer
        try:
            sequence_length = int(request['sequence_length'])
            if sequence_length <= 0:
                return self._invalid_req(f"sequence_length must be positive, got {sequence_length}")
        except (ValueError, TypeError):
            return self._invalid_req(f"sequence_length must be an integer, got {request.get('sequence_length')}")

        return None

    def _compute_signal_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Outcome:
        """
        Compute price structure metrics

        Args:
            target: Target identifier (symbol, e.g., \'BTC/USDT\')
            signal_op: Operation to perform
            request: Request data with parameters

        Returns:
            Outcome with price structure metrics and sequences in result field as JSON
        """
        try:
            # Extract parameters
            timeframe = request['timeframe']
            lookback_candles = int(request['lookback_candles'])
            sequence_length = int(request['sequence_length'])

            # Get OHLCVFetcher service via Context
            ohlcv_fetcher = self._ctx.get_service(self._ohlcv_service_name)

            # Check service exists and has required method
            if not ohlcv_fetcher or not hasattr(ohlcv_fetcher, 'retrieve_ohlcv'):
                return self._error(f"OHLCV service '{self._ohlcv_service_name}' not found or invalid")

            # Calculate minimum required candles
            min_candles = lookback_candles + sequence_length - 1

            # Fetch OHLCV data
            candles = ohlcv_fetcher.retrieve_ohlcv(
                symbol=self._symbol,
                timeframe=timeframe,
                limit=min_candles
            )

            # Validate sufficient data
            if not candles or len(candles) < min_candles:
                return self._error(
                    f"Insufficient candle data: need {min_candles}, got {len(candles) if candles else 0}"
                )

            # Extract lookback window and sequence from the END of available data
            # Logic: sequence is always the last N candles
            #        lookback window is M candles ending at first sequence candle (1 overlap)
            # This works regardless of how many candles the service returns

            # Calculate indices for lookback window
            sequence_start_idx = len(candles) - sequence_length
            lookback_start_idx = sequence_start_idx - lookback_candles + 1  # +1 for overlap
            lookback_end_idx = sequence_start_idx + 1  # Inclusive of first sequence candle

            # Extract lookback window
            lookback_window = candles[lookback_start_idx:lookback_end_idx]

            # Safety check (should always pass if min_candles validation passed)
            if len(lookback_window) != lookback_candles:
                return self._error(
                    f"Lookback window size mismatch: expected {lookback_candles}, got {len(lookback_window)}"
                )

            range_high = max(candle.high for candle in lookback_window)
            range_low = min(candle.low for candle in lookback_window)
            range_span_pct = round((range_high - range_low) / range_low * 100, 2)

            # Extract last sequence_length candles for sequence metrics
            sequence_candles = candles[-sequence_length:]

            # Build sequences
            recent_closes = []
            range_position = []
            distance_from_high_pct = []
            distance_from_low_pct = []

            for candle in sequence_candles:
                close = candle.close
                recent_closes.append(round(close, 2))

                # Range position (0-100 percentile)
                if range_high == range_low:
                    pos = 50.0  # Middle if no range
                else:
                    pos = (close - range_low) / (range_high - range_low) * 100
                range_position.append(round(pos, 1))

                # Distance from high (always ≤ 0)
                dist_high = (close - range_high) / range_high * 100
                distance_from_high_pct.append(round(dist_high, 2))

                # Distance from low (always ≥ 0)
                dist_low = (close - range_low) / range_low * 100
                distance_from_low_pct.append(round(dist_low, 2))

            # Get current position (last value in range_position)
            current_position = range_position[-1]

            # Build result object
            result_obj = {
                'range_high': round(range_high, 2),
                'range_low': round(range_low, 2),
                'range_span_pct': range_span_pct,

                'recent_closes': recent_closes,
                'range_position': range_position,
                'distance_from_high_pct': distance_from_high_pct,
                'distance_from_low_pct': distance_from_low_pct,

                'current_position': current_position,
                'lookback_candles': lookback_candles,
                'sequence_length': sequence_length
            }

            return Outcome(
                result=result_obj,
                computation=self.get_metadata()['name']
            )

        except Exception as e:
            self.logger.error(f"Error computing price structure: {e}", exc_info=True)
            return self._error(str(e))
