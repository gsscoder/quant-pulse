"""
Directional Movement Index (DMI) Signal Handler
Produces DMI indicator signals including ADX, +DI, and -DI

Configuration example:
dmi_binance:
  _binding: dmi_signal
  ohlcv_service: ohlcv_binance

Example request:
{
  "period": 20,
  "timeframe": "1h"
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


class DMISignal(SignalHandler):
    """Directional Movement Index indicator signal handler"""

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
            raise ValueError("DMI signal requires 'ohlcv_service' in configuration")

    def __enter__(self):
        """Enter context manager"""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Exit context manager"""
        return False

    def get_metadata(self):
        """Return module metadata."""
        return {
            'unique_id': '8f4a2d1c-5e6b-4c3a-9d8f-7e2b1a4c5d6e',
            'name': 'dmi',
            'version': '0.1.0',
            'author': 'koder0x'
        }

    def generate_input(self) -> List[HandlerInput]:
        """
        Generate test inputs for handler verification.

        Returns:
            List with one HandlerInput containing default DMI parameters
        """
        from quant_pulse._core.handler_utils import get_target_for_ohlcv_service

        # Get target from OHLCV service name
        target = get_target_for_ohlcv_service(self._ohlcv_service_name)

        # Default DMI parameters
        request = {
            "period": 20,
            "timeframe": "1h"
        }

        return [
            HandlerInput(
                target=target,
                signal_op="compute_dmi",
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
        if signal_op.lower() != 'compute_dmi':
            return self._invalid_op(
                f"Unsupported operation '{signal_op}', only 'compute_dmi' is supported")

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
        Compute Directional Movement Index signal

        Args:
            target: Target identifier (symbol, e.g., \'BTC/USDT\')
            signal_op: Operation to perform
            request: Request data with parameters

        Returns:
            Outcome with DMI indicators (ADX, +DI, -DI) in result field as dict
        """
        try:
            # Extract parameters
            period = int(request['period'])
            timeframe = request['timeframe']

            # Get OHLCVFetcher service via Context
            ohlcv_fetcher = self._ctx.get_service(self._ohlcv_service_name)

            # Check service exists and has required method
            if not ohlcv_fetcher or not hasattr(ohlcv_fetcher, 'retrieve_ohlcv'):
                return self._error(f"OHLCV service '{self._ohlcv_service_name}' not found or invalid")

            # Fetch OHLCV data - need period + 100 candles for DMI warmup
            limit = period + 100
            candles = ohlcv_fetcher.retrieve_ohlcv(
                symbol=self._symbol,
                timeframe=timeframe,
                limit=limit
            )

            if not candles or len(candles) < period:
                return self._error(f"Insufficient candle data: need {period}, got {len(candles) if candles else 0}")

            # Extract high, low, close prices as numpy arrays
            high_prices = np.array([candle.high for candle in candles])
            low_prices = np.array([candle.low for candle in candles])
            close_prices = np.array([candle.close for candle in candles])

            # Calculate DMI indicators using TA-Lib
            adx_values = talib.ADX(high_prices, low_prices, close_prices, timeperiod=period)
            plus_di_values = talib.PLUS_DI(high_prices, low_prices, close_prices, timeperiod=period)
            minus_di_values = talib.MINUS_DI(high_prices, low_prices, close_prices, timeperiod=period)

            # Get the latest values (last non-NaN values)
            latest_adx = None
            latest_plus_di = None
            latest_minus_di = None

            for i in range(len(adx_values) - 1, -1, -1):
                if not np.isnan(adx_values[i]):
                    latest_adx = float(adx_values[i])
                    break

            for i in range(len(plus_di_values) - 1, -1, -1):
                if not np.isnan(plus_di_values[i]):
                    latest_plus_di = float(plus_di_values[i])
                    break

            for i in range(len(minus_di_values) - 1, -1, -1):
                if not np.isnan(minus_di_values[i]):
                    latest_minus_di = float(minus_di_values[i])
                    break

            if latest_adx is None or latest_plus_di is None or latest_minus_di is None:
                return self._error('Failed to compute DMI: insufficient data for calculation')

            # Build result object - will be serialized by SignalProcessor
            result_obj = {
                'adx': round(latest_adx, 2),
                'plus_di': round(latest_plus_di, 2),
                'minus_di': round(latest_minus_di, 2)
            }

            return Outcome(
                result=result_obj,
                computation=self.get_metadata()['name']
            )

        except Exception as e:
            self.logger.error(f"Error computing DMI: {e}", exc_info=True)
            return self._error(str(e))
