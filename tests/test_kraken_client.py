"""
Integration test for KrakenClient.
Tests actual API calls to Kraken's public REST endpoint.
"""

import unittest
import logging
from unittest.mock import MagicMock
import pytest

from quant_pulse.services.exchange.kraken_client import KrakenClient
from quant_pulse.services.exchange.abstractions import OHLCV, ExchangeError
from mock_types import MockResponse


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
        """Test that a zero/negative limit is rejected before any network call

        Kraken's OHLC endpoint has no limit/count parameter, so explicit
        candle counts are honored client-side by slicing after the fact
        (see `_validate_limit`). Only 0 and negative values (other than the
        -1 "no constraint" sentinel) are invalid.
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
                limit=0,
                disable_retries=True
            )


class TestKrakenClientListMarkets(unittest.TestCase):
    """Unit tests for KrakenClient.list_markets() using a mocked session"""

    ASSET_PAIRS_RESPONSE = {
        'error': [],
        'result': {
            'XXBTZUSD': {'altname': 'XBTUSD', 'wsname': 'XBT/USD', 'quote': 'ZUSD', 'status': 'online'},
            'XETHZUSD': {'altname': 'ETHUSD', 'wsname': 'ETH/USD', 'quote': 'ZUSD', 'status': 'online'},
            'XXBTZEUR': {'altname': 'XBTEUR', 'wsname': 'XBT/EUR', 'quote': 'ZEUR', 'status': 'online'},
        }
    }

    # Regression fixture for the Kraken post_only bug (e.g. CGNEUR/CGNUSD):
    # AssetPairs can list pairs with a non-'online' status that Kraken's
    # Ticker endpoint rejects, breaking the whole batch if included.
    ASSET_PAIRS_RESPONSE_WITH_NON_ONLINE = {
        'error': [],
        'result': {
            'XXBTZUSD': {'altname': 'XBTUSD', 'wsname': 'XBT/USD', 'quote': 'ZUSD', 'status': 'online'},
            'XETHZUSD': {'altname': 'ETHUSD', 'wsname': 'ETH/USD', 'quote': 'ZUSD', 'status': 'online'},
            'XXBTZEUR': {'altname': 'XBTEUR', 'wsname': 'XBT/EUR', 'quote': 'ZEUR', 'status': 'online'},
            'CGNEUR': {'altname': 'CGNEUR', 'wsname': 'CGN/EUR', 'quote': 'ZEUR', 'status': 'post_only'},
        }
    }

    TICKER_RESPONSE = {
        'error': [],
        'result': {
            # v: [today_vol, 24h_vol] (base asset), p: [today_vwap, 24h_vwap]
            'XXBTZUSD': {'v': ['100', '200'], 'p': ['50000', '51000']},  # 200*51000 = 10,200,000
            'XETHZUSD': {'v': ['1000', '2000'], 'p': ['3000', '3100']},  # 2000*3100 = 6,200,000
            'XXBTZEUR': {'v': ['50', '60'], 'p': ['45000', '46000']},    # 60*46000 = 2,760,000
        }
    }

    def setUp(self):
        """Set up test fixtures"""
        logging.getLogger('exchange.krakenclient').setLevel(logging.CRITICAL)
        logging.getLogger('context.service').setLevel(logging.CRITICAL)

        self.test_logger = logging.getLogger('test')
        self.test_logger.setLevel(logging.CRITICAL)

        config = {
            '_api_url': 'https://api.kraken.com',
            'timeout_sec': 10.0,
            'max_retries': 1,
            'retry_delay': 0,
        }
        self.client = KrakenClient(config, self.test_logger)

    def _mock_get(self, ticker_response=None, asset_pairs_response=None):
        """Route mocked GETs to AssetPairs/Ticker fixture responses by path"""
        ticker_response = ticker_response or self.TICKER_RESPONSE
        asset_pairs_response = asset_pairs_response or self.ASSET_PAIRS_RESPONSE

        def fake_get(url, params=None, timeout=None):
            if url.endswith(KrakenClient.ASSET_PAIRS_PATH):
                return MockResponse(asset_pairs_response)
            if url.endswith(KrakenClient.TICKER_PATH):
                pair_param = (params or {}).get('pair', '')
                requested_pairs = pair_param.split(',') if pair_param else []
                # Simulate Kraken's real behavior: a batch containing any
                # pair key the Ticker fixture doesn't recognize is rejected
                # wholesale with a global error, not a per-pair one.
                unknown = [p for p in requested_pairs if p not in ticker_response['result']]
                if unknown:
                    return MockResponse({'error': ['EQuery:Unknown asset pair'], 'result': {}})
                return MockResponse(ticker_response)
            raise AssertionError(f"Unexpected URL: {url}")

        self.client._session.get = MagicMock(side_effect=fake_get)

    def test_list_markets_sorted_by_volume_desc(self):
        """Markets are returned sorted descending by quote_volume_24h"""
        self._mock_get()

        markets = self.client.list_markets()

        self.assertEqual(len(markets), 3)
        symbols = [m['symbol'] for m in markets]
        self.assertEqual(symbols, ['XBT/USD', 'ETH/USD', 'XBT/EUR'])
        self.assertEqual(markets[0]['quote_volume_24h'], 200 * 51000)
        self.assertEqual(markets[0]['quote'], 'ZUSD')

    def test_list_markets_quote_filter(self):
        """The quote filter narrows results to matching native quote codes"""
        self._mock_get()

        markets = self.client.list_markets(quote='ZUSD')

        self.assertEqual(len(markets), 2)
        self.assertTrue(all(m['quote'] == 'ZUSD' for m in markets))
        symbols = {m['symbol'] for m in markets}
        self.assertEqual(symbols, {'XBT/USD', 'ETH/USD'})

    def test_list_markets_excludes_non_online_pairs(self):
        """
        Regression test for the Kraken post_only bug: pairs with a
        non-'online' status (e.g. CGNEUR/CGNUSD with 'post_only') must be
        excluded from the AssetPairs universe entirely, both from the final
        result and from the pair keys sent to Ticker. If such a pair leaked
        through, the mocked Ticker call would reject the whole batch (as
        Kraken's real API does), and this test would fail with an
        ExchangeError instead of returning markets.
        """
        self._mock_get(asset_pairs_response=self.ASSET_PAIRS_RESPONSE_WITH_NON_ONLINE)

        markets = self.client.list_markets()

        self.assertEqual(len(markets), 3)
        symbols = {m['symbol'] for m in markets}
        self.assertEqual(symbols, {'XBT/USD', 'ETH/USD', 'XBT/EUR'})
        self.assertNotIn('CGN/EUR', symbols)

    def test_list_markets_symbol_round_trips_to_normalize_symbol(self):
        """Every returned symbol must be accepted by this instance's _normalize_symbol"""
        self._mock_get()

        markets = self.client.list_markets()

        self.assertGreater(len(markets), 0)
        for market in markets:
            # Must not raise
            normalized = self.client._normalize_symbol(market['symbol'])
            self.assertIsInstance(normalized, str)
            self.assertTrue(normalized)


if __name__ == '__main__':
    unittest.main()
