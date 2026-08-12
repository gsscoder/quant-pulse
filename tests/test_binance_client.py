"""
Integration test for BinanceClient.
Tests actual API calls to Binance public endpoint.
"""

import unittest
import logging
from unittest.mock import MagicMock
import pytest

from quant_pulse.services.exchange.binance_client import BinanceClient
from quant_pulse.services.exchange.abstractions import OHLCV
from mock_types import MockResponse


class TestBinanceClient(unittest.TestCase):
    """Integration tests for BinanceClient"""

    def setUp(self):
        """Set up test fixtures"""
        # Suppress debug logs
        logging.getLogger('exchange.binanceclient').setLevel(logging.WARNING)
        logging.getLogger('context.service').setLevel(logging.CRITICAL)

        # Create test logger
        self.test_logger = logging.getLogger('test')
        self.test_logger.setLevel(logging.CRITICAL)

    @pytest.mark.binance_spot
    def test_retrieve_btc_usdt_candles(self):
        """Test retrieving real BTCUSDT candles from Binance testnet"""
        config = {
            '_api_url': 'https://testnet.binance.vision',
            'klines_path': '/api/v3/klines',
            'timeout_sec': 10.0,
            'max_retries': 2,
            'retry_delay': 1.0
        }

        with BinanceClient(config, self.test_logger) as client:
            # Fetch 10 recent 1-hour candles (Binance requires BTCUSDT format)
            candles = client.retrieve_ohlcv(
                symbol="BTCUSDT",
                timeframe="1h",
                limit=10
            )

            # Verify response
            self.assertIsInstance(candles, list)
            self.assertGreater(len(candles), 0)
            self.assertLessEqual(len(candles), 10)

            # Verify first candle structure
            first_candle = candles[0]
            self.assertIsInstance(first_candle, OHLCV)
            self.assertEqual(first_candle.symbol, "BTCUSDT")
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

            print(f"\nSuccessfully retrieved {len(candles)} BTCUSDT 1h candles from Binance")
            print(f"Latest candle: Open={first_candle.open}, High={first_candle.high}, "
                  f"Low={first_candle.low}, Close={first_candle.close}")

    @pytest.mark.binance_mf
    def test_retrieve_btc_usdt_futures_candles(self):
        """Test retrieving real BTCUSDT futures candles from Binance USDT-M testnet"""
        config = {
            '_api_url': 'https://testnet.binancefuture.com',
            'klines_path': '/fapi/v1/klines',
            'timeout_sec': 10.0,
            'max_retries': 2,
            'retry_delay': 1.0
        }

        with BinanceClient(config, self.test_logger) as client:
            # Fetch 10 recent 1-hour candles (Binance requires BTCUSDT format)
            candles = client.retrieve_ohlcv(
                symbol="BTCUSDT",
                timeframe="1h",
                limit=10
            )

            # Verify response
            self.assertIsInstance(candles, list)
            self.assertGreater(len(candles), 0)
            self.assertLessEqual(len(candles), 10)

            # Verify first candle structure
            first_candle = candles[0]
            self.assertIsInstance(first_candle, OHLCV)
            self.assertEqual(first_candle.symbol, "BTCUSDT")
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

            print(f"\nSuccessfully retrieved {len(candles)} BTCUSDT 1h futures candles from Binance USDT-M")
            print(f"Latest candle: Open={first_candle.open}, High={first_candle.high}, "
                  f"Low={first_candle.low}, Close={first_candle.close}")


class TestBinanceClientListMarkets(unittest.TestCase):
    """Unit tests for BinanceClient.list_markets() using a mocked session"""

    TICKER_24HR_RESPONSE = [
        {'symbol': 'BTCUSDT', 'quoteVolume': '10200000.0'},
        {'symbol': 'ETHUSDT', 'quoteVolume': '6200000.0'},
        {'symbol': 'BTCEUR', 'quoteVolume': '2760000.0'},
    ]

    def setUp(self):
        """Set up test fixtures"""
        logging.getLogger('exchange.binanceclient').setLevel(logging.CRITICAL)
        logging.getLogger('context.service').setLevel(logging.CRITICAL)

        self.test_logger = logging.getLogger('test')
        self.test_logger.setLevel(logging.CRITICAL)

        config = {
            '_api_url': 'https://testnet.binance.vision',
            'klines_path': '/api/v3/klines',
            'timeout_sec': 10.0,
            'max_retries': 1,
            'retry_delay': 0,
        }
        self.client = BinanceClient(config, self.test_logger)

    def _mock_get(self, response=None):
        response = response if response is not None else self.TICKER_24HR_RESPONSE

        def fake_get(url, params=None, timeout=None):
            self.assertTrue(url.endswith('/api/v3/ticker/24hr'))
            return MockResponse(response)

        self.client._session.get = MagicMock(side_effect=fake_get)

    def test_ticker_24hr_path_derivation(self):
        """Ticker path is derived from klines_path's prefix for each market type"""
        cases = [
            ('/api/v3/klines', '/api/v3/ticker/24hr'),
            ('/fapi/v1/klines', '/fapi/v1/ticker/24hr'),
            ('/dapi/v1/klines', '/dapi/v1/ticker/24hr'),
        ]
        for klines_path, expected in cases:
            config = {
                '_api_url': 'https://example.com',
                'klines_path': klines_path,
                'timeout_sec': 10.0,
            }
            client = BinanceClient(config, self.test_logger)
            self.assertEqual(client._ticker_24hr_path(), expected)

    def test_list_markets_sorted_by_volume_desc(self):
        """Markets are returned sorted descending by quote_volume_24h"""
        self._mock_get()

        markets = self.client.list_markets()

        self.assertEqual(len(markets), 3)
        symbols = [m['symbol'] for m in markets]
        self.assertEqual(symbols, ['BTCUSDT', 'ETHUSDT', 'BTCEUR'])
        self.assertEqual(markets[0]['quote_volume_24h'], 10200000.0)

    def test_list_markets_quote_filter(self):
        """The quote filter narrows results via a best-effort suffix match"""
        self._mock_get()

        markets = self.client.list_markets(quote='USDT')

        self.assertEqual(len(markets), 2)
        symbols = {m['symbol'] for m in markets}
        self.assertEqual(symbols, {'BTCUSDT', 'ETHUSDT'})
        self.assertTrue(all(m['quote'] == 'USDT' for m in markets))

    def test_list_markets_symbol_round_trips_to_normalize_symbol(self):
        """Every returned symbol must be accepted by this instance's _normalize_symbol"""
        self._mock_get()

        markets = self.client.list_markets()

        self.assertGreater(len(markets), 0)
        for market in markets:
            normalized = self.client._normalize_symbol(market['symbol'])
            self.assertIsInstance(normalized, str)
            self.assertTrue(normalized)


if __name__ == '__main__':
    unittest.main()
