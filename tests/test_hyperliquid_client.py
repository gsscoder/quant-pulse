"""
Integration test for HyperliquidClient.
Tests actual API calls to Hyperliquid public endpoint.

NOTE: Requires hyperliquid-python-sdk package:
    pip install hyperliquid-python-sdk

If SDK is not installed, tests will be skipped with appropriate message.
"""

import unittest
import logging
import pytest
import os

from hyperliquid.utils import constants
from quant_pulse.services.exchange.hyperliquid_client import HyperliquidClient
from quant_pulse.services.exchange.abstractions import OHLCV


class TestHyperliquidClient(unittest.TestCase):
    """Integration tests for HyperliquidClient"""

    def setUp(self):
        """Set up test fixtures"""
        # Suppress debug logs
        logging.getLogger('exchange.hyperliquidclient').setLevel(logging.WARNING)
        logging.getLogger('context.service').setLevel(logging.CRITICAL)

        # Create test logger
        self.test_logger = logging.getLogger('test')
        self.test_logger.setLevel(logging.CRITICAL)

        # Probe whether the Hyperliquid SDK can initialize against the testnet.
        # The SDK's Info.__init__ fetches live spot_meta and may raise IndexError
        # when the testnet returns inconsistent token index data.
        try:
            from hyperliquid.info import Info
            Info(base_url=constants.TESTNET_API_URL, skip_ws=True)
        except IndexError:
            self.skipTest(
                "Hyperliquid testnet spot_meta is inconsistent (SDK IndexError). "
                "Skipping integration tests."
            )
        except Exception:
            pass  # Other errors (network, etc.) will surface in individual tests

    @pytest.mark.skipif(
        os.getenv('SKIP_REST', '').lower() == "true",
        reason='Skipping because SKIP_TEST is set to true'
    )
    def test_initialize_hyperliquid_client_perpetuals(self):
        """Test initializing HyperliquidClient for perpetuals market"""
        config = {
            '_api_url': constants.TESTNET_API_URL,
            'timeout_sec': 10.0,
            'max_retries': 2,
            'retry_delay': 1.0
        }

        with HyperliquidClient(config, self.test_logger) as client:
            self.assertEqual(client.get_exchange_name(), 'Hyperliquid')
            self.assertIsNotNone(client._info_client)

    @pytest.mark.skipif(
        os.getenv('SKIP_REST', '').lower() == "true",
        reason='Skipping because SKIP_TEST is set to true'
    )
    def test_retrieve_btc_perpetual_candles(self):
        """Test retrieving real BTC perpetual candles from Hyperliquid testnet"""
        config = {
            '_api_url': constants.TESTNET_API_URL,
            'timeout_sec': 10.0,
            'max_retries': 2,
            'retry_delay': 1.0
        }

        with HyperliquidClient(config, self.test_logger) as client:
            # Fetch 5 recent 1-hour candles
            candles = client.retrieve_ohlcv(
                symbol="BTC",
                timeframe="1h",
                limit=5
            )

            # Verify response
            self.assertIsInstance(candles, list)
            self.assertGreater(len(candles), 0)
            # Allow some flexibility in count (API might return limit +/- 1)
            self.assertLessEqual(len(candles), 10)

            # Verify first candle structure
            first_candle = candles[0]
            self.assertIsInstance(first_candle, OHLCV)
            self.assertEqual(first_candle.symbol, "BTC")
            self.assertGreater(first_candle.timestamp, 0)
            self.assertGreater(first_candle.open, 0)
            self.assertGreater(first_candle.high, 0)
            self.assertGreater(first_candle.low, 0)
            self.assertGreater(first_candle.close, 0)
            self.assertGreaterEqual(first_candle.volume, 0)

            # Verify OHLCV validation (high >= low, etc.)
            self.assertGreaterEqual(first_candle.high, first_candle.low)
            self.assertGreaterEqual(first_candle.high, first_candle.open)
            self.assertGreaterEqual(first_candle.high, first_candle.close)
            self.assertLessEqual(first_candle.low, first_candle.open)
            self.assertLessEqual(first_candle.low, first_candle.close)

            # Verify candles are in chronological order
            if len(candles) > 1:
                self.assertLess(candles[0].timestamp, candles[1].timestamp)

            print(f"\nSuccessfully retrieved {len(candles)} BTC perpetual 1h candles from Hyperliquid")
            print(f"Latest candle: Open=${first_candle.open:,.2f}, High=${first_candle.high:,.2f}, "
                  f"Low=${first_candle.low:,.2f}, Close=${first_candle.close:,.2f}")

    @pytest.mark.skipif(
        os.getenv('SKIP_REST', '').lower() == "true",
        reason='Skipping because SKIP_TEST is set to true'
    )
    def test_supported_timeframes(self):
        """Test that all supported timeframes work"""
        config = {
            '_api_url': constants.TESTNET_API_URL,
            'timeout_sec': 10.0,
            'max_retries': 2,
            'retry_delay': 1.0
        }

        with HyperliquidClient(config, self.test_logger) as client:
            # Test each supported timeframe
            for timeframe in ['1m', '5m', '15m', '1h', '4h', '1d']:
                candles = client.retrieve_ohlcv("BTC", timeframe, limit=2)
                self.assertGreater(len(candles), 0, f"No candles returned for {timeframe}")
                self.assertIsInstance(candles[0], OHLCV)

    @pytest.mark.skipif(
        os.getenv('SKIP_REST', '').lower() == "true",
        reason='Skipping because SKIP_TEST is set to true'
    )
    def test_symbol_passthrough(self):
        """Test that symbols are passed through to API as-is"""
        config = {
            '_api_url': constants.TESTNET_API_URL,
            'timeout_sec': 10.0,
            'max_retries': 2,
            'retry_delay': 1.0
        }

        with HyperliquidClient(config, self.test_logger) as client:
            # Symbol is passed through as-is to the API
            candles = client.retrieve_ohlcv("BTC", "1h", limit=1)
            self.assertGreater(len(candles), 0)

    @pytest.mark.skipif(
        os.getenv('SKIP_REST', '').lower() == "true",
        reason='Skipping because SKIP_TEST is set to true'
    )
    def test_retrieve_eth_perpetual(self):
        """Test retrieving ETH perpetual candles"""
        config = {
            '_api_url': constants.TESTNET_API_URL,
            'timeout_sec': 10.0,
            'max_retries': 2,
            'retry_delay': 1.0
        }

        with HyperliquidClient(config, self.test_logger) as client:
            candles = client.retrieve_ohlcv("ETH", "1h", limit=3)

            self.assertGreater(len(candles), 0)
            self.assertEqual(candles[0].symbol, "ETH")
            self.assertIsInstance(candles[0], OHLCV)

    def test_limit_enforcement(self):
        """Test that limit parameter is enforced (max 500)"""
        config = {
            '_api_url': constants.TESTNET_API_URL,
            'timeout_sec': 10.0,
            'max_retries': 2,
            'retry_delay': 1.0
        }

        with HyperliquidClient(config, self.test_logger) as client:
            # Request more than 500 - should be capped
            candles = client.retrieve_ohlcv("BTC", "1h", limit=1000)
            # Should return at most ~500 candles (allow some margin for API behavior)
            self.assertLessEqual(len(candles), 510)

if __name__ == '__main__':
    unittest.main()
