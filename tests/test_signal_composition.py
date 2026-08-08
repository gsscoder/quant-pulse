"""
Unit tests for signal composition via Context.
Tests that handlers can call other signals (via self._ctx.get_signal_handler(...))
to build composite signals.
"""

import unittest
import logging
from typing import Optional, TYPE_CHECKING

from quant_pulse._core.handler_abc import SignalHandler, Outcome, DetailedOutcome
from quant_pulse import Context

if TYPE_CHECKING:
    from quant_pulse.context import Context as ContextType


# Mock signal handlers for testing composition
class MockTrendSignal(SignalHandler):
    """Mock trend signal that returns BULLISH or BEARISH"""

    def __init__(self, config: dict, logger: logging.Logger, context):
        super().__init__(config, logger, context)
        self._config = config
        self.logger = logger
        self._ctx = context

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return False

    def get_metadata(self):
        return {
            'unique_id': '44e9ec7f-56ec-4523-98d0-c34380190fff',
            'name': 'trend',
            'version': '0.1.0',
            'author': 'koder0x'
        }

    def _validate_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Optional[Outcome]:
        if signal_op != "analyze":
            return Outcome(result="INVALID_OP", computation=self.get_metadata()['name'])
        return None

    def _compute_signal_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Outcome:
        result = self._config.get('trend_result', 'NEUTRAL')
        self.logger.debug(f"MockTrendSignal config: {self._config}, result: {result}")
        return Outcome(result=result, computation=self.get_metadata()['name'])


class MockVolumeSignal(SignalHandler):
    """Mock volume signal that returns HIGH or LOW"""

    def __init__(self, config: dict, logger: logging.Logger, context):
        super().__init__(config, logger, context)
        self._config = config
        self.logger = logger
        self._ctx = context

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return False

    def get_metadata(self):
        return {
            'unique_id': 'e1cdf8c0-0067-449c-bc86-ced19d7017d5',
            'name': 'volume',
            'version': '0.1.0',
            'author': 'koder0x'
        }

    def _validate_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Optional[Outcome]:
        if signal_op != "analyze":
            return Outcome(result="INVALID_OP", computation=self.get_metadata()['name'])
        return None

    def _compute_signal_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Outcome:
        result = self._config.get('volume_result', 'MEDIUM')
        self.logger.debug(f"MockVolumeSignal config: {self._config}, result: {result}")
        return Outcome(result=result, computation=self.get_metadata()['name'])


class MockCompositeSignal(SignalHandler):
    """Mock composite signal that combines trend and volume signals"""

    def __init__(self, config: dict, logger: logging.Logger, context):
        super().__init__(config, logger, context)
        self._config = config
        self.logger = logger
        self._ctx = context

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return False

    def get_metadata(self):
        return {
            'unique_id': '98b3153c-39c7-40c9-a094-2628e0557758',
            'name': 'composite',
            'version': '0.1.0',
            'author': 'koder0x'
        }

    def _validate_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Optional[Outcome]:
        if signal_op != "analyze":
            return Outcome(result="INVALID_OP", computation=self.get_metadata()['name'])
        return None

    def _compute_signal_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Outcome:
        trend_result = self._ctx.get_signal_handler("test_trend").compute_signal(target, "analyze", {})
        volume_result = self._ctx.get_signal_handler("test_volume").compute_signal(target, "analyze", {})

        if trend_result.result == "BULLISH" and volume_result.result == "HIGH":
            return DetailedOutcome(
                result="STRONG_BUY",
                computation=self.get_metadata()['name'],
                details={"trend": trend_result.result, "volume": volume_result.result}
            )
        elif trend_result.result == "BEARISH" and volume_result.result == "LOW":
            return DetailedOutcome(
                result="STRONG_SELL",
                computation=self.get_metadata()['name'],
                details={"trend": trend_result.result, "volume": volume_result.result}
            )
        else:
            return DetailedOutcome(
                result="HOLD",
                computation=self.get_metadata()['name'],
                details={"trend": trend_result.result, "volume": volume_result.result}
            )


class MockDoubleCallSignal(SignalHandler):
    """Mock signal that calls the same sub-signal twice"""

    def __init__(self, config: dict, logger: logging.Logger, context):
        super().__init__(config, logger, context)
        self._config = config
        self.logger = logger
        self._ctx = context

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return False

    def get_metadata(self):
        return {
            'unique_id': '8fdb5009-8366-4b98-87ca-51d52fdc4613',
            'name': 'double_call',
            'version': '0.1.0',
            'author': 'koder0x'
        }

    def _validate_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Optional[Outcome]:
        if signal_op != "analyze":
            return Outcome(result="INVALID_OP", computation=self.get_metadata()['name'])
        return None

    def _compute_signal_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Outcome:
        first_call = self._ctx.get_signal_handler("test_trend").compute_signal(target, "analyze", {})
        second_call = self._ctx.get_signal_handler("test_trend").compute_signal(target, "analyze", {})

        results_match = first_call.result == second_call.result

        return DetailedOutcome(
            result="CONSISTENT" if results_match else "INCONSISTENT",
            computation=self.get_metadata()['name'],
            details={
                "first_call": first_call.result,
                "second_call": second_call.result,
                "results_match": results_match
            }
        )


