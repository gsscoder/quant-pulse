"""
Utility functions for signal handlers.
"""

from typing import Tuple, Union


def get_target_for_ohlcv_service(ohlcv_service_name: str) -> str:
    """
    Map OHLCVFetcher service names to valid targets for testing.

    OHLCV services are now pre-configured with their market type,
    so targets only need to specify the trading pair symbol.

    Args:
        ohlcv_service_name: Name of the OHLCV service from config (e.g., 'binance_ohlcv', 'hyperliquid_ohlcv')

    Returns:
        Valid target string (just the symbol, e.g., 'BTC/USDT')
    """
    # All services work with BTC/USDT as a universal test symbol
    return 'BTC/USDT'
