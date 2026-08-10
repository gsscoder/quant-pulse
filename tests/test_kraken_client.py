"""
Integration test for KrakenClient.
Tests actual API calls to Kraken's public REST endpoint.
"""

import unittest
import logging
import pytest

from quant_pulse.services.exchange.kraken_client import KrakenClient
from quant_pulse.services.exchange.abstractions import OHLCV, ExchangeError


class TestKrakenClient(unittest.TestCase):
    """Integration tests for KrakenClient"""

    def setUp(self):
        """Set up test fixtures"""
        # Suppress debug logs
        logging.getLogger('exchange.krakenclient').setLevel(logging.WARNING)
        logging.getLogger('context.service').setLevel(logging.CRITICAL)

        # Create test logger
        self.test_logger = logging.getLogger('test')
        self.test_logger.setLevel(logging.CRITICAL)

    @pytest.mark.kraken_spot
    def test_retrieve_xbt_usd_candles(self):
        """Test retrieving real XBTUSD candles from Kraken's production public API

        Note: Kraken has no testnet, so this hits https://api.kraken.com directly.
        This is safe: it is an unauthenticated, read-only public market-data endpoint.
        """
        config = {
            '_api_url': 'https://api.kraken.com',
            'timeout_sec': 10.0,
            'max_retries': 2,
            'retry_delay': 1.0
        }

        with KrakenClient(config, self.test_logger) as client:
            # Kraken's OHLC endpoint has no limit/count parameter - only -1
            # ("no constraint") or 500 are accepted by _validate_limit.
            candles = client.retrieve_ohlcv(
                symbol="XBTUSD",
                timeframe="1h",
                limit=-1
            )

            # Verify response
            self.assertIsInstance(candles, list)
            self.assertGreater(len(candles), 0)

            # Verify first candle structure
            first_candle = candles[0]
            self.assertIsInstance(first_candle, OHLCV)
            self.assertEqual(first_candle.symbol, "XBTUSD")

            # Kraken's native timestamps are seconds; the client must convert
            # to milliseconds. A value this large only holds if that
            # conversion happened (catches a seconds-vs-milliseconds bug).
            self.assertGreater(first_candle.timestamp, 1_000_000_000_000)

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

            print(f"\nSuccessfully retrieved {len(candles)} XBTUSD 1h candles from Kraken")
            print(f"Latest candle: Open={first_candle.open}, High={first_candle.high}, "
                  f"Low={first_candle.low}, Close={first_candle.close}")

    def test_invalid_limit_raises(self):
        """Test that an explicit, arbitrary limit is rejected before any network call

        Kraken's OHLC endpoint has no limit/count parameter, so
        `_validate_limit` rejects any explicit value other than -1 or 500.
        This must fail fast, without reaching `_retrieve_ohlcv_impl`.
        """
        config = {
            '_api_url': 'https://api.kraken.com',
            'timeout_sec': 10.0,
            'max_retries': 2,
            'retry_delay': 1.0
        }

        client = KrakenClient(config, self.test_logger)

        with self.assertRaises(ExchangeError):
            client.retrieve_ohlcv(
                symbol="XBTUSD",
                timeframe="1h",
                limit=5,
                disable_retries=True
            )


if __name__ == '__main__':
    unittest.main()
