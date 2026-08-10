"""
Fluent builder for Context configuration dicts.
"""


class ConfigBuilder:
    """Fluent builder for Context configuration dicts.

    Example:
        cfg = (ConfigBuilder()
            .service('hl_client', 'exchange/hyperliquid_client', 'HyperliquidClient',
                     api_url='https://api.hyperliquid.xyz')
            .service('hl_ohlcv', 'exchange/data_providers', 'OHLCVFetcher',
                     using=['hl_client'], ttl_1h=3600)
            .signal('rsi_hl', 'rsi_signal', ohlcv_service='hl_ohlcv')
            .build())
    """

    def __init__(self) -> None:
        self._signals: dict = {}
        self._services: dict = {}

    def service(self, name: str, module: str, binding: str, using: list[str] | None = None, **params) -> 'ConfigBuilder':
        """
        Register a service.

        Args:
            name: Config name for the service instance (e.g., 'hl_ohlcv')
            module: Service module path relative to the services directory
                (e.g., 'exchange/hyperliquid_client')
            binding: Class name within the module (e.g., 'HyperliquidClient')
            using: Optional list of service names this service depends on
            **params: Additional service configuration fields
        Returns:
            self, for chaining
        """
        entry: dict = {'_service': module, '_binding': binding}
        if using:
            entry['_using'] = list(using)
        entry.update(params)
        self._services[name] = entry
        return self

    def signal(self, name: str, binding: str, **params) -> 'ConfigBuilder':
        """
        Register a signal profile.

        Args:
            name: Profile name used to reference this signal (e.g., 'rsi_hl')
            binding: Handler module name (e.g., 'rsi_signal')
            **params: Additional handler configuration fields
        Returns:
            self, for chaining
        """
        entry = {'_binding': binding}
        entry.update(params)
        self._signals[name] = entry
        return self

    def hyperliquid_client(self, name: str = 'hyperliquid_client', timeout_sec: float = 10.0,
                            max_retries: int = 1, retry_delay: float = 0, **params) -> 'ConfigBuilder':
        """
        Register a HyperliquidClient service pinned to the mainnet API URL.

        Args:
            name: Config name for the service instance
            timeout_sec: Request timeout (default 10.0)
            max_retries: Max retry attempts (default 1)
            retry_delay: Delay between retries (default 0)
            **params: Additional overrides (excluding _api_url, use .service() for that)
        Returns:
            self, for chaining
        """
        return self.service(name, 'exchange/hyperliquid_client', 'HyperliquidClient',
                             _api_url='https://api.hyperliquid.xyz', timeout_sec=timeout_sec,
                             max_retries=max_retries, retry_delay=retry_delay, **params)

    def binance_spot_client(self, name: str = 'binance_spot_client', timeout_sec: float = 10.0,
                             max_retries: int = 1, retry_delay: float = 0, **params) -> 'ConfigBuilder':
        """
        Register a BinanceClient service pinned to the spot API URL.

        Args:
            name: Config name for the service instance
            timeout_sec: Request timeout (default 10.0)
            max_retries: Max retry attempts (default 1)
            retry_delay: Delay between retries (default 0)
            **params: Additional overrides (excluding _api_url/klines_path, use .service() for that)
        Returns:
            self, for chaining
        """
        return self.service(name, 'exchange/binance_client', 'BinanceClient',
                             _api_url='https://api.binance.com', klines_path='/api/v3/klines',
                             timeout_sec=timeout_sec, max_retries=max_retries,
                             retry_delay=retry_delay, **params)

    def binance_mf_client(self, name: str = 'binance_mf_client', timeout_sec: float = 10.0,
                           max_retries: int = 1, retry_delay: float = 0, **params) -> 'ConfigBuilder':
        """
        Register a BinanceClient service pinned to the USDT-margined futures API URL.

        Args:
            name: Config name for the service instance
            timeout_sec: Request timeout (default 10.0)
            max_retries: Max retry attempts (default 1)
            retry_delay: Delay between retries (default 0)
            **params: Additional overrides (excluding _api_url/klines_path, use .service() for that)
        Returns:
            self, for chaining
        """
        return self.service(name, 'exchange/binance_client', 'BinanceClient',
                             _api_url='https://fapi.binance.com', klines_path='/fapi/v1/klines',
                             timeout_sec=timeout_sec, max_retries=max_retries,
                             retry_delay=retry_delay, **params)

    def kraken_spot_client(self, name: str = 'kraken_spot_client', timeout_sec: float = 10.0,
                            max_retries: int = 1, retry_delay: float = 0, **params) -> 'ConfigBuilder':
        """
        Register a KrakenClient service pinned to the spot API URL.

        Args:
            name: Config name for the service instance
            timeout_sec: Request timeout (default 10.0)
            max_retries: Max retry attempts (default 1)
            retry_delay: Delay between retries (default 0)
            **params: Additional overrides (excluding _api_url, use .service() for that)
        Returns:
            self, for chaining
        """
        return self.service(name, 'exchange/kraken_client', 'KrakenClient',
                             _api_url='https://api.kraken.com', timeout_sec=timeout_sec,
                             max_retries=max_retries, retry_delay=retry_delay, **params)

    def cache_manager(self, name: str = 'cache_manager', max_items: int = 10000,
                       max_bytes: int = 104857600, **params) -> 'ConfigBuilder':
        """
        Register a CacheManager service with sane defaults.

        Args:
            name: Config name for the service instance
            max_items: Max cached entries (default 10000)
            max_bytes: Max cache size in bytes (default 100MB)
            **params: Additional overrides
        Returns:
            self, for chaining
        """
        return self.service(name, 'cache', 'CacheManager',
                             max_items=max_items, max_bytes=max_bytes, **params)

    def ohlcv(self, name: str, using: list[str], ttl_1m: int = 60, ttl_5m: int = 300,
              ttl_1h: int = 3600, ttl_1d: int = 86400, ttl_default: str = 'closest',
              **params) -> 'ConfigBuilder':
        """
        Register an OHLCVFetcher service with sane TTL defaults.

        Args:
            name: Config name for the service instance
            using: Service names this fetcher depends on (exchange client, cache manager)
            ttl_1m, ttl_5m, ttl_1h, ttl_1d: Per-timeframe cache TTLs (seconds)
            ttl_default: Fallback TTL strategy (default 'closest')
            **params: Additional overrides
        Returns:
            self, for chaining
        """
        return self.service(name, 'exchange/data_providers', 'OHLCVFetcher', using=using,
                             ttl_1m=ttl_1m, ttl_5m=ttl_5m, ttl_1h=ttl_1h, ttl_1d=ttl_1d,
                             ttl_default=ttl_default, **params)

    def build(self) -> dict:
        """
        Return the config dict, ready for Context.from_dict().

        Returns:
            Dict with 'signals' and 'services' flat mappings
        """
        return {'signals': dict(self._signals), 'services': dict(self._services)}
