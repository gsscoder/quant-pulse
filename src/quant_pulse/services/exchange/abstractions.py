from abc import abstractmethod
from dataclasses import dataclass
from typing import List, Optional, Type, Dict, Protocol, runtime_checkable
import time

# Import Service base class
from quant_pulse._core.service_abc import Service


@dataclass(frozen=True)
class OHLCV:
    """OHLCV candle data model with validation"""
    timestamp: int  # Unix timestamp in milliseconds
    open: float
    high: float
    low: float
    close: float
    volume: float
    symbol: str

    def __post_init__(self) -> None:
        """Validate OHLCV data integrity"""
        if self.timestamp <= 0:
            raise ValueError(f"Invalid timestamp: {self.timestamp}")
        if not all(x >= 0 for x in [self.open, self.high, self.low, self.close, self.volume]):
            raise ValueError("OHLCV values cannot be negative")
        if self.high < self.low:
            raise ValueError(f"High ({self.high}) cannot be less than low ({self.low})")
        if self.high < max(self.open, self.close) or self.low > min(self.open, self.close):
            raise ValueError("High/Low price range violation")


@runtime_checkable
class OHLCVProvider(Protocol):
    """
    Protocol defining the interface for OHLCV data providers.

    Any class implementing this protocol can provide OHLCV candle data,
    regardless of the underlying source (exchange API, disk files, database, mock, etc.).

    This enables:
    - Live trading: OHLCVFetcher (from exchange APIs)
    - Backtesting: OHLCVFileLoader (from JSON files)
    - Testing: Mock providers
    - Future: Database providers, streaming providers, etc.

    Implementations must provide the retrieve_ohlcv() method with this exact signature.
    """

    def retrieve_ohlcv(
        self,
        symbol: str,
        timeframe: str,
        limit: int = 500,
        since: Optional[int] = None,
        disable_retries: bool = False
    ) -> List[OHLCV]:
        """
        Retrieve OHLCV candles from the data source.

        Args:
            symbol: Trading pair symbol (e.g., 'BTC/USDT')
            timeframe: Time frame string (e.g., '1m', '5m', '1h')
            limit: Maximum number of candles to retrieve (default: 500)
            since: Timestamp in milliseconds to fetch candles from (optional)
            disable_retries: If True, disables retry logic for this call (default: False)

        Returns:
            List[OHLCV]: List of validated OHLCV candles in chronological order

        Raises:
            ValueError: If parameters are invalid
            Exception: Implementation-specific errors (network, file I/O, etc.)
        """
        ...


