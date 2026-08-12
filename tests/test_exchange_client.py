"""
Unit tests for ExchangeClient abstract base class
Tests retry logic, rate limiting, and OHLCV validation
"""

import unittest
import logging
import time
from typing import List, Optional

from quant_pulse.services.exchange.abstractions import ExchangeClient, OHLCV, ExchangeError


class MockExchangeClient(ExchangeClient):
    """Mock implementation for testing"""

    def __init__(self, config: dict, parent_logger):
        super().__init__(config, parent_logger)
        self.call_count = 0
        self.should_fail_times = 0
        self.list_markets_call_count = 0
        self.list_markets_should_fail_times = 0

    def get_metadata(self):
        return {
            'unique_id': '565b986e-7522-401f-8a95-f133d839ff24',
            'name': 'mock_exchange',
            'version': '0.1.0',
            'author': 'koder0x'
        }

    def get_exchange_name(self) -> str:
        return "MockExchange"

    def _retrieve_ohlcv_impl(
        self,
        symbol: str,
        timeframe: str,
        limit: int,
        since: Optional[int]
    ) -> List[OHLCV]:
        """Mock implementation that can simulate failures and returns OHLCV objects"""
        self.call_count += 1

        # Simulate failures for testing retry logic
        if self.call_count <= self.should_fail_times:
            raise Exception(f"Mock failure {self.call_count}")

        # Generate and return OHLCV objects
        base_ts = since or int(time.time() * 1000)
        return [
            OHLCV(
                timestamp=base_ts + i * 60000,  # 1 minute intervals
                open=50000.0 + i,
                high=50100.0 + i,
                low=49900.0 + i,
                close=50050.0 + i,
                volume=100.0 + i,
                symbol=symbol
            )
            for i in range(min(limit, 10))
        ]

    def _list_markets_impl(self, quote: Optional[str]) -> List[dict]:
        """Mock implementation that can simulate failures and returns market dicts"""
        self.list_markets_call_count += 1

        # Simulate failures for testing retry logic
        if self.list_markets_call_count <= self.list_markets_should_fail_times:
            raise Exception(f"Mock failure {self.list_markets_call_count}")

        markets = [
            {'symbol': 'BTC/USDT', 'quote_volume_24h': 100.0, 'quote': 'USDT'},
            {'symbol': 'ETH/USDT', 'quote_volume_24h': 50.0, 'quote': 'USDT'},
        ]
        if quote is not None:
            markets = [m for m in markets if m['quote'] == quote]
        return markets