def _make_context_with_handlers(logger, signals: dict, handler_classes: dict) -> Context:
    """
    Build a Context with no real services, then inject dummy handler
    classes directly into its (bundled-only) HandlerRegistry cache.
    """
    ctx = Context({}, {}, logger=logger)
    ctx._signals = signals
    for handler_name, handler_class in handler_classes.items():
        ctx._handler_registry._handler_classes[handler_name] = handler_class
    return ctx


class TestSignalComposition(unittest.TestCase):
    """Test signal composition via Context"""

    def setUp(self):
        """Set up test fixtures"""
        logging.getLogger().setLevel(logging.CRITICAL)
        self.test_logger = logging.getLogger('test')
        self.test_logger.setLevel(logging.CRITICAL)

    def test_composite_signal_strong_buy(self):
        """Test composite signal returns STRONG_BUY when trend is BULLISH and volume is HIGH"""
        signals = {
            'test_composite': {'_binding': 'composite_signal'},
            'test_trend': {'_binding': 'trend_signal', 'trend_result': 'BULLISH'},
            'test_volume': {'_binding': 'volume_signal', 'volume_result': 'HIGH'},
        }
        ctx = _make_context_with_handlers(self.test_logger, signals, {
            'trend_signal': MockTrendSignal,
            'volume_signal': MockVolumeSignal,
            'composite_signal': MockCompositeSignal,
        })

        try:
            result = ctx.get_signal_handler('test_composite').compute_signal('BTC/USDT', 'analyze', {})

            self.assertEqual(result.result, 'STRONG_BUY')
            self.assertIsInstance(result, DetailedOutcome)
            self.assertEqual(result.details['trend'], 'BULLISH')
            self.assertEqual(result.details['volume'], 'HIGH')
        finally:
            ctx.close()

    def test_composite_signal_strong_sell(self):
        """Test composite signal returns STRONG_SELL when trend is BEARISH and volume is LOW"""
        signals = {
            'test_composite': {'_binding': 'composite_signal'},
            'test_trend': {'_binding': 'trend_signal', 'trend_result': 'BEARISH'},
            'test_volume': {'_binding': 'volume_signal', 'volume_result': 'LOW'},
        }
        ctx = _make_context_with_handlers(self.test_logger, signals, {
            'trend_signal': MockTrendSignal,
            'volume_signal': MockVolumeSignal,
            'composite_signal': MockCompositeSignal,
        })

        try:
            result = ctx.get_signal_handler('test_composite').compute_signal('BTC/USDT', 'analyze', {})

            self.assertEqual(result.result, 'STRONG_SELL')
            self.assertEqual(result.details['trend'], 'BEARISH')
            self.assertEqual(result.details['volume'], 'LOW')
        finally:
            ctx.close()

    def test_composite_signal_hold(self):
        """Test composite signal returns HOLD for mixed signals"""
        signals = {
            'test_composite': {'_binding': 'composite_signal'},
            'test_trend': {'_binding': 'trend_signal', 'trend_result': 'BULLISH'},
            'test_volume': {'_binding': 'volume_signal', 'volume_result': 'LOW'},
        }
        ctx = _make_context_with_handlers(self.test_logger, signals, {
            'trend_signal': MockTrendSignal,
            'volume_signal': MockVolumeSignal,
            'composite_signal': MockCompositeSignal,
        })

        try:
            result = ctx.get_signal_handler('test_composite').compute_signal('ETH/USDT', 'analyze', {})

            self.assertEqual(result.result, 'HOLD')
            self.assertEqual(result.details['trend'], 'BULLISH')
            self.assertEqual(result.details['volume'], 'LOW')
        finally:
            ctx.close()

    def test_double_call_same_signal(self):
        """Test calling the same signal twice returns consistent results"""
        signals = {
            'test_double_call': {'_binding': 'double_call_signal'},
            'test_trend': {'_binding': 'trend_signal', 'trend_result': 'BULLISH'},
        }
        ctx = _make_context_with_handlers(self.test_logger, signals, {
            'trend_signal': MockTrendSignal,
            'double_call_signal': MockDoubleCallSignal,
        })

        try:
            result = ctx.get_signal_handler('test_double_call').compute_signal('BTC/USDT', 'analyze', {})

            self.assertEqual(result.result, 'CONSISTENT')
            self.assertEqual(result.details['first_call'], 'BULLISH')
            self.assertEqual(result.details['second_call'], 'BULLISH')
            self.assertTrue(result.details['results_match'])
        finally:
            ctx.close()


if __name__ == '__main__':
    unittest.main()
