"""
Integration test for BinanceClient.
Tests actual API calls to Binance public endpoint.
"""

import unittest
import logging
import pytest

from quant_pulse.services.exchange.binance_client import BinanceClient
from quant_pulse.services.exchange.abstractions import OHLCV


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


if __name__ == '__main__':
    unittest.main()
