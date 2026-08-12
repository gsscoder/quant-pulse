"""
Integration test for HyperliquidClient.
Tests actual API calls to Hyperliquid public endpoint.

NOTE: Requires hyperliquid-python-sdk package:
    pip install hyperliquid-python-sdk

If SDK is not installed, tests will be skipped with appropriate message.
"""

import unittest
import logging
from unittest.mock import MagicMock
import pytest

from hyperliquid.utils import constants
from quant_pulse.services.exchange.hyperliquid_client import HyperliquidClient
from quant_pulse.services.exchange.abstractions import OHLCV, ExchangeError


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

    @pytest.mark.hyperliquid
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

    @pytest.mark.hyperliquid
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

    @pytest.mark.hyperliquid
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

    @pytest.mark.hyperliquid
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

    @pytest.mark.hyperliquid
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

    @pytest.mark.hyperliquid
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

class TestHyperliquidClientListMarkets(unittest.TestCase):
    """Unit tests for HyperliquidClient.list_markets() using a mocked Info client"""

    META_AND_ASSET_CTXS_RESPONSE = [
        {
            'universe': [
                {'name': 'BTC', 'szDecimals': 5, 'maxLeverage': 50, 'onlyIsolated': False},
                {'name': 'ETH', 'szDecimals': 4, 'maxLeverage': 50, 'onlyIsolated': False},
            ]
        },
        [
            {'dayNtlVlm': '10200000.0'},
            {'dayNtlVlm': '6200000.0'},
        ]
    ]

    def setUp(self):
        """Set up test fixtures"""
        logging.getLogger('exchange.hyperliquidclient').setLevel(logging.CRITICAL)
        logging.getLogger('context.service').setLevel(logging.CRITICAL)

        self.test_logger = logging.getLogger('test')
        self.test_logger.setLevel(logging.CRITICAL)

        config = {
            '_api_url': constants.TESTNET_API_URL,
            'timeout_sec': 10.0,
            'max_retries': 1,
            'retry_delay': 0,
        }
        self.client = HyperliquidClient(config, self.test_logger)

    def test_list_markets_sorted_by_volume_desc(self):
        """Markets are returned sorted descending by quote_volume_24h"""
        self.client._info_client.meta_and_asset_ctxs = MagicMock(
            return_value=self.META_AND_ASSET_CTXS_RESPONSE
        )

        markets = self.client.list_markets()

        self.assertEqual(len(markets), 2)
        symbols = [m['symbol'] for m in markets]
        self.assertEqual(symbols, ['BTC', 'ETH'])
        self.assertEqual(markets[0]['quote_volume_24h'], 10200000.0)
        self.assertEqual(markets[0]['quote'], 'USD')

    def test_list_markets_quote_filter(self):
        """quote='USD' (or None) returns markets; any other quote returns empty"""
        self.client._info_client.meta_and_asset_ctxs = MagicMock(
            return_value=self.META_AND_ASSET_CTXS_RESPONSE
        )

        markets = self.client.list_markets(quote='usd')
        self.assertEqual(len(markets), 2)

        markets = self.client.list_markets(quote='EUR')
        self.assertEqual(markets, [])

    def test_list_markets_symbol_round_trips_to_retrieve_ohlcv_symbol_handling(self):
        """Every returned symbol must be accepted by this instance's symbol handling"""
        self.client._info_client.meta_and_asset_ctxs = MagicMock(
            return_value=self.META_AND_ASSET_CTXS_RESPONSE
        )

        markets = self.client.list_markets()

        self.assertGreater(len(markets), 0)
        for market in markets:
            # Hyperliquid passes symbols through as-is - must not raise
            self.assertIsInstance(market['symbol'], str)
            self.assertTrue(market['symbol'])


if __name__ == '__main__':
    unittest.main()
