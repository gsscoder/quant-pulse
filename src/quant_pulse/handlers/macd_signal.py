"""
MACD Signal Handler
Computes MACD (Moving Average Convergence Divergence) indicator

MACD = Fast EMA - Slow EMA
Signal Line = EMA of MACD Line
Histogram = MACD Line - Signal Line

Configuration example:
macd_hyperliquid:
  _binding: macd_signal
  ohlcv_service: ohlcv_hyperliquid

Example request (all fields required):
{
  "timeframe": "1h",
  "fast_period": 12,
  "slow_period": 26,
  "period": 9
}
"""

from quant_pulse._core.handler_abc import Outcome, SignalHandler, HandlerInput
from quant_pulse._core.service_abc import Service
import logging
from typing import Optional, List, Type, Union, TYPE_CHECKING
import numpy as np
import talib

if TYPE_CHECKING:
    from quant_pulse.context import Context


class MACDSignal(SignalHandler):
    """MACD (Moving Average Convergence Divergence) indicator signal handler"""

    @staticmethod
    def requires() -> List[Type[Union[Service, SignalHandler]]]:
        """No handler dependencies - uses TALib directly"""
        return []

    def __init__(self, config: dict, logger: logging.Logger, context: 'Context'):
        super().__init__(config, logger, context)
        self._config = config
        self.logger = logger
        self._ctx = context

        # Get OHLCV service from configuration
        self._ohlcv_service_name = config.get('ohlcv_service')
        if not self._ohlcv_service_name:
            raise ValueError("MACD signal requires 'ohlcv_service' in configuration")

    def __enter__(self):
        """Enter context manager"""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Exit context manager"""
        return False

    def get_metadata(self):
        """Return module metadata."""
        return {
            'unique_id': 'a1b2c3d4-5678-90ab-cdef-123456789abc',
            'name': 'macd',
            'version': '3.1.0',
            'author': 'koder0x'
        }

    def generate_input(self) -> List[HandlerInput]:
        """
        Generate test inputs for handler verification.

        Returns:
            List with one HandlerInput containing default MACD parameters
        """
        from quant_pulse._core.handler_utils import get_target_for_ohlcv_service

        # Get target from OHLCV service name
        target = get_target_for_ohlcv_service(self._ohlcv_service_name)

        # Default MACD parameters: fast=12, slow=26, signal=9
        request = {
            "timeframe": "1h",
            "fast_period": 12,
            "slow_period": 26,
            "period": 9
        }

        return [
            HandlerInput(
                target=target,
                signal_op="compute_macd",
                request=request
            )
        ]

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
        if signal_op.lower() != 'compute_macd':
            return self._invalid_op(
                f"Unsupported operation '{signal_op}', only 'compute_macd' is supported")

        # Validate request exists
        if not request:
            return self._invalid_req('Request data is required')

        # Validate required fields
        required_fields = ['timeframe', 'fast_period', 'slow_period', 'period']
        missing_fields = [field for field in required_fields if field not in request]

        if missing_fields:
            return self._invalid_req(f"Missing required fields: {', '.join(missing_fields)}")

        return None

    def _compute_signal_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Outcome:
        """
        Compute MACD signal using TALib directly

        Args:
            target: Target identifier (symbol, e.g., \'BTC/USDT\')
            signal_op: Operation to perform
            request: Request data with parameters

        Returns:
            Outcome with MACD values in result field
        """
        try:
            # Extract parameters from request (all required)
            timeframe = request['timeframe']
            fast_period = request['fast_period']
            slow_period = request['slow_period']
            period = request['period']  # Signal line period

            # Validate periods
            try:
                fast_period = int(fast_period)
                slow_period = int(slow_period)
                period = int(period)

                if fast_period <= 0 or slow_period <= 0 or period <= 0:
                    return self._invalid_req("All period parameters must be positive")

                if fast_period >= slow_period:
                    return self._invalid_req(
                        f"fast_period ({fast_period}) must be less than slow_period ({slow_period})"
                    )
            except (ValueError, TypeError):
                return self._invalid_req("Period parameters must be integers")            # Get OHLCVFetcher service via Context
            ohlcv_fetcher = self._ctx.get_service(self._ohlcv_service_name)

            if not ohlcv_fetcher or not hasattr(ohlcv_fetcher, 'retrieve_ohlcv'):
                return self._error(f"OHLCV service '{self._ohlcv_service_name}' not found or invalid")

            # Calculate minimum required data length + buffer for MACD warmup
            # MACD needs slow_period for slow EMA, then period for signal line
            min_candles = slow_period + period
            limit = min_candles + 100  # Add buffer for warmup

            # Fetch OHLCV data
            candles = ohlcv_fetcher.retrieve_ohlcv(
                symbol=self._symbol,
                timeframe=timeframe,
                limit=limit
            )

            if not candles or len(candles) < min_candles:
                return self._error(
                    f"Insufficient candle data: need {min_candles}, got {len(candles) if candles else 0}"
                )

            # Extract close prices as numpy array
            close_prices = np.array([candle.close for candle in candles])

            # Calculate MACD using TALib - returns (macd, signal, histogram)
            macd_line, signal_line, histogram = talib.MACD(
                close_prices,
                fastperiod=fast_period,
                slowperiod=slow_period,
                signalperiod=period
            )

            # Get the latest values (last non-NaN)
            latest_macd = None
            latest_signal = None
            latest_histogram = None

            # Find latest non-NaN values working backwards
            for i in range(len(macd_line) - 1, -1, -1):
                if latest_macd is None and not np.isnan(macd_line[i]):
                    latest_macd = float(macd_line[i])
                if latest_signal is None and not np.isnan(signal_line[i]):
                    latest_signal = float(signal_line[i])
                if latest_histogram is None and not np.isnan(histogram[i]):
                    latest_histogram = float(histogram[i])

                # Break early if we found all values
                if latest_macd is not None and latest_signal is not None and latest_histogram is not None:
                    break

            # Check if we got valid values
            if latest_macd is None or latest_signal is None or latest_histogram is None:
                return self._error('Failed to compute MACD: all values are NaN')

            # Build result object - no params echo
            result_obj = {
                'macd_line': round(latest_macd, 6),
                'signal_line': round(latest_signal, 6),
                'histogram': round(latest_histogram, 6)
            }

            return Outcome(
                result=result_obj,
                computation=self.get_metadata()['name']
            )

        except Exception as e:
            self.logger.error(f"Error computing MACD: {e}", exc_info=True)
            return self._error(str(e))
