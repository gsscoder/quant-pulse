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


REST_MARKERS = {
    'binance_spot': '--binance-spot',
    'binance_mf': '--binance-mf',
    'hyperliquid': '--hyperliquid',
    'kraken_spot': '--kraken-spot',
}


def pytest_addoption(parser):
    parser.addoption('--binance-spot', action='store_true', default=False,
                      help='Run Binance spot REST integration tests')
    parser.addoption('--binance-mf', action='store_true', default=False,
                      help='Run Binance USDT-M futures REST integration tests')
    parser.addoption('--hyperliquid', action='store_true', default=False,
                      help='Run Hyperliquid REST integration tests')
    parser.addoption('--kraken-spot', action='store_true', default=False,
                      help='Run Kraken spot REST integration tests')


def pytest_configure(config):
    for marker in REST_MARKERS:
        config.addinivalue_line('markers', f'{marker}: REST integration test, opt-in only (see conftest.py REST_MARKERS)')


def pytest_collection_modifyitems(config, items):
    """
    Default run: every REST-marked test is skipped, everything else runs as normal.

    When one or more REST flags are passed (e.g. --binance-mf), switch to
    exclusive mode: run ONLY the test(s) carrying a requested marker, deselect
    everything else (both unrelated unit tests and other REST groups).
    """
    active_markers = {marker for marker, flag in REST_MARKERS.items() if config.getoption(flag)}

    if active_markers:
        selected, deselected = [], []
        for item in items:
            item_rest_markers = set(item.keywords) & set(REST_MARKERS.keys())
            (selected if item_rest_markers & active_markers else deselected).append(item)
        config.hook.pytest_deselected(items=deselected)
        items[:] = selected
    else:
        for item in items:
            for marker, flag in REST_MARKERS.items():
                if marker in item.keywords:
                    item.add_marker(pytest.mark.skip(reason=f'requires {flag} flag to run REST calls'))
