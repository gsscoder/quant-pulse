"""
Kraken exchange client implementation.
Provides OHLCV data retrieval from Kraken public API.
Supports Kraken Spot markets.
"""

import uuid
import requests
from typing import List, Optional, Type, Dict

from .abstractions import ExchangeClient, OHLCV, ExchangeError


class KrakenClient(ExchangeClient):
    """
    Kraken exchange client for retrieving OHLCV candlestick data.

    Configured for Kraken Spot via config:
    - Spot: _api_url=https://api.kraken.com

    Required config:
        _api_url: str - API base URL (e.g., 'https://api.kraken.com')

    Uses Kraken public REST API (no authentication required for public endpoints).
    OHLC path is fixed (Kraken spot has a single OHLC endpoint), so it is a
    class constant rather than a config key.
    """

    # Kraken OHLC interval mapping (integer minutes)
    TIMEFRAME_MAP: Dict[str, int] = {
        '1m': 1,
        '5m': 5,
        '15m': 15,
        '30m': 30,
        '1h': 60,
        '4h': 240,
        '1d': 1440,
        '1w': 10080,
    }

    # Kraken spot has exactly one OHLC endpoint - no market variants
    OHLC_PATH = '/0/public/OHLC'

    # Kraken public endpoints used by list_markets()
    ASSET_PAIRS_PATH = '/0/public/AssetPairs'
    TICKER_PATH = '/0/public/Ticker'

    # Ticker's `pair` query param is comma-joined pair names in a single URL;
    # batch requests to keep URLs a reasonable length rather than sending
    # hundreds of pairs (and their commas) in one query string.
    TICKER_BATCH_SIZE = 75

    def __init__(self, config: dict, parent_logger, injected_deps: Dict[Type['Service'], 'Service'] = None):
        """
        Initialize Kraken client.

        Args:
            config: Configuration dictionary with _api_url, timeout_sec, etc.
            parent_logger: Parent logger for creating service-specific logger
            injected_deps: Dictionary of injected service dependencies

        Raises:
            ValueError: If required config keys (_api_url) are missing
        """
        super().__init__(config, parent_logger, injected_deps=injected_deps)

        self._session = requests.Session()
        self._session.headers.update({
            'Accept': 'application/json',
            'User-Agent': 'SignalFabric/1.0'
        })

        self.logger.info(f"Kraken client initialized with _api_url: {self.config['_api_url']}")

    def get_exchange_name(self) -> str:
        """Return the exchange name"""
        return "Kraken"

    def get_metadata(self):
        """Return module metadata."""
        return {
            'unique_id': str(uuid.uuid4()),
            'name': 'kraken_client',
            'version': '0.1.0',
            'author': 'koder0x'
        }

    @staticmethod
    def _normalize_symbol(symbol: str) -> str:
        """
        Normalize a symbol string to the format Kraken expects.

        Strips any namespace prefix (e.g. 'spot:', 'futures:') and removes
        the '/' separator so that 'spot:XBT/USD' becomes 'XBTUSD'.

        Note: this performs no alias translation. Kraken uses its own asset
        codes (e.g. 'XBT' instead of 'BTC') and the caller must already pass
        Kraken-native asset codes - translating common aliases is explicitly
        out of scope here.

        Args:
            symbol: Raw symbol string, e.g. 'spot:XBT/USD', 'XBT/USD', or 'XBTUSD'

        Returns:
            Kraken-compatible uppercase symbol string, e.g. 'XBTUSD'

        Raises:
            ValueError: If the resulting symbol is empty after normalization
        """
        # Strip namespace prefix (everything up to and including the first ':')
        if ':' in symbol:
            symbol = symbol.split(':', 1)[1]

        # Remove the '/' separator Kraken does not accept
        symbol = symbol.replace('/', '')

        symbol = symbol.upper()

        if not symbol:
            raise ValueError(f"Symbol is empty after normalization")

        return symbol

    def _validate_limit(self, limit: int) -> int:
        """
        Hook for Kraken-specific limit policy.

        Kraken's OHLC endpoint has no server-side limit/count parameter - it
        always returns its own fixed recent window (~720 candles). Any
        explicit candle count is honored client-side instead: the full
        window is fetched and then sliced to the most recent `limit`
        candles in `_retrieve_ohlcv_impl` (or returned unsliced when
        `limit == -1`, the "no constraint" sentinel).

        Args:
            limit: Requested limit (-1 means "no constraint requested")

        Returns:
            The limit unchanged, if positive or the -1 sentinel

        Raises:
            ExchangeError: If limit is 0 or negative and not the -1 sentinel
        """
        if limit != -1 and limit <= 0:
            raise ExchangeError(
                f"Limit must be a positive int or -1 (no constraint), got {limit}"
            )
        return limit

    def _retrieve_ohlcv_impl(
        self,
        symbol: str,
        timeframe: str,
        limit: int,
        since: Optional[int]
    ) -> List[OHLCV]:
        """
        Retrieve OHLCV data from Kraken API.

        Args:
            symbol: Trading pair (e.g., 'spot:XBT/USD', 'XBT/USD', or 'XBTUSD')
            timeframe: Timeframe string (e.g., '1m', '1h', '1d')
            limit: Candle count to return, sliced client-side to the most
                recent `limit` candles; -1 returns Kraken's full window
            since: Start time in milliseconds (optional)

        Returns:
            List of OHLCV objects

        Raises:
            ExchangeError: If API request fails or data is invalid
        """
        # Normalize symbol to Kraken format: strip namespace prefix and '/' separator
        kraken_symbol = self._normalize_symbol(symbol)

        # Validate timeframe
        if timeframe not in self.TIMEFRAME_MAP:
            raise ExchangeError(
                f"Invalid timeframe '{timeframe}'. "
                f"Supported: {', '.join(self.TIMEFRAME_MAP.keys())}"
            )

        # Build request parameters. Kraken has no limit/count parameter, so
        # `limit` is not sent to the API - the full window is requested and
        # sliced to the most recent `limit` candles after parsing instead.
        params = {
            'pair': kraken_symbol,
            'interval': self.TIMEFRAME_MAP[timeframe],
        }

        if since is not None:
            # Base contract's `since` is milliseconds; Kraken wants seconds.
            params['since'] = since // 1000

        url = f"{self.config['_api_url']}{self.OHLC_PATH}"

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

        # Transform Kraken response to OHLCV objects, oldest to newest
        candles = self._parse_kraken_candles(raw_data, symbol)

        # Kraken has no server-side limit/count param: slice to the most
        # recent `limit` candles here. -1 is the "no constraint" sentinel.
        if limit != -1:
            candles = candles[-limit:]

        return candles

    def _parse_kraken_candles(self, raw_data: dict, symbol: str) -> List[OHLCV]:
        """
        Parse Kraken OHLC response to OHLCV objects.

        Kraken OHLC response format:
        {
            "error": [],
            "result": {
                "XXBTZUSD": [
                    [
                        1499040000,     // 0: Time
                        "0.01634000",   // 1: Open
                        "0.80000000",   // 2: High
                        "0.01575800",   // 3: Low
                        "0.01577100",   // 4: Close
                        "0.01576500",   // 5: VWAP (unused)
                        "148976.11427815", // 6: Volume
                        308             // 7: Count
                    ]
                ],
                "last": 1499644799
            }
        }

        Kraken returns HTTP 200 even for logical/application errors, and
        echoes back its own canonical pair name as the result key (which may
        not exactly match the requested pair), alongside a 'last' checkpoint
        timestamp that is not candle data.

        Args:
            raw_data: Parsed JSON response from Kraken API
            symbol: Trading pair symbol

        Returns:
            List of OHLCV objects

        Raises:
            ExchangeError: If data format is invalid or Kraken reports an error
        """
        if raw_data.get('error'):
            raise ExchangeError(f"Kraken API error: {raw_data['error']}")

        result = raw_data.get('result', {})

        rows = None
        for key, value in result.items():
            if key == 'last':
                continue
            rows = value
            break

        if rows is None:
            raise ExchangeError("Kraken response contained no OHLC data key")

        candles = []

        for idx, row in enumerate(rows):
            try:
                candle = OHLCV(
                    timestamp=int(row[0]) * 1000,  # Kraken gives seconds, OHLCV contract wants ms
                    open=float(row[1]),
                    high=float(row[2]),
                    low=float(row[3]),
                    close=float(row[4]),
                    volume=float(row[6]),
                    symbol=symbol
                )
                candles.append(candle)

            except (ValueError, TypeError, IndexError) as e:
                self.logger.warning(f"Skipping invalid OHLC row at index {idx}: {e}")
                continue

        if not candles and rows:
            raise ExchangeError(
                f"Failed to parse any valid candles from {len(rows)} OHLC rows"
            )

        return candles

    def _list_markets_impl(self, quote: Optional[str]) -> List[dict]:
        """
        List tradeable Kraken markets ranked by 24h quote volume.

        Two-step public API dance: AssetPairs gives the tradeable universe
        (pair key -> wsname/quote), Ticker gives the volume/vwap needed to
        derive quote_volume_24h. Ticker's 'v' is base-asset volume and 'p'
        is VWAP, both as [today, last_24h] pairs; quote_volume_24h is
        v[1] * p[1].

        Args:
            quote: If given, only Kraken pairs whose native 'quote' field
                matches exactly are queried and returned. Cuts down on
                Ticker request volume by filtering before that call.

        Returns:
            List of {'symbol', 'quote_volume_24h', 'quote'} dicts, sorted
            descending by quote_volume_24h. 'symbol' is the pair's wsname
            (e.g. 'XBT/USD') - a form _normalize_symbol accepts unchanged
            for retrieve_ohlcv.

        Raises:
            ExchangeError: If an API request fails or a response is invalid.
        """
        pairs = self._fetch_asset_pairs(quote)
        if not pairs:
            return []

        volumes = self._fetch_ticker_volumes(list(pairs.keys()))

        markets = []
        for pair_key, info in pairs.items():
            quote_volume_24h = volumes.get(pair_key)
            if quote_volume_24h is None:
                continue
            markets.append({
                'symbol': info['wsname'],
                'quote_volume_24h': quote_volume_24h,
                'quote': info['quote'],
            })

        markets.sort(key=lambda m: m['quote_volume_24h'], reverse=True)
        return markets

    def _fetch_asset_pairs(self, quote: Optional[str]) -> Dict[str, dict]:
        """
        Fetch Kraken's tradeable asset pairs, optionally pre-filtered by quote.

        Args:
            quote: If given, skip pairs whose native 'quote' field doesn't
                match this value exactly.

        Returns:
            Dict of pair_key -> {'wsname', 'quote', 'altname'}. Pairs
            missing a 'wsname' or 'quote' are skipped (non-tradeable/dark
            pairs have no wsname). Pairs whose 'status' is not 'online'
            (e.g. 'post_only', 'cancel_only', 'limit_only', 'reduce_only',
            'work_in_progress') are also skipped: they are not normally
            tradeable, and Kraken's Ticker endpoint rejects any batch
            request containing them, which would break the whole scan.

        Raises:
            ExchangeError: If the API request fails or the response is invalid.
        """
        url = f"{self.config['_api_url']}{self.ASSET_PAIRS_PATH}"

        try:
            response = self._session.get(url, timeout=self.config['timeout_sec'])
            response.raise_for_status()
            raw_data = response.json()

        except requests.exceptions.Timeout:
            raise ExchangeError(f"Request timeout after {self.config['timeout_sec']}s")
        except requests.exceptions.RequestException as e:
            raise ExchangeError(f"API request failed: {e}")
        except ValueError as e:
            raise ExchangeError(f"Invalid JSON response: {e}")

        if raw_data.get('error'):
            raise ExchangeError(f"Kraken API error: {raw_data['error']}")

        result = raw_data.get('result', {})

        pairs: Dict[str, dict] = {}
        for pair_key, info in result.items():
            if not isinstance(info, dict):
                continue
            if info.get('status') != 'online':
                continue
            wsname = info.get('wsname')
            pair_quote = info.get('quote')
            if not wsname or not pair_quote:
                continue
            if quote is not None and pair_quote != quote:
                continue
            pairs[pair_key] = {
                'wsname': wsname,
                'quote': pair_quote,
                'altname': info.get('altname'),
            }

        return pairs

    def _fetch_ticker_volumes(self, pair_keys: List[str]) -> Dict[str, float]:
        """
        Fetch 24h quote-asset volume per pair from Kraken's Ticker endpoint.

        Batches pair keys into TICKER_BATCH_SIZE-sized chunks per request to
        keep the comma-joined `pair` query param a reasonable length.

        Args:
            pair_keys: Kraken pair keys (AssetPairs result keys) to query.

        Returns:
            Dict of pair_key -> quote_volume_24h (v[1] * p[1]). Pairs the
            Ticker response entry can't be parsed for are omitted.

        Raises:
            ExchangeError: If a batch request fails or a response is invalid.
        """
        volumes: Dict[str, float] = {}
        url = f"{self.config['_api_url']}{self.TICKER_PATH}"

        for i in range(0, len(pair_keys), self.TICKER_BATCH_SIZE):
            batch = pair_keys[i:i + self.TICKER_BATCH_SIZE]
            params = {'pair': ','.join(batch)}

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

            if raw_data.get('error'):
                raise ExchangeError(f"Kraken API error: {raw_data['error']}")

            result = raw_data.get('result', {})

            for pair_key, ticker in result.items():
                try:
                    volume_24h = float(ticker['v'][1])
                    vwap_24h = float(ticker['p'][1])
                    volumes[pair_key] = volume_24h * vwap_24h
                except (KeyError, IndexError, TypeError, ValueError) as e:
                    self.logger.warning(f"Skipping ticker for {pair_key}: {e}")
                    continue

        return volumes

    def __enter__(self):
        """Enter context manager"""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Exit context manager - close session"""
        self._session.close()
        self.logger.info("Kraken client session closed")
        return False
