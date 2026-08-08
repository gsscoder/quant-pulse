"""
Momentum Quality Signal Handler
Pure metric handler that analyzes momentum characteristics through RSI analysis.

Answers: "Is the current move accelerating, steady, or exhausting?"

Emits sequences for LLM trajectory reasoning. No predictions, no backtesting.

Example config.yaml:
mntm_quality_hyperliquid:
  _binding: mntm_quality_signal
  ohlcv_service: ohlcv_hyperliquid

Example request:
{
  "timeframe": "1h",
  "rsi_period": 14,
  "sequence_length": 5,
  "divergence_lookback": 10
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


class MntmQualitySignal(SignalHandler):
    """
    Momentum Quality Signal Handler

    Analyzes momentum characteristics through RSI analysis, providing:
    - RSI sequences
    - RSI slope (rate of change)
    - Price slope (normalized rate of change)
    - Divergence scores (RSI vs price momentum comparison)
    - Overbought/oversold candle counts
    """

    def __init__(self, config: dict, logger: logging.Logger, context: 'Context'):
        super().__init__(config, logger, context)
        self._config = config
        self.logger = logger
        self._ctx = context

        # Get OHLCVFetcher service from configuration
        self._ohlcv_service_name = config.get('ohlcv_service')
        if not self._ohlcv_service_name:
            raise ValueError("Momentum Quality signal requires 'ohlcv_service' in configuration")

    def __enter__(self):
        """Enter context manager"""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Exit context manager"""
        return False

    @staticmethod
    def requires() -> List[Type[Union[Service, SignalHandler]]]:
        """No handler dependencies - only needs OHLCV service"""
        return []

    def get_metadata(self):
        """Return module metadata."""
        return {
            'unique_id': 'a4f8e2c9-1b3d-4e7a-9f2c-5d8a6b3e1c4f',
            'name': 'momentum_quality',
            'version': '1.0.0',
            'author': 'koder0x'
        }

    def generate_input(self) -> List[HandlerInput]:
        """
        Generate test inputs for handler verification.

        Returns:
            List with one HandlerInput containing default momentum quality parameters
        """
        from quant_pulse._core.handler_utils import get_target_for_ohlcv_service

        # Get target from OHLCV service name
        target = get_target_for_ohlcv_service(self._ohlcv_service_name)

        # Momentum quality parameters - only timeframe is required, others are optional
        request = {
            "timeframe": "1h"
        }

        return [
            HandlerInput(
                target=target,
                signal_op="compute_momentum",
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
        if signal_op.lower() != 'compute_momentum':
            return self._invalid_op(
                f"Unsupported operation '{signal_op}', only 'compute_momentum' is supported")

        # Validate request exists
        if not request:
            return self._invalid_req('Request data is required')

        # Validate required field: timeframe
        if 'timeframe' not in request:
            return self._invalid_req("Missing required field: timeframe")

        return None

    def _compute_signal_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Outcome:
        """
        Compute Momentum Quality metrics

        Args:
            target: Target identifier (symbol, e.g., \'BTC/USDT\')
            signal_op: Operation to perform
            request: Request data with parameters

        Returns:
            Outcome with momentum quality metrics
        """
        try:
            # Extract parameters with defaults
            timeframe = request['timeframe']
            rsi_period = request.get('rsi_period', 14)
            sequence_length = request.get('sequence_length', 5)
            divergence_lookback = request.get('divergence_lookback', 10)

            # Validate parameters
            try:
                rsi_period = int(rsi_period)
                sequence_length = int(sequence_length)
                divergence_lookback = int(divergence_lookback)

                if rsi_period <= 0 or sequence_length <= 0 or divergence_lookback <= 0:
                    return self._invalid_req("All numeric parameters must be positive")
            except (ValueError, TypeError):
                return self._invalid_req("Numeric parameters must be integers")            # Get OHLCVFetcher service via Context
            ohlcv_fetcher = self._ctx.get_service(self._ohlcv_service_name)

            if not ohlcv_fetcher or not hasattr(ohlcv_fetcher, 'retrieve_ohlcv'):
                return self._error(f"OHLCV service '{self._ohlcv_service_name}' not found or invalid")

            # Calculate minimum candles needed
            # RSI needs warmup + we need enough for slopes and divergence lookback
            min_candles = rsi_period + sequence_length + divergence_lookback + 3  # +3 for slope calculations
            limit = min_candles + 50  # Add buffer for RSI warmup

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

            # Calculate RSI using TA-Lib
            rsi_values = talib.RSI(close_prices, timeperiod=rsi_period)

            # Remove NaN values from the beginning
            valid_idx = ~np.isnan(rsi_values)
            valid_rsi = rsi_values[valid_idx]
            valid_close = close_prices[valid_idx]

            if len(valid_rsi) < sequence_length + divergence_lookback:
                return self._error(
                    f"Insufficient valid RSI data after warmup: need {sequence_length + divergence_lookback}, "
                    f"got {len(valid_rsi)}"
                )

            # Calculate sequences - take last sequence_length values
            rsi_sequence = valid_rsi[-sequence_length:].tolist()

            # Calculate slopes for RSI and price over the sequence
            rsi_slope = self._calculate_slopes(valid_rsi, sequence_length)
            price_slope = self._calculate_slopes(valid_close, sequence_length, as_percent=True)

            # Calculate divergence scores
            divergence_score = self._calculate_divergence(rsi_slope, price_slope)

            # Count overbought/oversold candles
            candles_overbought = self._count_consecutive_condition(valid_rsi, lambda x: x > 70)
            candles_oversold = self._count_consecutive_condition(valid_rsi, lambda x: x < 30)

            # Build result object
            result_obj = {
                'rsi': [round(x, 2) for x in rsi_sequence],
                'rsi_slope': [round(x, 3) for x in rsi_slope],
                'price_slope': [round(x, 3) for x in price_slope],
                'divergence_score': [round(x, 3) for x in divergence_score],
                'candles_overbought': candles_overbought,
                'candles_oversold': candles_oversold
            }

            return Outcome(
                result=result_obj,
                computation=self.get_metadata()['name']
            )

        except Exception as e:
            self.logger.error(f"Error computing Momentum Quality: {e}", exc_info=True)
            return self._error(str(e))

    def _calculate_slopes(self, values: np.ndarray, sequence_length: int, lookback: int = 3, 
                        as_percent: bool = False) -> List[float]:
        """
        Calculate slope for each point in the sequence.

        Args:
            values: Full array of values (RSI or price)
            sequence_length: Number of values to return
            lookback: Number of candles to use for slope calculation
            as_percent: If True, return percent change per candle (for price normalization)

        Returns:
            List of slopes (one per sequence point)
        """
        slopes = []

        for i in range(sequence_length):
            end_idx = len(values) - sequence_length + i + 1
            start_idx = max(0, end_idx - lookback)
            window = values[start_idx:end_idx]

            if len(window) >= 2 and window[0] != 0:
                if as_percent:
                    # Percent change per candle
                    pct_change = ((window[-1] - window[0]) / window[0]) * 100
                    slope = pct_change / (len(window) - 1)
                else:
                    # Absolute change per candle
                    slope = (window[-1] - window[0]) / (len(window) - 1)
                slopes.append(float(slope))
            else:
                slopes.append(0.0)

        return slopes

    def _calculate_divergence(self, rsi_slope: List[float], price_slope_pct: List[float]) -> List[float]:
        """
        Calculate divergence score between RSI slope and price slope.

        Both are now comparable scales:
        - rsi_slope: RSI points per candle (typically -5 to +5)
        - price_slope_pct: percent per candle (typically -0.5 to +0.5)

        Score interpretation:
        - Positive: RSI strengthening relative to price (bullish pressure building)
        - Negative: RSI weakening relative to price (bearish divergence forming)

        Returns:
            List of divergence scores (typically -10 to +10 range)
        """
        divergence = []

        for rsi_s, price_s in zip(rsi_slope, price_slope_pct):
            # Scale price_slope_pct to match RSI magnitude
            # 0.5% price move ≈ 5 RSI points in "normal" conditions
            div = rsi_s - (price_s * 10)
            divergence.append(round(float(div), 2))

        return divergence

    def _count_consecutive_condition(self, values: np.ndarray, condition) -> int:
        """
        Count consecutive candles from the end that meet a condition.

        Args:
            values: Array of values to check
            condition: Lambda function that returns True/False

        Returns:
            Count of consecutive candles meeting condition from current
        """
        count = 0

        # Start from the end and count backwards
        for i in range(len(values) - 1, -1, -1):
            if condition(values[i]):
                count += 1
            else:
                break

        return count
