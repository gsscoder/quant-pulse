"""
ATR Signal Handler
Produces ATR (Average True Range) indicator signals

ATR measures market volatility by calculating the average of true ranges over a period.
True Range is the greatest of:
  - Current High - Current Low
  - |Current High - Previous Close|
  - |Current Low - Previous Close|

Configuration example:
atr_binance:
  _binding: atr_signal
  ohlcv_service: binance_ohlcv

Example request:
{
  "period": 14,
  "timeframe": "1h"
}
"""

from quant_pulse._core.handler_abc import Outcome, SignalHandler, HandlerInput
from quant_pulse._core.metadata import HandlerDescriptor
from quant_pulse.services.exchange.data_providers import OHLCVFetcher
import logging
from typing import Optional, List, Type, Union, TYPE_CHECKING
import numpy as np
import talib

if TYPE_CHECKING:
    from quant_pulse.context import Context


class ATRSignal(SignalHandler):
    """ATR (Average True Range) indicator signal handler"""

    @staticmethod
    def requires() -> List[Type[Union['Service', SignalHandler]]]:
        """Declare dependencies on OHLCVFetcher service"""
        return [OHLCVFetcher]

    def __init__(self, config: dict, logger: logging.Logger, context: 'Context'):
        super().__init__(config, logger, context)
        self._config = config
        self.logger = logger
        self._ctx = context

        # Get OHLCVFetcher service from configuration
        self._ohlcv_service_name = config.get('ohlcv_service')
        if not self._ohlcv_service_name:
            raise ValueError("ATR signal requires 'ohlcv_service' in configuration")

    def __enter__(self):
        """Enter context manager"""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Exit context manager"""
        return False

    def get_metadata(self):
        """Return module metadata."""
        return {
            'unique_id': 'f8a3b1c9-4d5e-4f6a-9b7c-8e2d1a3f5b6c',
            'name': 'atr',
            'version': '0.1.0',
            'author': 'koder0x'
        }

    def generate_input(self) -> List[HandlerInput]:
        """
        Generate test inputs for handler verification.

        Returns:
            List with one HandlerInput containing default ATR parameters
        """
        from quant_pulse._core.handler_utils import get_target_for_ohlcv_service

        # Get target from OHLCV service name
        target = get_target_for_ohlcv_service(self._ohlcv_service_name)

        # Default ATR parameters
        request = {
            "period": 14,
            "timeframe": "1h"
        }

        return [
            HandlerInput(
                target=target,
                signal_op="compute_atr",
                request=request
            )
        ]

    def get_descriptor(self) -> HandlerDescriptor:
        """Return a hand-authored descriptor reflecting the real _validate_impl rules."""
        return HandlerDescriptor(
            tells="How volatile a market currently is, measured as the average true range of recent candles",
            ops={
                'compute_atr': {
                    'period': {
                        'type': 'int', 'default': 14, 'min': 1, 'required': True
                    },
                    'timeframe': {
                        'type': 'str', 'default': '1h', 'required': True
                    },
                }
            },
            returns={
                'atr': 'List of ATR values over the lookback window, oldest to newest',
                'latest_atr': 'Most recent ATR value (absolute price units)',
            },
        )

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
        if signal_op.lower() != 'compute_atr':
            return self._invalid_op(
                f"Unsupported operation '{signal_op}', only 'compute_atr' is supported")

        # Validate request exists
        if not request:
            return self._invalid_req('Request data is required')

        # Validate required fields
        required_fields = ['period', 'timeframe']
        missing_fields = [field for field in required_fields if field not in request]

        if missing_fields:
            return self._invalid_req(f"Missing required fields: {', '.join(missing_fields)}")

        # Validate period is positive integer
        try:
            period = int(request['period'])
            if period <= 0:
                return self._invalid_req(f"Period must be positive, got {period}")
        except (ValueError, TypeError):
            return self._invalid_req(f"Period must be an integer, got {request.get('period')}")

        return None

    def _compute_signal_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Outcome:
        """
        Compute ATR signal

        Args:
            target: Target identifier (symbol, e.g., \'BTC/USDT\')
            signal_op: Operation to perform
            request: Request data with parameters

        Returns:
            Outcome with market type, symbol, ATR values array, and latest ATR in result field
        """
        try:
            # Extract parameters
            period = int(request['period'])
            timeframe = request['timeframe']            # Get OHLCVFetcher service via Context
            ohlcv_fetcher = self._ctx.get_service(self._ohlcv_service_name)

            # Check service exists and has required method (duck typing to avoid class identity issues)
            if not ohlcv_fetcher or not hasattr(ohlcv_fetcher, 'retrieve_ohlcv'):
                return self._error(f"OHLCV service '{self._ohlcv_service_name}' not found or invalid")

            # Fetch OHLCV data - need period + extra candles for ATR warmup
            # ATR needs previous close, so we need at least period + 1 candles
            limit = period + 50  # Extra candles for better accuracy
            candles = ohlcv_fetcher.retrieve_ohlcv(
                symbol=self._symbol,
                timeframe=timeframe,
                limit=limit
            )

            if not candles or len(candles) < period + 1:
                return self._error(f"Insufficient candle data: need {period + 1}, got {len(candles) if candles else 0}")

            # Extract high, low, close prices as numpy arrays
            high_prices = np.array([candle.high for candle in candles])
            low_prices = np.array([candle.low for candle in candles])
            close_prices = np.array([candle.close for candle in candles])

            # Calculate ATR using TA-Lib
            atr_values = talib.ATR(high_prices, low_prices, close_prices, timeperiod=period)

            # Prepare the list for output (remove NaN values)
            atr_list = atr_values[~np.isnan(atr_values)].round(6).tolist()

            # Get the latest ATR value (last non-NaN value)
            latest_atr = None
            for i in range(len(atr_values) - 1, -1, -1):
                if not np.isnan(atr_values[i]):
                    latest_atr = float(atr_values[i])
                    break

            if latest_atr is None:
                return self._error('Failed to compute ATR: all values are NaN')

            # Build result object
            result_obj = {
                'atr': atr_list,
                'latest_atr': round(latest_atr, 6)
            }

            return Outcome(
                result=result_obj,
                computation=self.get_metadata()['name']
            )

        except Exception as e:
            self.logger.error(f"Error computing ATR: {e}", exc_info=True)
            return self._error(str(e))
