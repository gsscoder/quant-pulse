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

    def build(self) -> dict:
        """
        Return the config dict, ready for Context.from_dict().

        Returns:
            Dict with 'signals' and 'services' flat mappings
        """
        return {'signals': dict(self._signals), 'services': dict(self._services)}
