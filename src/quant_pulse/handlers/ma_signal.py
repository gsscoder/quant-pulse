"""
Moving Average Signal Handler
Produces Moving Average (MA) indicator signals with support for SMA, EMA, and WMA

Example config.yaml:
ma_binance:
  _binding: ma_signal
  ohlcv_service: ohlcv_binance

Example request:
{
  "period": 20,
  "timeframe": "1h",
  "ma_type": "sma"
}
"""

from quant_pulse._core.handler_abc import Outcome, SignalHandler, OutcomeError, HandlerInput
from quant_pulse.services.exchange.data_providers import OHLCVFetcher
import logging
from typing import Optional, List, Type, Union, TYPE_CHECKING
import numpy as np
import talib

if TYPE_CHECKING:
    from quant_pulse.context import Context


class MASignal(SignalHandler):
    """Moving Average indicator signal handler"""

    # Supported MA types
    SUPPORTED_MA_TYPES = ['sma', 'ema', 'wma']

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
            raise ValueError("MA signal requires 'ohlcv_service' in configuration")

    def __enter__(self):
        """Enter context manager"""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Exit context manager"""
        return False

    def get_metadata(self):
        """Return module metadata."""
        return {
            'unique_id': '2b33649c-9d29-42e9-877e-611bde796e96',
            'name': 'ma',
            'version': '0.1.0',
            'author': 'koder0x'
        }

    def generate_input(self) -> List[HandlerInput]:
        """
        Generate test inputs for handler verification.

        Returns:
            List with one HandlerInput containing default MA parameters
        """
        from quant_pulse._core.handler_utils import get_target_for_ohlcv_service

        # Get target from OHLCV service name
        target = get_target_for_ohlcv_service(self._ohlcv_service_name)

        # Default MA parameters: period=20, timeframe=1h, ma_type=sma
        request = {
            "period": 20,
            "timeframe": "1h",
            "ma_type": "sma"
        }

        return [
            HandlerInput(
                target=target,
                signal_op="compute_ma",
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
        if signal_op.lower() != 'compute_ma':
            return self._invalid_op(
                f"Unsupported operation '{signal_op}', only 'compute_ma' is supported")

        # Validate request exists
        if not request:
            return self._invalid_req('Request data is required')

        # Validate required fields
        required_fields = ['period', 'timeframe', 'ma_type']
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
        
        # Validate MA type 
        self._ma_type = str(request['ma_type'])
        if self._ma_type not in self.SUPPORTED_MA_TYPES:
            return self._invalid_req(
                f"MA signal requires 'ma_type' to be one of {self.SUPPORTED_MA_TYPES}, got '{self._ma_type}'")

        return None

    def _compute_signal_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Outcome:
        """
        Compute Moving Average signal

        Args:
            target: Target identifier (symbol, e.g., \'BTC/USDT\')
            signal_op: Operation to perform
            request: Request data with parameters

        Returns:
            Outcome with market type, symbol, and MA value in result field as JSON
        """
        try:
            # Extract parameters
            period = int(request['period'])
            timeframe = request['timeframe']

            # Get OHLCVFetcher service via Context
            ohlcv_fetcher = self._ctx.get_service(self._ohlcv_service_name)

            # Check service exists and has required method (duck typing to avoid class identity issues)
            if not ohlcv_fetcher or not hasattr(ohlcv_fetcher, 'retrieve_ohlcv'):
                return self._error(f"OHLCV service '{self._ohlcv_service_name}' not found or invalid")

            # Fetch OHLCV data - need period + 100 candles for MA warmup
            limit = period + 100
            candles = ohlcv_fetcher.retrieve_ohlcv(
                symbol=self._symbol,
                timeframe=timeframe,
                limit=limit
            )

            if not candles or len(candles) < period:
                return self._error(f"Insufficient candle data: need {period}, got {len(candles) if candles else 0}")

            # Extract close prices as numpy array
            close_prices = np.array([candle.close for candle in candles])

            # Calculate MA based on type using TA-Lib
            if self._ma_type == 'sma':
                ma_values = talib.SMA(close_prices, timeperiod=period)
            elif self._ma_type == 'ema':
                ma_values = talib.EMA(close_prices, timeperiod=period)
            elif self._ma_type == 'wma':
                ma_values = talib.WMA(close_prices, timeperiod=period)
            else:
                # Should never reach here due to validation in __init__
                return self._error(f"Unsupported MA type '{self._ma_type}'")

            # Prepare the list for output
            ma_list = ma_values[~np.isnan(ma_values)].round(2).tolist()

            # Get the latest MA value (last non-NaN value)
            latest_ma = None
            for i in range(len(ma_values) - 1, -1, -1):
                if not np.isnan(ma_values[i]):
                    latest_ma = float(ma_values[i])
                    break

            if latest_ma is None:
                return self._error('Failed to compute MA: all values are NaN')

            # Build result object - will be serialized by SignalProcessor
            result_obj = {
                'ma_type': self._ma_type.upper(),
                'period': period,
                'ma': ma_list,
                'latest_ma': round(latest_ma, 2)
            }

            return Outcome(
                result=result_obj,
                computation=self.get_metadata()['name']
            )

        except Exception as e:
            self.logger.error(f"Error computing MA: {e}", exc_info=True)
            return self._error(str(e))

