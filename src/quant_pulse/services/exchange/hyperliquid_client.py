"""
Hyperliquid DEX client implementation.
Provides OHLCV data retrieval from Hyperliquid public API.
Supports both perpetuals (BTC, ETH) and spot pairs (PURR/USDC, @107).
"""

from typing import List, Optional, Type, Dict
from hyperliquid.info import Info
from hyperliquid.utils import constants

from .abstractions import ExchangeClient, OHLCV, ExchangeError


class HyperliquidClient(ExchangeClient):
    """
    Hyperliquid DEX client for retrieving OHLCV candlestick data.

    Each instance is configured for ONE specific market via config.
    Symbols are passed through as-is to the API.

    Required config:
        _api_url: str - API base URL (e.g., 'https://api.hyperliquid.xyz' for prod,
                        'https://api.hyperliquid-testnet.xyz' for testnet)

    Uses Hyperliquid Python SDK (no authentication required for public data).
    Rate limit: ~100 req/min per IP for public endpoints.
    """

    # Hyperliquid interval mapping
    TIMEFRAME_MAP = {
        '1m': '1m',
        '5m': '5m',
        '15m': '15m',
        '1h': '1h',
        '4h': '4h',
        '1d': '1d',
    }

    def __init__(self, config: dict, parent_logger, injected_deps: Dict[Type['Service'], 'Service'] = None):
        """
        Initialize Hyperliquid client.

        Args:
            config: Configuration dictionary with _api_url, timeout_sec, etc.
            parent_logger: Parent logger for creating service-specific logger
            injected_deps: Dictionary of injected service dependencies
        """
        super().__init__(config, parent_logger, injected_deps=injected_deps)

        # Initialize Hyperliquid Info client (read-only, no authentication)
        # _api_url should be the API URL (e.g., constants.MAINNET_API_URL)
        # skip_ws=True since we're only doing REST calls for OHLCV
        try:
            # spot_meta stub: skips Info's eager live spot-metadata fetch/parse (broken against
            # the current API response shape in hyperliquid-python-sdk==0.20.1). Safe: we only
            # ever call candles_snapshot(), never the spot asset name/index mapping it builds.
            self._info_client = Info(
                base_url=self.config['_api_url'],
                skip_ws=True,
                spot_meta={'universe': [], 'tokens': []}
            )
            self.logger.info("Hyperliquid Info client initialized")
        except Exception as e:
            self.logger.error(f"Failed to initialize Hyperliquid Info client: {e}")
            raise

    def get_exchange_name(self) -> str:
        """Return the exchange name"""
        return "Hyperliquid"

    def get_metadata(self):
        """Return module metadata."""
        return {
            'unique_id': 'c0b5fd41-adb3-4040-b52c-584b37f051c2',
            'name': 'hyperliquid_client',
            'version': '0.1.0',
            'author': 'koder0x'
        }

    def _list_markets_impl(self, quote: Optional[str]) -> List[dict]:
        """
        List tradeable Hyperliquid perpetual markets ranked by 24h notional volume.

        Perps only, no quote-asset concept: coin names like 'BTC', 'ETH'
        with USD-notional implicit. Uses Info.meta_and_asset_ctxs(), which
        returns a [meta, asset_ctxs] pair where meta['universe'][i] and
        asset_ctxs[i] describe the same asset by position; 'dayNtlVlm' is
        the 24h notional volume in USD.

        Args:
            quote: Since Hyperliquid perps have no quote asset other than
                implicit USD notional, any value other than 'USD'
                (case-insensitive) or None matches nothing.

        Returns:
            List of {'symbol', 'quote_volume_24h', 'quote'} dicts, sorted
            descending by quote_volume_24h. 'symbol' is the coin name
            (e.g. 'BTC') - the same form _retrieve_ohlcv_impl accepts
            unchanged. 'quote' is always 'USD'. Empty list if `quote` is
            given and isn't 'USD' (case-insensitive).

        Raises:
            ExchangeError: If the API request fails or the response is invalid.
        """
        if quote is not None and quote.upper() != 'USD':
            return []

        try:
            meta_and_ctxs = self._info_client.meta_and_asset_ctxs()

            if meta_and_ctxs is None:
                raise ExchangeError("API returned None")

        except AttributeError as e:
            raise ExchangeError(f"Hyperliquid SDK error: {e}")
        except Exception as e:
            raise ExchangeError(f"API request failed: {e}")

        if not isinstance(meta_and_ctxs, list) or len(meta_and_ctxs) < 2:
            raise ExchangeError(f"Expected [meta, asset_ctxs] response, got {meta_and_ctxs!r}")

        meta, asset_ctxs = meta_and_ctxs[0], meta_and_ctxs[1]
        universe = meta.get('universe', []) if isinstance(meta, dict) else []

        if not isinstance(asset_ctxs, list):
            raise ExchangeError(f"Expected list of asset contexts, got {type(asset_ctxs)}")

        markets = []
        for idx, (asset, ctx) in enumerate(zip(universe, asset_ctxs)):
            try:
                name = asset['name']
                quote_volume_24h = float(ctx['dayNtlVlm'])

                markets.append({
                    'symbol': name,
                    'quote_volume_24h': quote_volume_24h,
                    'quote': 'USD',
                })

            except (KeyError, TypeError, ValueError) as e:
                self.logger.warning(f"Skipping invalid asset at index {idx}: {e}")
                continue

        if not markets and universe:
            raise ExchangeError(
                f"Failed to parse any valid markets from {len(universe)} assets"
            )

        markets.sort(key=lambda m: m['quote_volume_24h'], reverse=True)
        return markets

    def _retrieve_ohlcv_impl(
        self,
        symbol: str,
        timeframe: str,
        limit: int,
        since: Optional[int]
    ) -> List[OHLCV]:
        """
        Retrieve OHLCV data from Hyperliquid API.

        Args:
            symbol: Trading pair
                - Perpetuals: 'BTC', 'ETH', etc.
                - Spot: 'PURR/USDC', '@107' (HYPE), etc.
            timeframe: Timeframe string (e.g., '1m', '1h', '1d')
            limit: Number of candles to retrieve (max ~500 per request)
            since: Start time in milliseconds (optional)

        Returns:
            List of OHLCV objects

        Raises:
            ExchangeError: If API request fails or data is invalid
        """
        # Use symbol as-is (caller is responsible for correct format)
        normalized_symbol = symbol

        # Validate timeframe
        if timeframe not in self.TIMEFRAME_MAP:
            raise ExchangeError(
                f"Invalid timeframe '{timeframe}'. "
                f"Supported: {', '.join(self.TIMEFRAME_MAP.keys())}"
            )

        # Validate limit
        if limit > 500:
            self.logger.warning(f"Limit {limit} exceeds Hyperliquid max (~500), using 500")
            limit = 500

        # Calculate time range
        # Hyperliquid requires both start_time and end_time
        if since is None:
            # Default: get most recent candles
            import time
            end_time = int(time.time() * 1000)
            # Calculate start time based on limit and interval
            interval_ms = self._get_interval_milliseconds(timeframe)
            start_time = end_time - (limit * interval_ms)
        else:
            start_time = since
            interval_ms = self._get_interval_milliseconds(timeframe)
            end_time = start_time + (limit * interval_ms)

        # Make API request
        try:
            candles = self._info_client.candles_snapshot(
                name=normalized_symbol,
                interval=self.TIMEFRAME_MAP[timeframe],
                startTime=start_time,
                endTime=end_time
            )

            if candles is None:
                raise ExchangeError("API returned None")

        except AttributeError as e:
            raise ExchangeError(f"Hyperliquid SDK error: {e}")
        except Exception as e:
            raise ExchangeError(f"API request failed: {e}")

        # Transform Hyperliquid response to OHLCV objects
        return self._parse_hyperliquid_candles(candles, symbol)

    def _get_interval_milliseconds(self, timeframe: str) -> int:
        """
        Convert timeframe to milliseconds.

        Args:
            timeframe: Timeframe string (e.g., '1m', '1h', '1d')

        Returns:
            Interval in milliseconds
        """
        intervals = {
            '1m': 60 * 1000,
            '5m': 5 * 60 * 1000,
            '15m': 15 * 60 * 1000,
            '1h': 60 * 60 * 1000,
            '4h': 4 * 60 * 60 * 1000,
            '1d': 24 * 60 * 60 * 1000,
        }
        return intervals.get(timeframe, 60 * 1000)

    def _parse_hyperliquid_candles(self, raw_data: List, symbol: str) -> List[OHLCV]:
        """
        Parse Hyperliquid candle response to OHLCV objects.

        Hyperliquid candles format (from SDK documentation):
        [
            {
                "t": 1672531200000,  // timestamp
                "T": 1672534799999,  // close timestamp
                "o": "16500.0",      // open
                "h": "16600.0",      // high
                "l": "16450.0",      // low
                "c": "16550.0",      // close
                "v": "123.45",       // volume
                "n": 150             // number of trades
            }
        ]

        Args:
            raw_data: List of candles from Hyperliquid API
            symbol: Trading pair symbol

        Returns:
            List of OHLCV objects

        Raises:
            ExchangeError: If data format is invalid
        """
        if not isinstance(raw_data, list):
            raise ExchangeError(f"Expected list response, got {type(raw_data)}")

        candles = []

        for idx, candle in enumerate(raw_data):
            try:
                if not isinstance(candle, dict):
                    self.logger.warning(f"Skipping invalid candle at index {idx}: not a dict")
                    continue

                # Extract fields
                ohlcv = OHLCV(
                    timestamp=int(candle['t']),
                    open=float(candle['o']),
                    high=float(candle['h']),
                    low=float(candle['l']),
                    close=float(candle['c']),
                    volume=float(candle['v']),
                    symbol=symbol
                )
                candles.append(ohlcv)

            except (KeyError, ValueError, TypeError) as e:
                self.logger.warning(f"Skipping invalid candle at index {idx}: {e}")
                continue

        if not candles and raw_data:
            raise ExchangeError(
                f"Failed to parse any valid candles from {len(raw_data)} candles"
            )

        return candles

    def __enter__(self):
        """Enter context manager"""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Exit context manager - cleanup resources"""
        # Hyperliquid Info client doesn't need explicit cleanup for REST-only usage
        self.logger.info("Hyperliquid client session closed")
        return False
