"""
Unit tests for Context's signal handling core functionality.
Tests both standard signal binding and profile binding via Context/ConfigBuilder.

(Formerly tested the now-deleted SignalProcessor - coverage now lives on Context.)
"""

import unittest
import logging

from quant_pulse import Context, ConfigBuilder, OutcomeError


class TestContextSignalHandling(unittest.TestCase):
    """Test cases for Context signal computation"""

    def setUp(self):
        """Set up test fixtures"""
        self.logger = logging.getLogger('test')
        self.logger.setLevel(logging.CRITICAL)  # Suppress log output during tests

        # Minimal services configuration to satisfy handler dependencies
        self.minimal_services = {
            'cache_manager': {
                '_service': 'cache',
                '_binding': 'CacheManager',
                'max_items': 1000,
                'max_bytes': 10485760
            },
            'binance_client': {
                '_service': 'exchange/binance_client',
                '_binding': 'BinanceClient',
                '_api_url': 'https://testnet.binance.vision',
                'klines_path': '/api/v3/klines',
                'timeout_sec': 10.0,
                'max_retries': 1,
                'retry_delay': 0
            },
            'ohlcv_binance': {
                '_service': 'exchange/data_providers',
                '_binding': 'OHLCVFetcher',
                '_using': ['binance_client', 'cache_manager'],
                'ttl_1m': 60,
                'ttl_5m': 300,
                'ttl_1h': 3600,
                'ttl_1d': 86400,
                'ttl_default': 'closest'
            }
        }

    def _make_context(self, signals: dict) -> Context:
        cfg = {'signals': signals, 'services': self.minimal_services}
        return Context.from_dict(cfg, logger=self.logger)

    def test_standard_signal_binding(self):
        """Test processing a signal with profile binding"""
        signals = {
            'test_hello': {
                '_binding': 'hello_signal',
                'mood': 'happy'
            }
        }
        ctx = self._make_context(signals)

        try:
            sig = ctx.get_signal_handler('test_hello')
            result = sig.compute_signal('test', 'greet', {'subject': 'TestUser'})

            self.assertEqual(result.result, 'HAPPY_GREET')
            self.assertEqual(len(result.errors), 0)
            self.assertIn('greet_message', result.details)
            self.assertIn('TestUser', result.details['greet_message'])
            self.assertEqual(result.details['mood'], 'happy')
        finally:
            ctx.close()

    def test_profile_binding_happy(self):
        """Test processing a signal with profile binding (happy profile)"""
        signals = {
            'happy_hello': {
                '_binding': 'hello_signal',
                'mood': 'happy'
            }
        }
        ctx = self._make_context(signals)

        try:
            sig = ctx.get_signal_handler('happy_hello')
            result = sig.compute_signal('test', 'greet', {'subject': 'ProfileUser'})

            self.assertEqual(result.result, 'HAPPY_GREET')
            self.assertEqual(len(result.errors), 0)
            self.assertIn('greet_message', result.details)
            self.assertIn('ProfileUser', result.details['greet_message'])
            self.assertEqual(result.details['mood'], 'happy')
            self.assertIn(':)', result.details['greet_message'])
        finally:
            ctx.close()

    def test_profile_binding_normal(self):
        """Test processing a signal with profile binding (normal profile)"""
        signals = {
            'normal_hello': {
                '_binding': 'hello_signal',
                'mood': 'normal'
            }
        }
        ctx = self._make_context(signals)

        try:
            sig = ctx.get_signal_handler('normal_hello')
            result = sig.compute_signal('test', 'greet', {'subject': 'NormalUser'})

            self.assertEqual(result.result, 'NORMAL_GREET')
            self.assertEqual(len(result.errors), 0)
            self.assertIn('greet_message', result.details)
            self.assertIn('NormalUser', result.details['greet_message'])
            self.assertEqual(result.details['mood'], 'normal')
            self.assertIn(':|', result.details['greet_message'])
        finally:
            ctx.close()

    def test_different_profiles_different_results(self):
        """Test that different profiles produce different results"""
        signals = {
            'happy_hello': {'_binding': 'hello_signal', 'mood': 'happy'},
            'normal_hello': {'_binding': 'hello_signal', 'mood': 'normal'},
        }
        ctx = self._make_context(signals)

        try:
            happy_result = ctx.get_signal_handler('happy_hello').compute_signal(
                'test', 'greet', {'subject': 'User1'})
            normal_result = ctx.get_signal_handler('normal_hello').compute_signal(
                'test', 'greet', {'subject': 'User2'})

            self.assertEqual(happy_result.result, 'HAPPY_GREET')
            self.assertEqual(normal_result.result, 'NORMAL_GREET')
            self.assertNotEqual(happy_result.result, normal_result.result)
            self.assertIn(':)', happy_result.details['greet_message'])
            self.assertIn(':|', normal_result.details['greet_message'])
        finally:
            ctx.close()

    def test_invalid_target(self):
        """Test handling of unsupported target"""
        signals = {'happy_hello': {'_binding': 'hello_signal', 'mood': 'happy'}}
        ctx = self._make_context(signals)

        try:
            result = ctx.get_signal_handler('happy_hello').compute_signal(
                'unsupported_target', 'greet', {'subject': 'User'})

            self.assertIsNone(result.result)
            self.assertGreater(len(result.errors), 0)
            self.assertEqual(OutcomeError.INVALID_TARGET.value, list(result.errors.keys())[0].upper())
        finally:
            ctx.close()

    def test_invalid_operation(self):
        """Test handling of unsupported operation"""
        signals = {'happy_hello': {'_binding': 'hello_signal', 'mood': 'happy'}}
        ctx = self._make_context(signals)

        try:
            result = ctx.get_signal_handler('happy_hello').compute_signal(
                'test', 'invalid_operation', {'subject': 'User'})

            self.assertIsNone(result.result)
            self.assertGreater(len(result.errors), 0)
            self.assertEqual(OutcomeError.INVALID_OPERATION.value, list(result.errors.keys())[0].upper())
        finally:
            ctx.close()

    def test_missing_request_parameter(self):
        """Test handling of missing required request parameter"""
        signals = {'happy_hello': {'_binding': 'hello_signal', 'mood': 'happy'}}
        ctx = self._make_context(signals)

        try:
            # Missing 'subject' in request
            result = ctx.get_signal_handler('happy_hello').compute_signal('test', 'greet', {})

            self.assertIsNone(result.result)
            self.assertGreater(len(result.errors), 0)
            self.assertEqual(OutcomeError.INVALID_REQUEST.value, list(result.errors.keys())[0].upper())
        finally:
            ctx.close()


if __name__ == '__main__':
    unittest.main()