class ExchangeClient(Service):
    """
    Abstract base class for exchange clients.
    Enforces consistent interface while allowing exchange-specific implementations.

    Required config keys:
        _api_url: str - API base URL (e.g., 'https://api.binance.com')
        timeout_sec: float - Request timeout in seconds (default: 30.0)
        rate_limit_per_second: float - Optional rate limit (default: None)
        max_retries: int - Maximum retry attempts (default: 3)
        retry_delay: float - Delay between retries in seconds (default: 1.0)
    """

    def __init__(self, config: dict, parent_logger, injected_deps: Dict[Type['Service'], 'Service'] = None) -> None:
        """
        Initialize exchange client with configuration and parent logger.

        Args:
            config: Configuration dictionary with required keys
            parent_logger: Parent logger for creating service-specific logger
            injected_deps: Dictionary of injected service dependencies

        Raises:
            ValueError: If required config keys are missing or invalid
        """
        super().__init__(config, parent_logger, injected_deps=injected_deps)
        self._last_request_time: Optional[float] = None

        # Validate required config
        self._validate_config()

        self.logger.info(
            f"Initialized {self.__class__.__name__} at {self.config['_api_url']}"
        )

    def _validate_config(self) -> None:
        """Validate configuration dictionary"""
        # Required field: _api_url
        if '_api_url' not in self.config or not self.config['_api_url']:
            raise ValueError("Config must contain '_api_url' (API base URL)")
        if not isinstance(self.config['_api_url'], str):
            raise ValueError("'_api_url' must be a string")

        # Optional fields with defaults
        self.config.setdefault('timeout_sec', 30.0)
        self.config.setdefault('rate_limit_per_second', None)
        self.config.setdefault('max_retries', 3)
        self.config.setdefault('retry_delay', 1.0)

        # Validate types and values
        if not isinstance(self.config['timeout_sec'], (int, float)) or self.config['timeout_sec'] <= 0:
            raise ValueError("'timeout_sec' must be a positive number")
        if not isinstance(self.config['max_retries'], int) or self.config['max_retries'] < 0:
            raise ValueError("'max_retries' must be a non-negative integer")
        if not isinstance(self.config['retry_delay'], (int, float)) or self.config['retry_delay'] < 0:
            raise ValueError("'retry_delay' must be a non-negative number")
        if self.config['rate_limit_per_second'] is not None:
            if not isinstance(self.config['rate_limit_per_second'], (int, float)) or self.config['rate_limit_per_second'] <= 0:
                raise ValueError("'rate_limit_per_second' must be a positive number if specified")

    def _enforce_rate_limit(self) -> None:
        """
        Enforce rate limiting between requests.

        If rate_limit_per_second is configured, ensures minimum time interval
        between consecutive requests by sleeping if necessary.
        """
        if self.config['rate_limit_per_second'] is None:
            return

        if self._last_request_time is not None:
            min_interval = 1.0 / self.config['rate_limit_per_second']
            elapsed = time.time() - self._last_request_time

            if elapsed < min_interval:
                sleep_time = min_interval - elapsed
                self.logger.debug(f"Rate limiting: sleeping {sleep_time:.3f}s")
                time.sleep(sleep_time)

        self._last_request_time = time.time()

    def _validate_limit(self, limit: int) -> int:
        """Hook for exchange-specific limit policy. Default: require a positive int."""
        if limit <= 0:
            raise ValueError(f"Limit must be positive, got {limit}")
        return limit

    def retrieve_ohlcv(
        self,
        symbol: str,
        timeframe: str,
        limit: int = 500,
        since: Optional[int] = None,
        disable_retries: bool = False
    ) -> List[OHLCV]:
        """
        Retrieve OHLCV candles with retry logic and rate limiting.

        Args:
            symbol: Trading pair symbol (e.g., 'BTC/USDT')
            timeframe: Time frame string (e.g., '1m', '5m', '1h')
            limit: Maximum number of candles to retrieve
            since: Timestamp in milliseconds to fetch candles from (optional)
            disable_retries: If True, disables retry logic for this call

        Returns:
            List[OHLCV]: List of validated OHLCV candles

        Raises:
            ValueError: If parameters are invalid
            ExchangeError: If all retry attempts fail
        """
        self.logger.debug(
            f"Retrieving OHLCV for {symbol} {timeframe}, limit: {limit}"
        )

        # Validation
        if not symbol or not isinstance(symbol, str):
            raise ValueError("Symbol must be a non-empty string")
        if not timeframe or not isinstance(timeframe, str):
            raise ValueError("Timeframe must be a non-empty string")
        limit = self._validate_limit(limit)
        if since is not None and since <= 0:
            raise ValueError(f"Since timestamp must be positive, got {since}")

        # Determine retry attempts
        max_attempts = 1 if disable_retries else self.config['max_retries']
        last_error: Optional[Exception] = None

        # Retry loop with simple backoff
        for attempt in range(max_attempts):
            try:
                # Enforce rate limiting before request
                self._enforce_rate_limit()

                # Call exchange-specific implementation
                candles = self._retrieve_ohlcv_impl(symbol, timeframe, limit, since)

                self.logger.info(
                    f"Retrieved {len(candles)} candles for {symbol} {timeframe} "
                    f"(attempt {attempt + 1}/{max_attempts})"
                )
                return candles

            except Exception as e:
                last_error = e
                if attempt < max_attempts - 1:
                    self.logger.warning(
                        f"Attempt {attempt + 1}/{max_attempts} failed: {e}. "
                        f"Retrying in {self.config['retry_delay']}s..."
                    )
                    time.sleep(self.config['retry_delay'])
                else:
                    self.logger.error(f"Final attempt {attempt + 1} failed: {e}")

        # All retries exhausted
        raise ExchangeError(
            f"Failed to retrieve OHLCV for {symbol} {timeframe} "
            f"after {max_attempts} attempts: {last_error}"
        )
    
    @abstractmethod
    def _retrieve_ohlcv_impl(
        self,
        symbol: str,
        timeframe: str,
        limit: int,
        since: Optional[int]
    ) -> List[OHLCV]:
        """
        Exchange-specific implementation of OHLCV retrieval.

        Subclasses must implement this to:
        1. Make the actual API call to the exchange
        2. Parse the exchange-specific response format
        3. Transform raw data to validated OHLCV objects
        4. Return the list of OHLCV candles

        Args:
            symbol: Trading pair symbol
            timeframe: Time frame for candles
            limit: Maximum number of candles
            since: Starting timestamp (optional)

        Returns:
            List of validated OHLCV objects

        Note:
            Do not handle retries or rate limiting - those are managed by retrieve_ohlcv.
        """
        pass
    
    @abstractmethod
    def get_exchange_name(self) -> str:
        """Return the name of the exchange"""
        pass

    # get_metadata() is abstract - must be implemented by subclasses (Binance, Hyperliquid, etc.)

    def __str__(self) -> str:
        return f"{self.get_exchange_name()}Client(url={self.config['_api_url']})"


class ExchangeError(Exception):
    """Custom exception for exchange-related errors"""
    pass
