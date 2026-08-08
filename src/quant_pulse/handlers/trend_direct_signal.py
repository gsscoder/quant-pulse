"""
Trend Direction Signal Handler
Pure metric handler for EMA-based trend analysis

Provides EMA spread sequences and slope metrics without pre-digested conclusions.
Enables LLM trajectory reasoning from raw metric sequences.

This is a pure metric handler (not backtestable) - it provides data, not predictions.

Configuration example:
trend_direct_hyperliquid:
  _binding: trend_direct_signal
  ohlcv_service: ohlcv_hyperliquid

Example request (all parameters required):
{
  "timeframe": "1h",
  "ema_fast": 8,
  "ema_slow": 21,
  "slope_lookback": 5,
  "sequence_length": 5
}
"""

from quant_pulse._core.handler_abc import Outcome, SignalHandler, OutcomeError, HandlerInput
import logging
from typing import Optional, List, Type, Union, TYPE_CHECKING
import numpy as np

if TYPE_CHECKING:
    from quant_pulse.context import Context


class TrendDirectSignal(SignalHandler):
    """Pure metric handler for EMA-based trend analysis"""

    def __init__(self, config: dict, logger: logging.Logger, context: 'Context'):
        super().__init__(config, logger, context)
        self._config = config
        self.logger = logger
        self._ctx = context

        # Get OHLCVFetcher service from configuration
        self._ohlcv_service_name = config.get('ohlcv_service')
        if not self._ohlcv_service_name:
            raise ValueError("Trend direction signal requires 'ohlcv_service' in configuration")

    def __enter__(self):
        """Enter context manager"""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Exit context manager"""
        return False

    def get_metadata(self):
        """Return module metadata."""
        return {
            'unique_id': 'f2d8a9c3-7e4b-4a2f-9d6c-1f8e3b5a7c9d',
            'name': 'trend_direct',
            'version': '2.0.0',
            'author': 'koder0x'
        }

    def generate_input(self) -> List[HandlerInput]:
        """
        Generate test inputs for handler verification.

        Returns:
            List with one HandlerInput containing default trend direction parameters
        """
        from quant_pulse._core.handler_utils import get_target_for_ohlcv_service

        # Get target from OHLCV service name
        target = get_target_for_ohlcv_service(self._ohlcv_service_name)

        # Default trend direction parameters
        request = {
            "timeframe": "1h",
            "ema_fast": 8,
            "ema_slow": 21,
            "slope_lookback": 5,
            "sequence_length": 5
        }

        return [
            HandlerInput(
                target=target,
                signal_op="compute_direction",
                request=request
            )
        ]

    @staticmethod
    def requires() -> List[Type[Union['Service', 'SignalHandler']]]:
        """Return handler dependencies (none for this handler)"""
        return []  # Only needs OHLCV service, no handler dependencies

    # ============================================================================
    # HELPER METHODS
    # ============================================================================

    def _calculate_ema(self, closes: List[float], period: int) -> List[float]:
        """
        Calculate Exponential Moving Average.

        Args:
            closes: List of close prices
            period: EMA period

        Returns:
            List of EMA values (same length as input)
        """
        if len(closes) < period:
            raise ValueError(f"Need at least {period} candles for EMA, got {len(closes)}")

        ema_values = []
        k = 2 / (period + 1)  # Smoothing factor

        # Initialize with SMA for first value
        sma = sum(closes[:period]) / period
        ema_values.append(sma)

        # Calculate EMA for remaining values
        for i in range(1, len(closes)):
            if i < period:
                # During warmup, use SMA
                ema_values.append(sum(closes[:i+1]) / (i+1))
            else:
                # Standard EMA calculation
                ema = (closes[i] * k) + (ema_values[-1] * (1 - k))
                ema_values.append(ema)

        return ema_values

    def _calculate_slope(self, closes: List[float], lookback: int) -> float:
        """
        Calculate normalized slope using linear regression.

        Args:
            closes: List of close prices (must be >= lookback length)
            lookback: Number of candles to use for regression

        Returns:
            Normalized slope as percentage per candle
        """
        if len(closes) < lookback:
            raise ValueError(f"Need at least {lookback} candles for slope, got {len(closes)}")

        # Take last 'lookback' candles
        window = closes[-lookback:]

        # Create x values (indices)
        x = np.arange(len(window))
        y = np.array(window)

        # Linear regression: y = slope * x + intercept
        slope, _ = np.polyfit(x, y, 1)

        # Normalize by current price to get percentage per candle
        current_price = closes[-1]
        normalized_slope = (slope / current_price) * 100 if current_price > 0 else 0.0

        return round(normalized_slope, 4)

    def _count_candles_same_sign(self, spreads: List[float]) -> int:
        """
        Count consecutive candles where spread has the same sign (positive or negative).

        Walks backward from current candle while sign remains consistent.
        No threshold - just checks if spread > 0 or spread < 0.

        Args:
            spreads: List of EMA spread percentages (oldest to newest)

        Returns:
            Number of consecutive candles with same sign as current
        """
        if not spreads or len(spreads) == 0:
            return 0

        current_spread = spreads[-1]
        count = 0

        # Walk backward from current candle
        for i in range(len(spreads) - 1, -1, -1):
            # Check if same sign (both positive or both negative)
            if (current_spread > 0 and spreads[i] > 0) or (current_spread < 0 and spreads[i] < 0):
                count += 1
            else:
                break

        return count

    # ============================================================================
    # VALIDATION
    # ============================================================================

    def _validate_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Optional[Outcome]:
        """
        Validate request parameters

        Args:
            target: Target identifier (symbol, e.g., \'BTC/USDT\')
            signal_op: Operation to perform
            request: Request data with parameters

        Returns:
            None if valid, Outcome with error if invalid
        """

        # Store symbol
        self._symbol = target

        # Validate operation
        if signal_op.lower() != 'compute_direction':
            return self._invalid_op(
                f"Unsupported operation '{signal_op}', only 'compute_direction' is supported")

        # Validate request exists
        if request is None:
            return self._invalid_req('Request data is required')

        # Validate all required fields
        required_fields = ['timeframe', 'ema_fast', 'ema_slow', 'slope_lookback', 'sequence_length']
        missing_fields = [field for field in required_fields if field not in request]

        if missing_fields:
            return self._invalid_req(f"Missing required fields: {', '.join(missing_fields)}")

        # Extract parameters (all required, no defaults)
        ema_fast = request['ema_fast']
        ema_slow = request['ema_slow']

        # Validate parameter types and values
        try:
            ema_fast = int(ema_fast)
            ema_slow = int(ema_slow)
            slope_lookback = int(request['slope_lookback'])
            sequence_length = int(request['sequence_length'])
        except (ValueError, TypeError) as e:
            return self._invalid_req(f"Invalid parameter type: {e}")

        # Validate positive values
        if ema_fast <= 0 or ema_slow <= 0:
            return self._invalid_req(f"EMA periods must be positive, got fast={ema_fast}, slow={ema_slow}")

        if slope_lookback <= 0:
            return self._invalid_req(f"slope_lookback must be positive, got {slope_lookback}")

        if sequence_length <= 0:
            return self._invalid_req(f"sequence_length must be positive, got {sequence_length}")

        # Validate ema_fast < ema_slow
        if ema_fast >= ema_slow:
            return self._invalid_req(
                f"ema_fast must be less than ema_slow, got fast={ema_fast}, slow={ema_slow}")

        return None

    # ============================================================================
    # MAIN COMPUTATION
    # ============================================================================

    def _compute_signal_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Outcome:
        """
        Compute trend direction signal

        Args:
            target: Target identifier (symbol, e.g., \'BTC/USDT\')
            signal_op: Operation to perform
            request: Request data with parameters

        Returns:
            Outcome with trend direction and metrics
        """
        try:
            # Extract parameters (all required, no defaults)
            timeframe = request['timeframe']
            ema_fast = int(request['ema_fast'])
            ema_slow = int(request['ema_slow'])
            slope_lookback = int(request['slope_lookback'])
            sequence_length = int(request['sequence_length'])

            # Get OHLCVFetcher service via Context
            ohlcv_fetcher = self._ctx.get_service(self._ohlcv_service_name)

            # Check service exists and has required method
            if not ohlcv_fetcher or not hasattr(ohlcv_fetcher, 'retrieve_ohlcv'):
                return self._error(f"OHLCV service '{self._ohlcv_service_name}' not found or invalid")

            # Calculate minimum required candles
            # Need: ema_slow for warmup + sequence_length outputs + slope_lookback for each point
            min_candles = ema_slow + sequence_length + slope_lookback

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

            # Extract close prices
            closes = [candle.close for candle in candles]

            # Calculate EMAs over all candles
            ema_fast_values = self._calculate_ema(closes, ema_fast)
            ema_slow_values = self._calculate_ema(closes, ema_slow)

            # Calculate EMA spread for all candles
            all_spreads = []
            for i in range(len(ema_fast_values)):
                spread = ((ema_fast_values[i] - ema_slow_values[i]) / ema_slow_values[i] * 100)
                all_spreads.append(round(spread, 2))

            # Extract last sequence_length values for output
            # We need to calculate slope for each of these points
            sequence_start_idx = len(candles) - sequence_length

            ema_spread_pct = []
            slope_values = []

            for i in range(sequence_start_idx, len(candles)):
                # Get spread for this candle
                spread = all_spreads[i]
                ema_spread_pct.append(spread)

                # Calculate slope ending at this candle
                # Need at least slope_lookback candles before this point
                slope_start = i - slope_lookback + 1
                if slope_start < 0:
                    # Not enough data for slope at this point
                    slope = 0.0
                else:
                    slope = self._calculate_slope(closes[:i+1], slope_lookback)
                slope_values.append(slope)

            # Count consecutive candles with same sign
            candles_same_sign = self._count_candles_same_sign(all_spreads)

            # Get latest EMA values
            ema_fast = round(ema_fast_values[-1], 2)
            ema_slow = round(ema_slow_values[-1], 2)

            # Build result object (pure metrics, no decisions)
            result_obj = {
                'ema_spread_pct': ema_spread_pct,
                'slope': slope_values,
                'candles_same_sign': candles_same_sign,
                'ema_fast': ema_fast,
                'ema_slow': ema_slow
            }

            return Outcome(
                result=result_obj,
                computation=self.get_metadata()['name']
            )

        except Exception as e:
            self.logger.error(f"Error computing trend direction: {e}", exc_info=True)
            return self._error(str(e))

