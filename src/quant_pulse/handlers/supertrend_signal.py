"""
Supertrend Signal Handler
Calculates Supertrend indicator for trend detection

Supertrend uses ATR and price bands to identify trend direction:
- Uptrend: price stays above lower band
- Downtrend: price stays below upper band

Configuration example:
supertrend_binance:
  _binding: supertrend_signal
  ohlcv_service: ohlcv_binance
  atr_signal: atr_binance

Example request:
{
  "atr_period": 10,
  "multiplier": 3.0,
  "timeframe": "1h"
}
"""

from quant_pulse._core.handler_abc import Outcome, SignalHandler, HandlerInput
from quant_pulse._core.metadata import HandlerDescriptor
from quant_pulse.services.exchange.data_providers import OHLCVFetcher
import logging
from typing import Optional, List, Type, Union, TYPE_CHECKING
import numpy as np

if TYPE_CHECKING:
    from quant_pulse.context import Context
    from quant_pulse.handlers.atr_signal import ATRSignal


class SupertrendSignal(SignalHandler):
    """Supertrend indicator signal handler"""

    @staticmethod
    def requires() -> List[Type[Union['Service', SignalHandler]]]:
        """Declare dependencies on OHLCVFetcher service and ATRSignal handler"""
        from quant_pulse.handlers.atr_signal import ATRSignal
        return [OHLCVFetcher, ATRSignal]

    def __init__(self, config: dict, logger: logging.Logger, context: 'Context'):
        super().__init__(config, logger, context)
        self._config = config
        self.logger = logger
        self._ctx = context

        # Get OHLCVFetcher service from configuration
        self._ohlcv_service_name = config.get('ohlcv_service')
        if not self._ohlcv_service_name:
            raise ValueError("Supertrend signal requires 'ohlcv_service' in configuration")

        # Get ATR signal profile reference
        self._atr_signal_profile = config.get('atr_signal')
        if not self._atr_signal_profile:
            raise ValueError("Supertrend signal requires 'atr_signal' config parameter with ATR signal profile name")

    def __enter__(self):
        """Enter context manager"""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Exit context manager"""
        return False

    def get_metadata(self):
        """Return module metadata."""
        return {
            'unique_id': 'b7f3e8a2-9c4d-4e1f-a5b6-3d8c7f2e1a9b',
            'name': 'supertrend',
            'version': '0.1.0',
            'author': 'koder0x'
        }

    def generate_input(self) -> List[HandlerInput]:
        """
        Generate test inputs for handler verification.

        Returns:
            List with one HandlerInput containing default supertrend parameters
        """
        from quant_pulse._core.handler_utils import get_target_for_ohlcv_service

        # Get target from OHLCV service name
        target = get_target_for_ohlcv_service(self._ohlcv_service_name)

        # Default supertrend parameters
        request = {
            "atr_period": 10,
            "multiplier": 3.0,
            "timeframe": "1h"
        }

        return [
            HandlerInput(
                target=target,
                signal_op="compute_supertrend",
                request=request
            )
        ]

    def get_descriptor(self) -> HandlerDescriptor:
        """
        Return a hand-authored descriptor reflecting the real _validate_impl rules.

        Note: Supertrend composes ATRSignal internally (it calls the configured
        atr_signal profile's compute_signal('compute_atr', ...) to source its ATR
        array) but that is an internal implementation detail. This descriptor only
        describes Supertrend's own public contract: the params it accepts
        (atr_period/multiplier/timeframe) and the fields it itself returns.
        """
        return HandlerDescriptor(
            tells="Which direction the trend is in and where the volatility-adjusted stop/flip bands sit",
            ops={
                'compute_supertrend': {
                    'atr_period': {
                        'type': 'int', 'default': 10, 'min': 1, 'required': True
                    },
                    'multiplier': {
                        'type': 'float', 'default': 3.0, 'min': 0, 'required': True
                    },
                    'timeframe': {
                        'type': 'str', 'default': '1h', 'required': True
                    },
                }
            },
            returns={
                'trend': "Current trend direction: 'uptrend' or 'downtrend'",
                'supertrend': 'Latest Supertrend line value (the active band price for the current trend)',
                'upper_band': 'Latest final upper band value',
                'lower_band': 'Latest final lower band value',
                'close': 'Latest close price used in the calculation',
                'atr_period': 'ATR lookback period used for this computation, echoed back',
                'multiplier': 'ATR multiplier used to widen the bands, echoed back',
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
        if signal_op.lower() != 'compute_supertrend':
            return self._invalid_op(
                f"Unsupported operation '{signal_op}', only 'compute_supertrend' is supported")

        # Validate request exists
        if not request:
            return self._invalid_req('Request data is required')

        # Validate required fields
        required_fields = ['atr_period', 'multiplier', 'timeframe']
        missing_fields = [field for field in required_fields if field not in request]

        if missing_fields:
            return self._invalid_req(f"Missing required fields: {', '.join(missing_fields)}")

        # Validate atr_period is positive integer
        try:
            atr_period = int(request['atr_period'])
            if atr_period <= 0:
                return self._invalid_req(f"atr_period must be positive, got {atr_period}")
        except (ValueError, TypeError):
            return self._invalid_req(f"atr_period must be an integer, got {request.get('atr_period')}")

        # Validate multiplier is positive float
        try:
            multiplier = float(request['multiplier'])
            if multiplier <= 0:
                return self._invalid_req(f"multiplier must be positive, got {multiplier}")
        except (ValueError, TypeError):
            return self._invalid_req(f"multiplier must be a number, got {request.get('multiplier')}")

        return None

    def _compute_signal_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Outcome:
        """
        Compute Supertrend signal

        Args:
            target: Target identifier (symbol, e.g., \'BTC/USDT\')
            signal_op: Operation to perform
            request: Request data with parameters

        Returns:
            Outcome with Supertrend indicator (trend, upper_band, lower_band) in result field
        """
        try:
            # Extract parameters
            atr_period = int(request['atr_period'])
            multiplier = float(request['multiplier'])
            timeframe = request['timeframe']

            # Get OHLCVFetcher service via Context
            ohlcv_fetcher = self._ctx.get_service(self._ohlcv_service_name)

            # Check service exists and has required method
            if not ohlcv_fetcher or not hasattr(ohlcv_fetcher, 'retrieve_ohlcv'):
                return self._error(f"OHLCV service '{self._ohlcv_service_name}' not found or invalid")

            # Fetch OHLCV data - need enough candles for ATR warmup + supertrend calculation
            limit = atr_period + 100
            candles = ohlcv_fetcher.retrieve_ohlcv(
                symbol=self._symbol,
                timeframe=timeframe,
                limit=limit
            )

            if not candles or len(candles) < atr_period + 1:
                return self._error(f"Insufficient candle data: need {atr_period + 1}, got {len(candles) if candles else 0}")

            # Call ATR signal to get ATR values
            atr_request = {
                'period': atr_period,
                'timeframe': timeframe
            }

            self.logger.debug(f"Calling ATR profile '{self._atr_signal_profile}' for ATR calculation")
            atr_outcome = self._ctx.get_signal_handler(self._atr_signal_profile).compute_signal(
                target,
                'compute_atr',
                atr_request
            )

            # Check if ATR call succeeded
            if atr_outcome.errors:
                return self._error(f"Failed to compute ATR: {atr_outcome.errors}")

            # Extract ATR array from result
            atr_array = np.array(atr_outcome.result.get('atr', []))

            if len(atr_array) == 0:
                return self._error('ATR calculation returned empty array')

            # Extract price data as numpy arrays
            high_prices = np.array([candle.high for candle in candles])
            low_prices = np.array([candle.low for candle in candles])
            close_prices = np.array([candle.close for candle in candles])

            # Calculate basic band (HL/2)
            basic_band = (high_prices + low_prices) / 2

            # Align arrays - ATR array might be shorter due to warmup period
            # We need to trim the beginning of price arrays to match ATR length
            price_offset = len(basic_band) - len(atr_array)
            if price_offset < 0:
                return self._error(f"ATR array longer than price data: atr={len(atr_array)}, prices={len(basic_band)}")

            aligned_basic_band = basic_band[price_offset:]
            aligned_close = close_prices[price_offset:]

            # Calculate upper and lower bands
            upper_band = aligned_basic_band + (multiplier * atr_array)
            lower_band = aligned_basic_band - (multiplier * atr_array)

            # Initialize supertrend arrays
            final_upper_band = np.zeros(len(upper_band))
            final_lower_band = np.zeros(len(lower_band))
            supertrend = np.zeros(len(aligned_close))
            trend = np.zeros(len(aligned_close), dtype=int)  # 1 = uptrend, -1 = downtrend

            # Calculate Supertrend logic
            for i in range(len(aligned_close)):
                if i == 0:
                    # Initialize first values
                    final_upper_band[i] = upper_band[i]
                    final_lower_band[i] = lower_band[i]
                    # Initial trend based on close vs bands
                    if aligned_close[i] <= final_upper_band[i]:
                        supertrend[i] = final_upper_band[i]
                        trend[i] = -1  # downtrend
                    else:
                        supertrend[i] = final_lower_band[i]
                        trend[i] = 1  # uptrend
                else:
                    # Update upper band
                    if upper_band[i] < final_upper_band[i-1] or aligned_close[i-1] > final_upper_band[i-1]:
                        final_upper_band[i] = upper_band[i]
                    else:
                        final_upper_band[i] = final_upper_band[i-1]

                    # Update lower band
                    if lower_band[i] > final_lower_band[i-1] or aligned_close[i-1] < final_lower_band[i-1]:
                        final_lower_band[i] = lower_band[i]
                    else:
                        final_lower_band[i] = final_lower_band[i-1]

                    # Determine trend
                    if trend[i-1] == 1:  # Was uptrend
                        if aligned_close[i] <= final_lower_band[i]:
                            trend[i] = -1  # Switch to downtrend
                            supertrend[i] = final_upper_band[i]
                        else:
                            trend[i] = 1  # Stay in uptrend
                            supertrend[i] = final_lower_band[i]
                    else:  # Was downtrend
                        if aligned_close[i] >= final_upper_band[i]:
                            trend[i] = 1  # Switch to uptrend
                            supertrend[i] = final_lower_band[i]
                        else:
                            trend[i] = -1  # Stay in downtrend
                            supertrend[i] = final_upper_band[i]

            # Get latest values
            latest_trend = 'uptrend' if trend[-1] == 1 else 'downtrend'
            latest_upper_band = float(final_upper_band[-1])
            latest_lower_band = float(final_lower_band[-1])
            latest_supertrend = float(supertrend[-1])
            latest_close = float(aligned_close[-1])

            # Build result object
            result_obj = {
                'trend': latest_trend,
                'supertrend': round(latest_supertrend, 2),
                'upper_band': round(latest_upper_band, 2),
                'lower_band': round(latest_lower_band, 2),
                'close': round(latest_close, 2),
                'atr_period': atr_period,
                'multiplier': multiplier
            }

            return Outcome(
                result=result_obj,
                computation=self.get_metadata()['name']
            )

        except Exception as e:
            self.logger.error(f"Error computing Supertrend: {e}", exc_info=True)
            return self._error(str(e))
