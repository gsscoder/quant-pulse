"""
RSI Signal Handler
Produces RSI (Relative Strength Index) indicator signals

Example config.yaml:
rsi_btc:
  _binding: rsi_signal
  ohlcv_service: binance_ohlcv

Example request:
{
  "period": 14,
  "timeframe": "1h"
}
"""

from quant_pulse._core.handler_abc import Outcome, SignalHandler, HandlerInput
from quant_pulse._core.metadata import HandlerDescriptor
import logging
from typing import Optional, List, TYPE_CHECKING
import numpy as np
import talib

if TYPE_CHECKING:
    from quant_pulse.context import Context


class RSISignal(SignalHandler):
    """RSI indicator signal handler"""

    def __init__(self, config: dict, logger: logging.Logger, context: 'Context'):
        super().__init__(config, logger, context)
        self._config = config
        self.logger = logger
        self._ctx = context

        # Get OHLCVFetcher service from configuration
        self._ohlcv_service_name = config.get('ohlcv_service')
        if not self._ohlcv_service_name:
            raise ValueError("RSI signal requires 'ohlcv_service' in configuration")

    def __enter__(self):
        """Enter context manager"""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Exit context manager"""
        return False

    def get_metadata(self):
        """Return module metadata."""
        return {
            'unique_id': '0be7ff4e-2931-4bac-beac-d2dd28ea1648',
            'name': 'rsi',
            'version': '0.1.0',
            'author': 'koder0x'
        }

    def generate_input(self) -> List[HandlerInput]:
        """
        Generate test inputs for handler verification.

        Returns:
            List with one HandlerInput containing default RSI parameters
        """
        from quant_pulse._core.handler_utils import get_target_for_ohlcv_service

        # Get target from OHLCV service name
        target = get_target_for_ohlcv_service(self._ohlcv_service_name)

        # Default RSI parameters: period=14, timeframe=1h
        request = {
            "period": 14,
            "timeframe": "1h"
        }

        return [
            HandlerInput(
                target=target,
                signal_op="compute_rsi",
                request=request
            )
        ]

    def get_descriptor(self) -> HandlerDescriptor:
        """Return a hand-authored descriptor reflecting the real _validate_impl rules."""
        return HandlerDescriptor(
            tells="How overbought or oversold a market is, via momentum on recent closes",
            ops={
                'compute_rsi': {
                    'period': {
                        'type': 'int', 'default': 14, 'min': 1, 'required': True
                    },
                    'timeframe': {
                        'type': 'str', 'default': '1h', 'required': True
                    },
                }
            },
            returns={
                'symbol': 'Target symbol the RSI was computed for',
                'latest_rsi': 'Most recent RSI value (0-100)',
                'rsi': 'List of RSI values over the lookback window, oldest to newest',
                'regime': "Classification of latest_rsi: 'overbought' (>=70), 'oversold' (<=30), or 'neutral'",
            },
        )

    def _validate_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Optional[Outcome]:
        """
        Validate request parameters

        Args:
            target: Target identifier (symbol, e.g., 'BTC/USDT')
            signal_op: Operation to perform
            request: Request data with required parameters

        Returns:
            None if valid, Outcome with error if invalid
        """

        # Store symbol
        self._symbol = target

        # Validate operation
        if signal_op.lower() != 'compute_rsi':
            return self._invalid_op(
                f"Unsupported operation '{signal_op}', only 'compute_rsi' is supported")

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
        Compute RSI signal

        Args:
            target: Target identifier (symbol, e.g., 'BTC/USDT')
            signal_op: Operation to perform
            request: Request data with parameters

        Returns:
            Outcome with symbol, RSI value and regime in result field as JSON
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

            # Fetch OHLCV data - need period + 100 candles for RSI warmup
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

            # Calculate RSI using TA-Lib
            rsi_values = talib.RSI(close_prices, timeperiod=period)

            # Prepare the list for output
            rsi_list = rsi_values[~np.isnan(rsi_values)].round(2).tolist()

            # Get the latest RSI value (last non-NaN value)
            latest_rsi = None
            for i in range(len(rsi_values) - 1, -1, -1):
                if not np.isnan(rsi_values[i]):
                    latest_rsi = float(rsi_values[i])
                    break

            if latest_rsi is None:
                return self._error('Failed to compute RSI: all values are NaN')

            # Determine regime
            if latest_rsi >= 70:
                regime = 'overbought'
            elif latest_rsi <= 30:
                regime = 'oversold'
            else:
                regime = 'neutral'

            # Build result object - will be serialized by SignalProcessor
            result_obj = {
                'symbol': self._symbol,
                'latest_rsi': latest_rsi,
                'rsi': rsi_list,
                'regime': regime
            }

            return Outcome(
                result=result_obj,
                computation=self.get_metadata()['name']
            )

        except Exception as e:
            self.logger.error(f"Error computing RSI: {e}", exc_info=True)
            return self._error(str(e))
