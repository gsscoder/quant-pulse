"""
Shared pytest configuration and fixtures for all tests
Sets up common test dependencies and configurations

quant_pulse is installed editable (`pip install -e .[dev]`), so plain
`import quant_pulse` works from anywhere - no sys.path hacks needed.
"""

from pathlib import Path

import pytest
import logging


@pytest.fixture
def test_logger():
    """Provides a test logger with minimal output"""
    logger = logging.getLogger('test')
    logger.setLevel(logging.CRITICAL)  # Suppress log output during tests
    return logger


@pytest.fixture
def minimal_services():
    """
    Minimal services configuration to satisfy handler dependencies.

    Shape matches what Context(signals, services) / _core.config.normalize()
    expects: a flat mapping of service_name -> config dict, each with
    '_service'/'_binding' (and optionally '_using').
    """
    return {
        'cache_manager': {
            '_service': 'cache',
            '_binding': 'CacheManager',
            'max_items': 10000,
            'max_bytes': 104857600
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


@pytest.fixture
def test_config_path():
    """Path to test configuration file"""
    return Path(__file__).parent / 'test-conf.yaml'