class TestExchangeClient(unittest.TestCase):
    """Test cases for ExchangeClient base class"""

    def setUp(self):
        """Set up test fixtures"""
        logging.getLogger('exchange.mockexchangeclient').setLevel(logging.CRITICAL)
        logging.getLogger('context.service').setLevel(logging.CRITICAL)

        # Create test logger
        self.test_logger = logging.getLogger('test')
        self.test_logger.setLevel(logging.CRITICAL)

    def test_retrieve_ohlcv_success(self):
        """Test successful OHLCV retrieval"""
        config = {
            '_api_url': 'https://testnet.mock.exchange.com',
        }
        client = MockExchangeClient(config, self.test_logger)

        candles = client.retrieve_ohlcv("BTC/USDT", "1m", limit=5)

        self.assertEqual(len(candles), 5)
        self.assertEqual(client.call_count, 1)
        self.assertIsInstance(candles[0], OHLCV)
        self.assertEqual(candles[0].symbol, "BTC/USDT")

    def test_retrieve_ohlcv_with_retry_success(self):
        """Test retry logic succeeds after failures"""
        config = {
            '_api_url': 'https://testnet.mock.exchange.com',
            'max_retries': 3,
            'retry_delay': 0.1
        }
        client = MockExchangeClient(config, self.test_logger)
        client.should_fail_times = 2  # Fail first 2 attempts

        candles = client.retrieve_ohlcv("BTC/USDT", "1m", limit=5)

        self.assertEqual(len(candles), 5)
        self.assertEqual(client.call_count, 3)  # Failed twice, succeeded on 3rd

    def test_retrieve_ohlcv_retry_exhausted(self):
        """Test all retry attempts exhausted"""
        config = {
            '_api_url': 'https://testnet.mock.exchange.com',
            'max_retries': 3,
            'retry_delay': 0.1
        }
        client = MockExchangeClient(config, self.test_logger)
        client.should_fail_times = 10  # Fail all attempts

        with self.assertRaises(ExchangeError) as context:
            client.retrieve_ohlcv("BTC/USDT", "1m")

        self.assertIn("after 3 attempts", str(context.exception))
        self.assertEqual(client.call_count, 3)

    def test_retrieve_ohlcv_disable_retries(self):
        """Test disabling retries"""
        config = {
            '_api_url': 'https://testnet.mock.exchange.com',
            'max_retries': 5
        }
        client = MockExchangeClient(config, self.test_logger)
        client.should_fail_times = 1

        with self.assertRaises(ExchangeError) as context:
            client.retrieve_ohlcv("BTC/USDT", "1m", disable_retries=True)

        self.assertEqual(client.call_count, 1)  # Only tried once
        self.assertIn("after 1 attempts", str(context.exception))

    def test_retrieve_ohlcv_validation(self):
        """Test parameter validation"""
        config = {
            '_api_url': 'https://testnet.mock.exchange.com',
        }
        client = MockExchangeClient(config, self.test_logger)

        # Empty symbol
        with self.assertRaises(ValueError):
            client.retrieve_ohlcv("", "1m")

        # Empty timeframe
        with self.assertRaises(ValueError):
            client.retrieve_ohlcv("BTC/USDT", "")

        # Invalid limit
        with self.assertRaises(ValueError):
            client.retrieve_ohlcv("BTC/USDT", "1m", limit=0)

        with self.assertRaises(ValueError):
            client.retrieve_ohlcv("BTC/USDT", "1m", limit=-1)

        # Invalid since
        with self.assertRaises(ValueError):
            client.retrieve_ohlcv("BTC/USDT", "1m", since=-100)

    def test_rate_limiting(self):
        """Test rate limiting enforcement"""
        config = {
            '_api_url': 'https://testnet.mock.exchange.com',
            'rate_limit_per_second': 10.0  # 10 requests per second
        }
        client = MockExchangeClient(config, self.test_logger)

        # Make 3 requests
        start_time = time.time()
        for _ in range(3):
            client.retrieve_ohlcv("BTC/USDT", "1m", limit=1)
        elapsed = time.time() - start_time

        # Should take at least 0.2 seconds (3 requests - 1, each 0.1s apart)
        self.assertGreaterEqual(elapsed, 0.15)

    def test_rate_limiting_disabled(self):
        """Test no rate limiting when not configured"""
        config = {
            '_api_url': 'https://testnet.mock.exchange.com',
            'rate_limit_per_second': None
        }
        client = MockExchangeClient(config, self.test_logger)

        # Make 3 requests
        start_time = time.time()
        for _ in range(3):
            client.retrieve_ohlcv("BTC/USDT", "1m", limit=1)
        elapsed = time.time() - start_time

        # Should be fast (no rate limiting)
        self.assertLess(elapsed, 0.1)

    def test_list_markets_success(self):
        """Test successful market listing"""
        config = {
            '_api_url': 'https://testnet.mock.exchange.com',
        }
        client = MockExchangeClient(config, self.test_logger)

        markets = client.list_markets()

        self.assertEqual(len(markets), 2)
        self.assertEqual(client.list_markets_call_count, 1)

    def test_list_markets_with_retry_success(self):
        """Test retry logic succeeds after failures"""
        config = {
            '_api_url': 'https://testnet.mock.exchange.com',
            'max_retries': 3,
            'retry_delay': 0.1
        }
        client = MockExchangeClient(config, self.test_logger)
        client.list_markets_should_fail_times = 2  # Fail first 2 attempts

        markets = client.list_markets()

        self.assertEqual(len(markets), 2)
        self.assertEqual(client.list_markets_call_count, 3)  # Failed twice, succeeded on 3rd

    def test_list_markets_retry_exhausted(self):
        """Test all retry attempts exhausted"""
        config = {
            '_api_url': 'https://testnet.mock.exchange.com',
            'max_retries': 3,
            'retry_delay': 0.1
        }
        client = MockExchangeClient(config, self.test_logger)
        client.list_markets_should_fail_times = 10  # Fail all attempts

        with self.assertRaises(ExchangeError) as context:
            client.list_markets()

        self.assertIn("after 3 attempts", str(context.exception))
        self.assertEqual(client.list_markets_call_count, 3)

    def test_list_markets_quote_filter(self):
        """Test that the quote filter is passed through to the implementation"""
        config = {
            '_api_url': 'https://testnet.mock.exchange.com',
        }
        client = MockExchangeClient(config, self.test_logger)

        markets = client.list_markets(quote='USDT')

        self.assertEqual(len(markets), 2)
        self.assertTrue(all(m['quote'] == 'USDT' for m in markets))

        markets = client.list_markets(quote='ZUSD')
        self.assertEqual(markets, [])

    def test_ohlcv_validation(self):
        """Test OHLCV data model validation"""
        # Valid OHLCV
        candle = OHLCV(
            timestamp=1609459200000,
            open=29000.0,
            high=29500.0,
            low=28500.0,
            close=29200.0,
            volume=1500.5,
            symbol="BTC/USDT"
        )
        self.assertEqual(candle.open, 29000.0)

        # Invalid: negative timestamp
        with self.assertRaises(ValueError):
            OHLCV(timestamp=-1, open=100, high=110, low=90, close=105, volume=50, symbol="BTC/USDT")

        # Invalid: high < low
        with self.assertRaises(ValueError):
            OHLCV(timestamp=1000, open=100, high=90, low=110, close=105, volume=50, symbol="BTC/USDT")

        # Invalid: high/low range violation
        with self.assertRaises(ValueError):
            OHLCV(timestamp=1000, open=100, high=95, low=90, close=105, volume=50, symbol="BTC/USDT")


if __name__ == '__main__':
    unittest.main()
