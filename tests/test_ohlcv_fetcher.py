"""
Integration test for OHLCVFetcher service.
Tests caching functionality with real BinanceClient.
"""

import unittest
import logging
import pytest
import os

from quant_pulse._core.service_registry import ServiceRegistry
from quant_pulse.services.cache import CacheManager
from quant_pulse.services.exchange.binance_client import BinanceClient
from quant_pulse.services.exchange.data_providers import OHLCVFetcher
from quant_pulse.services.exchange.abstractions import OHLCV, ExchangeClient


class TestOHLCVFetcher(unittest.TestCase):
    """Integration tests for OHLCVFetcher with BinanceClient and caching"""

    def setUp(self):
        """Set up test fixtures"""
        # Suppress debug logs
        logging.getLogger('service.cache_manager').setLevel(logging.WARNING)
        logging.getLogger('cache.ohlcv_fetcher').setLevel(logging.WARNING)
        logging.getLogger('service.ohlcv_fetcher').setLevel(logging.WARNING)
        logging.getLogger('exchange.binanceclient').setLevel(logging.WARNING)
        logging.getLogger('service.registry').setLevel(logging.CRITICAL)
        logging.getLogger('context.service').setLevel(logging.CRITICAL)

        # Create test logger
        self.test_logger = logging.getLogger('test')
        self.test_logger.setLevel(logging.CRITICAL)

        # Fresh (non-singleton) ServiceRegistry instance for this test
        self.registry = ServiceRegistry()

        # Create and register CacheManager
        cache_config = {
            'max_items': 100,
            'max_bytes': 10 * 1024 * 1024,  # 10MB
        }
        self.cache_manager = CacheManager(cache_config, self.test_logger)
        self.cache_manager.initialize()
        self.registry.register('cache_manager', self.cache_manager)

        # Create and register BinanceClient
        binance_config = {
            '_api_url': 'https://testnet.binance.vision',
            'klines_path': '/api/v3/klines',
            'timeout_sec': 10.0,
            'max_retries': 2,
            'retry_delay': 1.0
        }
        self.binance_client = BinanceClient(binance_config, self.test_logger)
        self.binance_client.initialize()
        self.registry.register('binance_client', self.binance_client)

        # Create OHLCVFetcher with dependencies and TTL config
        fetcher_config = {
            'ttl_1h': 3600,   # 1 hour TTL for 1h candles
            'ttl_1d': 86400,  # 1 day TTL for 1d candles
            'ttl_default': 300  # 5 minutes default for other timeframes
        }

        # Prepare injected dependencies (simulating what ServiceLoader does)
        # Use abstract types as keys, not concrete types
        injected_deps = {
            ExchangeClient: self.binance_client,
            CacheManager: self.cache_manager
        }

        # Create OHLCVFetcher with injected dependencies
        self.fetcher = OHLCVFetcher(fetcher_config, self.test_logger, injected_deps=injected_deps)
        self.fetcher.initialize()

    def tearDown(self):
        """Clean up after tests"""
        if hasattr(self, 'fetcher'):
            self.fetcher.shutdown()
        if hasattr(self, 'binance_client'):
            self.binance_client.shutdown()
        if hasattr(self, 'cache_manager'):
            self.cache_manager.shutdown()

    @pytest.mark.skipif(
        os.getenv('SKIP_REST', '').lower() == "true",
        reason='Skipping because SKIP_TEST is set to true'
    )
    def test_fetch_and_cache_btc_candles(self):
        """Test fetching BTCUSDT candles and verify caching works"""
        # First call - should fetch from exchange and cache
        candles_first = self.fetcher.retrieve_ohlcv(
            symbol="BTCUSDT",
            timeframe="1h",
            limit=5
        )

        # Verify response
        self.assertIsInstance(candles_first, list)
        self.assertGreater(len(candles_first), 0)
        self.assertLessEqual(len(candles_first), 5)

        # Verify first candle structure
        first_candle = candles_first[0]
        self.assertIsInstance(first_candle, OHLCV)
        self.assertEqual(first_candle.symbol, "BTCUSDT")
        self.assertGreater(first_candle.timestamp, 0)
        self.assertGreater(first_candle.close, 0)

        print(f"\nFirst fetch: Retrieved {len(candles_first)} BTCUSDT candles from Binance")
        print(f"Latest candle close: {first_candle.close}")

        # Second call with same parameters - should hit cache
        candles_second = self.fetcher.retrieve_ohlcv(
            symbol="BTCUSDT",
            timeframe="1h",
            limit=5
        )

        # Verify cached response matches
        self.assertEqual(len(candles_first), len(candles_second))
        self.assertEqual(candles_first[0].timestamp, candles_second[0].timestamp)
        self.assertEqual(candles_first[0].close, candles_second[0].close)

        # Verify last candle also matches
        self.assertEqual(candles_first[-1].timestamp, candles_second[-1].timestamp)
        self.assertEqual(candles_first[-1].close, candles_second[-1].close)

        print("Second fetch: Cache hit - returned same data")

    @pytest.mark.skipif(
        os.getenv('SKIP_REST', '').lower() == "true",
        reason='Skipping because SKIP_TEST is set to true'
    )
    def test_cache_miss_with_different_parameters(self):
        """Test that different parameters result in cache miss"""
        # First call
        candles_5 = self.fetcher.retrieve_ohlcv(
            symbol="BTCUSDT",
            timeframe="1h",
            limit=5
        )

        # Different limit - should miss cache
        candles_10 = self.fetcher.retrieve_ohlcv(
            symbol="BTCUSDT",
            timeframe="1h",
            limit=10
        )

        # Should be different data
        self.assertIsNot(candles_5, candles_10)
        self.assertNotEqual(len(candles_5), len(candles_10))

        print(f"\nDifferent params: limit=5 got {len(candles_5)} candles, "
              f"limit=10 got {len(candles_10)} candles")

    @pytest.mark.skipif(
        os.getenv('SKIP_REST', '').lower() == "true",
        reason='Skipping because SKIP_TEST is set to true'
    )
    def test_cache_different_symbols(self):
        """Test that different symbols are cached separately"""
        # Fetch BTCUSDT
        btc_candles = self.fetcher.retrieve_ohlcv(
            symbol="BTCUSDT",
            timeframe="1h",
            limit=3
        )

        # Fetch ETHUSDT
        eth_candles = self.fetcher.retrieve_ohlcv(
            symbol="ETHUSDT",
            timeframe="1h",
            limit=3
        )

        # Should be different
        self.assertIsNot(btc_candles, eth_candles)
        self.assertNotEqual(btc_candles[0].symbol, eth_candles[0].symbol)
        self.assertEqual(btc_candles[0].symbol, "BTCUSDT")
        self.assertEqual(eth_candles[0].symbol, "ETHUSDT")

        print(f"\nBTC close: {btc_candles[0].close}, ETH close: {eth_candles[0].close}")

    @pytest.mark.skipif(
        os.getenv('SKIP_REST', '').lower() == "true",
        reason='Skipping because SKIP_TEST is set to true'
    )
    def test_cache_stats(self):
        """Test that cache statistics are updated correctly"""
        # Get initial stats
        cache = self.cache_manager.get_cache('ohlcv_fetcher')
        self.assertIsNotNone(cache)

        initial_stats = cache.get_stats()
        initial_hits = initial_stats['hits']
        initial_misses = initial_stats['misses']

        # First call - should be cache miss
        self.fetcher.retrieve_ohlcv(
            symbol="BTCUSDT",
            timeframe="1h",
            limit=5
        )

        stats_after_first = cache.get_stats()
        self.assertEqual(stats_after_first['misses'], initial_misses + 1)

        # Second call - should be cache hit
        self.fetcher.retrieve_ohlcv(
            symbol="BTCUSDT",
            timeframe="1h",
            limit=5
        )

        stats_after_second = cache.get_stats()
        self.assertEqual(stats_after_second['hits'], initial_hits + 1)

        print(f"\nCache stats - Hits: {stats_after_second['hits']}, "
              f"Misses: {stats_after_second['misses']}, "
              f"Hit ratio: {stats_after_second['hit_ratio']}")

    @pytest.mark.skipif(
        os.getenv('SKIP_REST', '').lower() == "true",
        reason='Skipping because SKIP_TEST is set to true'
    )
    def test_retrieve_with_since_parameter(self):
        """Test fetching candles with since parameter"""
        # Use a specific timestamp (e.g., Jan 1, 2024)
        since_timestamp = 1704067200000  # Jan 1, 2024 00:00:00 UTC in milliseconds

        candles = self.fetcher.retrieve_ohlcv(
            symbol="BTCUSDT",
            timeframe="1d",
            limit=5,
            since=since_timestamp
        )

        # Verify candles
        self.assertIsInstance(candles, list)
        self.assertGreater(len(candles), 0)

        # First candle should be at or after the since timestamp
        self.assertGreaterEqual(candles[0].timestamp, since_timestamp)

        print(f"\nFetched {len(candles)} candles since timestamp {since_timestamp}")


    @pytest.mark.skipif(
        os.getenv('SKIP_REST', '').lower() == "true",
        reason='Skipping because SKIP_REST is set to true'
    )
    def test_canonical_cache_key_ignores_limit(self):
        """Test that different limits reuse cached data (canonical cache key)"""
        # First call with limit=10 - cache miss, fetches from exchange
        candles_10 = self.fetcher.retrieve_ohlcv(
            symbol="ETHUSDT",
            timeframe="1h",
            limit=10
        )

        self.assertEqual(len(candles_10), 10)
        print(f"\nFirst fetch: Retrieved {len(candles_10)} ETHUSDT candles")

        # Second call with limit=5 - should slice from cached 10 candles
        candles_5 = self.fetcher.retrieve_ohlcv(
            symbol="ETHUSDT",
            timeframe="1h",
            limit=5
        )

        self.assertEqual(len(candles_5), 5)

        # The 5 candles should be the last 5 from the 10 cached candles
        self.assertEqual(candles_5[0].timestamp, candles_10[-5].timestamp)
        self.assertEqual(candles_5[-1].timestamp, candles_10[-1].timestamp)

        print(f"Second fetch: Sliced {len(candles_5)} candles from cached data")
        print(f"Canonical caching working - reused data despite different limit")

    @pytest.mark.skipif(
        os.getenv('SKIP_REST', '').lower() == "true",
        reason='Skipping because SKIP_REST is set to true'
    )
    def test_backward_extension(self):
        """Test that requesting more candles triggers backward extension"""
        # First call with limit=5 - populates cache
        candles_5 = self.fetcher.retrieve_ohlcv(
            symbol="BNBUSDT",
            timeframe="1h",
            limit=5
        )

        self.assertEqual(len(candles_5), 5)
        oldest_timestamp_5 = candles_5[0].timestamp
        print(f"\nFirst fetch: Retrieved {len(candles_5)} BNBUSDT candles")
        print(f"Oldest timestamp: {oldest_timestamp_5}")

        # Second call with limit=15 - should extend backward
        candles_15 = self.fetcher.retrieve_ohlcv(
            symbol="BNBUSDT",
            timeframe="1h",
            limit=15
        )

        self.assertEqual(len(candles_15), 15)
        oldest_timestamp_15 = candles_15[0].timestamp

        # The extended data should have older candles
        self.assertLess(oldest_timestamp_15, oldest_timestamp_5)

        # The last 5 candles should match the original 5 (same recent data)
        self.assertEqual(candles_15[-5].timestamp, candles_5[0].timestamp)
        self.assertEqual(candles_15[-1].timestamp, candles_5[-1].timestamp)

        print(f"Second fetch: Extended to {len(candles_15)} candles via backward extension")
        print(f"New oldest timestamp: {oldest_timestamp_15}")
        print(f"Backward extension working - fetched older data incrementally")

    def test_deduplication_during_merge(self):
        """Test that duplicate candles are removed during merge operations"""
        from unittest.mock import MagicMock
        from quant_pulse.services.exchange.data_providers import CachedOHLCVData

        # Create mock candles with some duplicates
        mock_candles = [
            OHLCV(timestamp=1000000, open=100, high=110, low=90, close=105, volume=1000, symbol="TEST/USDT"),
            OHLCV(timestamp=2000000, open=105, high=115, low=95, close=110, volume=1100, symbol="TEST/USDT"),
            OHLCV(timestamp=3000000, open=110, high=120, low=100, close=115, volume=1200, symbol="TEST/USDT"),
            OHLCV(timestamp=2000000, open=105, high=115, low=95, close=110, volume=1100, symbol="TEST/USDT"),  # Duplicate
            OHLCV(timestamp=4000000, open=115, high=125, low=105, close=120, volume=1300, symbol="TEST/USDT"),
        ]

        # Call deduplication method
        deduplicated = self.fetcher._deduplicate_and_sort_candles(mock_candles)

        # Should have 4 unique candles (removed 1 duplicate)
        self.assertEqual(len(deduplicated), 4)

        # Verify chronological order
        timestamps = [c.timestamp for c in deduplicated]
        self.assertEqual(timestamps, sorted(timestamps))

        # Verify no duplicates
        unique_timestamps = set(timestamps)
        self.assertEqual(len(unique_timestamps), len(deduplicated))

        print(f"\nDeduplication test: {len(mock_candles)} candles -> {len(deduplicated)} unique candles")
        print(f"Removed {len(mock_candles) - len(deduplicated)} duplicate(s)")
        print(f"Timestamps: {timestamps}")


if __name__ == '__main__':
    unittest.main()
