"""
Binance exchange client implementation.
Provides OHLCV data retrieval from Binance public API.
Supports Spot, USDT-margined Futures, and Coin-margined Futures markets.
"""

import requests
from typing import List, Optional, Type, Dict

from .abstractions import ExchangeClient, OHLCV, ExchangeError


class BinanceClient(ExchangeClient):
    """
    Binance exchange client for retrieving OHLCV candlestick data.

    Each instance is configured for ONE specific market via config:
    - Spot: _api_url=https://api.binance.com, klines_path=/api/v3/klines
    - Spot Testnet: _api_url=https://testnet.binance.vision, klines_path=/api/v3/klines
    - USDT-M Futures: _api_url=https://fapi.binance.com, klines_path=/fapi/v1/klines
    - USDT-M Futures Testnet: _api_url=https://testnet.binancefuture.com, klines_path=/fapi/v1/klines
    - Coin-M Futures: _api_url=https://dapi.binance.com, klines_path=/dapi/v1/klines

    Required config:
        _api_url: str - API base URL (e.g., 'https://api.binance.com')
        klines_path: str - API path for klines endpoint (REQUIRED - must match market type)

    Uses Binance public REST API (no authentication required for public endpoints).
    """

    # Binance timeframe mapping
    TIMEFRAME_MAP = {
        '1m': '1m',
        '3m': '3m',
        '5m': '5m',
        '15m': '15m',
        '30m': '30m',
        '1h': '1h',
        '2h': '2h',
        '4h': '4h',
        '6h': '6h',
        '8h': '8h',
        '12h': '12h',
        '1d': '1d',
        '3d': '3d',
        '1w': '1w',
        '1M': '1M',
    }

    def __init__(self, config: dict, parent_logger, injected_deps: Dict[Type['Service'], 'Service'] = None):
        """
        Initialize Binance client.

        Args:
            config: Configuration dictionary with _api_url, klines_path, timeout_sec, etc.
            parent_logger: Parent logger for creating service-specific logger
            injected_deps: Dictionary of injected service dependencies

        Raises:
            ValueError: If required config keys (_api_url, klines_path) are missing
        """
        super().__init__(config, parent_logger, injected_deps=injected_deps)
        self._validate_binance_config()

        self._session = requests.Session()
        self._session.headers.update({
            'Accept': 'application/json',
            'User-Agent': 'SignalFabric/1.0'
        })

        self.logger.info(f"Binance client initialized with _api_url: {self.config['_api_url']}, klines_path: {self.config['klines_path']}")

    def _validate_binance_config(self) -> None:
        """
        Validate Binance-specific configuration.

        Raises:
            ValueError: If required klines_path is missing or invalid
        """
        if 'klines_path' not in self.config or not self.config['klines_path']:
            raise ValueError(
                "Config must contain 'klines_path'. "
                "Ensure it matches your _api_url: "
                "/api/v3/klines (Spot), /fapi/v1/klines (USDT-M), /dapi/v1/klines (Coin-M)"
            )

    def get_exchange_name(self) -> str:
        """Return the exchange name"""
        return "Binance"

    def get_metadata(self):
        """Return module metadata."""
        return {
            'unique_id': 'e42ca339-5ca9-4683-be18-e2195fd914bf',
            'name': 'binance_client',
            'version': '0.1.0',
            'author': 'koder0x'
        }

    @staticmethod
    def _normalize_symbol(symbol: str) -> str:
        """
        Normalize a symbol string to the format Binance expects.

        Strips any namespace prefix (e.g. 'spot:', 'futures:') and removes
        the '/' separator so that 'spot:ETH/USDT' becomes 'ETHUSDT'.

        Args:
            symbol: Raw symbol string, e.g. 'spot:ETH/USDT', 'ETH/USDT', or 'ETHUSDT'

        Returns:
            Binance-compatible uppercase symbol string, e.g. 'ETHUSDT'

        Raises:
            ValueError: If the resulting symbol is empty after normalization
        """
        # Strip namespace prefix (everything up to and including the first ':')
        if ':' in symbol:
            symbol = symbol.split(':', 1)[1]

        # Remove the '/' separator Binance does not accept
        symbol = symbol.replace('/', '')

        symbol = symbol.upper()

        if not symbol:
            raise ValueError(f"Symbol is empty after normalization")

        return symbol

    def _retrieve_ohlcv_impl(
        self,
        symbol: str,
        timeframe: str,
        limit: int,
        since: Optional[int]
    ) -> List[OHLCV]:
        """
        Retrieve OHLCV data from Binance API.

        Args:
            symbol: Trading pair (e.g., 'spot:ETH/USDT', 'ETH/USDT', or 'ETHUSDT')
            timeframe: Timeframe string (e.g., '1m', '1h', '1d')
            limit: Number of candles to retrieve (max 1000)
            since: Start time in milliseconds (optional)

        Returns:
            List of OHLCV objects

        Raises:
            ExchangeError: If API request fails or data is invalid
        """
        # Normalize symbol to Binance format: strip namespace prefix and '/' separator
        binance_symbol = self._normalize_symbol(symbol)

        # Get the API path from config
        api_path = self.config['klines_path']

        # Validate timeframe
        if timeframe not in self.TIMEFRAME_MAP:
            raise ExchangeError(
                f"Invalid timeframe '{timeframe}'. "
                f"Supported: {', '.join(self.TIMEFRAME_MAP.keys())}"
            )

        # Validate limit
        if limit > 1000:
            self.logger.warning(f"Limit {limit} exceeds Binance max (1000), using 1000")
            limit = 1000

        # Build request parameters
        params = {
            'symbol': binance_symbol,
            'interval': self.TIMEFRAME_MAP[timeframe],
            'limit': limit
        }

        if since is not None:
            params['startTime'] = since

        # Make API request using the market-specific path
        url = f"{self.config['_api_url']}{api_path}"

        try:
            response = self._session.get(
                url,
                params=params,
                timeout=self.config['timeout_sec']
            )
            response.raise_for_status()
            raw_data = response.json()

        except requests.exceptions.Timeout:
            raise ExchangeError(f"Request timeout after {self.config['timeout_sec']}s")
        except requests.exceptions.RequestException as e:
            raise ExchangeError(f"API request failed: {e}")
        except ValueError as e:
            raise ExchangeError(f"Invalid JSON response: {e}")

        # Transform Binance response to OHLCV objects
        return self._parse_binance_candles(raw_data, symbol)

    def _parse_binance_candles(self, raw_data: List, symbol: str) -> List[OHLCV]:
        """
        Parse Binance klines response to OHLCV objects.

        Binance klines format:
        [
            [
                1499040000000,      // 0: Open time
                "0.01634000",       // 1: Open
                "0.80000000",       // 2: High
                "0.01575800",       // 3: Low
                "0.01577100",       // 4: Close
                "148976.11427815",  // 5: Volume
                1499644799999,      // 6: Close time
                "2434.19055334",    // 7: Quote asset volume
                308,                // 8: Number of trades
                "1756.87402397",    // 9: Taker buy base volume
                "28.46694368",      // 10: Taker buy quote volume
                "0"                 // 11: Ignore
            ]
        ]

        Args:
            raw_data: List of klines from Binance API
            symbol: Trading pair symbol

        Returns:
            List of OHLCV objects

        Raises:
            ExchangeError: If data format is invalid
        """
        if not isinstance(raw_data, list):
            raise ExchangeError(f"Expected list response, got {type(raw_data)}")

        candles = []

        for idx, kline in enumerate(raw_data):
            try:
                if not isinstance(kline, list) or len(kline) < 6:
                    self.logger.warning(f"Skipping invalid kline at index {idx}: wrong format")
                    continue

                candle = OHLCV(
                    timestamp=int(kline[0]),
                    open=float(kline[1]),
                    high=float(kline[2]),
                    low=float(kline[3]),
                    close=float(kline[4]),
                    volume=float(kline[5]),
                    symbol=symbol
                )
                candles.append(candle)

            except (ValueError, TypeError, IndexError) as e:
                self.logger.warning(f"Skipping invalid kline at index {idx}: {e}")
                continue

        if not candles and raw_data:
            raise ExchangeError(
                f"Failed to parse any valid candles from {len(raw_data)} klines"
            )

        return candles

    def __enter__(self):
        """Enter context manager"""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Exit context manager - close session"""
        self._session.close()
        self.logger.info("Binance client session closed")
        return False
