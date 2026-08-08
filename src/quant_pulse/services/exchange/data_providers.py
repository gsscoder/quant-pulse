"""
Exchange data provider services.
High-level services that combine exchange clients with caching for optimized data retrieval.
"""

from typing import Dict, List, Optional, Type
from dataclasses import dataclass
import time

# Import Service base class
from quant_pulse._core.service_abc import Service

# Import dependencies
from .abstractions import ExchangeClient, OHLCV
from ..cache import CacheManager


@dataclass
class CachedOHLCVData:
    """
    Wrapper for cached OHLCV data with metadata for incremental extension.

    Attributes:
        candles: List of OHLCV candles in chronological order
        oldest_timestamp: Timestamp of the oldest candle (milliseconds)
        newest_timestamp: Timestamp of the newest candle (milliseconds)
        fetch_time: Unix timestamp when data was fetched (seconds)
        count: Number of candles
    """
    candles: List[OHLCV]
    oldest_timestamp: int
    newest_timestamp: int
    fetch_time: float
    count: int

    @classmethod
    def from_candles(cls, candles: List[OHLCV]) -> 'CachedOHLCVData':
        """
        Create CachedOHLCVData from a list of candles.

        Args:
            candles: List of OHLCV candles (must be non-empty)

        Returns:
            CachedOHLCVData instance with extracted metadata

        Raises:
            ValueError: If candles list is empty
        """
        if not candles:
            raise ValueError("Cannot create CachedOHLCVData from empty candles list")

        return cls(
            candles=candles,
            oldest_timestamp=candles[0].timestamp,
            newest_timestamp=candles[-1].timestamp,
            fetch_time=time.time(),
            count=len(candles)
        )


class OHLCVFetcher(Service):
    """
    High-level OHLCV data fetcher with caching support.

    Combines an ExchangeClient for data retrieval with CacheManager for performance.
    Provides a unified interface for fetching candlestick data across different exchanges.
    """

    def __init__(self, config: dict, parent_logger, injected_deps: Dict[Type['Service'], 'Service'] = None):
        """
        Initialize OHLCVFetcher with cache setup.

        Args:
            config: Service configuration
            parent_logger: Parent logger for creating service-specific logger
            injected_deps: Dictionary of injected service dependencies
        """
        super().__init__(config, parent_logger, injected_deps=injected_deps)

        # Get CacheManager dependency and create scoped cache
        cache_manager = self._get_dependency(CacheManager)
        if cache_manager:
            metadata = self.get_metadata()
            self._cache = cache_manager.get_or_create_cache(metadata['name'])
            self.logger.info(f"Cache initialized for {metadata['name']}")
        else:
            self._cache = None
            self.logger.warning("CacheManager not available, caching disabled")

        # Store exchange client identifier for cache key uniqueness
        # Each exchange client instance has a unique _api_url
        exchange_client = self._get_dependency(ExchangeClient)
        if exchange_client:
            # Remove protocol to keep cache key clean (domain alone is sufficient)
            api_url = exchange_client.config['_api_url']
            self._client_id = api_url.replace('https://', '').replace('http://', '')
        else:
            self._client_id = 'unknown'

    @staticmethod
    def requires() -> List[Type[Service]]:
        """
        Declare service dependencies.

        Returns:
            List of required service types: [ExchangeClient, CacheManager]
        """
        return [ExchangeClient, CacheManager]

    def get_metadata(self):
        """Return module metadata."""
        return {
            'unique_id': '6b4697eb-2d08-4182-b1bb-b53a50172b34',
            'name': 'ohlcv_fetcher',
            'version': '0.1.0',
            'author': 'koder0x'
        }

    def _timeframe_to_seconds(self, timeframe: str) -> int:
        """
        Convert timeframe string to seconds.

        Args:
            timeframe: Time frame string (e.g., '1m', '5m', '1h', '1d')

        Returns:
            Number of seconds in the timeframe

        Raises:
            ValueError: If timeframe format is invalid
        """
        if not timeframe or len(timeframe) < 2:
            raise ValueError(f"Invalid timeframe format: '{timeframe}'")

        try:
            value = int(timeframe[:-1])
            unit = timeframe[-1].lower()
        except (ValueError, IndexError):
            raise ValueError(f"Invalid timeframe format: '{timeframe}'")

        multipliers = {
            's': 1,
            'm': 60,
            'h': 3600,
            'd': 86400,
            'w': 604800,
        }

        if unit not in multipliers:
            raise ValueError(f"Invalid timeframe unit: '{unit}'. Must be one of: {list(multipliers.keys())}")

        return value * multipliers[unit]

    def _get_ttl_for_timeframe(self, timeframe: str) -> float:
        """
        Get TTL for a specific timeframe from config.

        Lookup order:
        1. Exact match: ttl_1h for timeframe '1h'
        2. Fallback with ttl_default:
           - If numeric: use that value
           - If "closest": find mathematically closest configured TTL

        Args:
            timeframe: Time frame string (e.g., '1m', '5m', '1h')

        Returns:
            TTL in seconds

        Raises:
            ValueError: If no TTL configured for timeframe and no fallback
        """
        # Try exact match first
        exact_key = f"ttl_{timeframe}"
        if exact_key in self.config:
            return float(self.config[exact_key])

        # Check for fallback
        if 'ttl_default' not in self.config:
            raise ValueError(
                f"No TTL configured for timeframe '{timeframe}'. "
                f"Add '{exact_key}' or 'ttl_default' to config"
            )

        ttl_default = self.config['ttl_default']

        # If numeric, use directly
        if isinstance(ttl_default, (int, float)):
            self.logger.debug(
                f"No TTL for '{timeframe}', using ttl_default={ttl_default}"
            )
            return float(ttl_default)

        # If "closest", find nearest configured TTL
        if ttl_default == "closest":
            return self._find_closest_ttl(timeframe)

        raise ValueError(
            f"Invalid ttl_default value: '{ttl_default}'. "
            f"Must be numeric or 'closest'"
        )

    def _find_closest_ttl(self, timeframe: str) -> float:
        """
        Find the closest configured TTL based on timeframe duration.

        Compares the requested timeframe duration with all configured ttl_{timeframe}
        entries and returns the TTL of the closest match.

        Args:
            timeframe: Time frame string (e.g., '15m')

        Returns:
            TTL value from the closest configured timeframe

        Raises:
            ValueError: If no ttl_{timeframe} configs found
        """
        # Get target timeframe in seconds
        target_seconds = self._timeframe_to_seconds(timeframe)

        # Find all ttl_{timeframe} configs
        ttl_configs = {}
        for key, value in self.config.items():
            if key.startswith('ttl_') and key != 'ttl_default':
                tf = key[4:]  # Remove 'ttl_' prefix
                try:
                    tf_seconds = self._timeframe_to_seconds(tf)
                    ttl_configs[tf] = (tf_seconds, float(value))
                except ValueError:
                    # Skip invalid timeframe configs
                    self.logger.warning(f"Skipping invalid TTL config key: '{key}'")
                    continue

        if not ttl_configs:
            raise ValueError(
                f"Cannot use ttl_default='closest' - no ttl_{{timeframe}} configs found. "
                f"Add at least one like 'ttl_1h: 3600'"
            )

        # Find closest by absolute difference
        closest_tf = min(
            ttl_configs.keys(),
            key=lambda tf: abs(ttl_configs[tf][0] - target_seconds)
        )

        closest_ttl = ttl_configs[closest_tf][1]
        self.logger.debug(
            f"No TTL for '{timeframe}', using closest match '{closest_tf}' "
            f"with ttl={closest_ttl}"
        )

        return closest_ttl

    def _deduplicate_and_sort_candles(self, candles: List[OHLCV]) -> List[OHLCV]:
        """
        Deduplicate candles by timestamp and sort chronologically.

        Handles cases where exchange API returns duplicate timestamps or
        merge operations create overlaps.

        Args:
            candles: List of OHLCV candles (potentially with duplicates)

        Returns:
            Deduplicated and sorted list of candles

        Notes:
            - Uses timestamp as the unique key
            - If duplicate timestamps exist, keeps the last occurrence
            - Returns empty list if input is empty
        """
        if not candles:
            return []

        # Use dict to deduplicate by timestamp (keeps last occurrence)
        unique_candles = {candle.timestamp: candle for candle in candles}

        # Sort by timestamp (chronological order)
        sorted_candles = sorted(unique_candles.values(), key=lambda c: c.timestamp)

        # Log if duplicates were found
        if len(sorted_candles) < len(candles):
            duplicates_count = len(candles) - len(sorted_candles)
            self.logger.debug(f"Removed {duplicates_count} duplicate candles during merge")

        return sorted_candles

    def _detect_gaps(
        self,
        candles: List[OHLCV],
        timeframe: str,
        tolerance_multiplier: float = 1.5
    ) -> Optional[List[tuple]]:
        """
        Detect temporal gaps in OHLCV candle sequence.

        A gap is detected when the time difference between consecutive candles
        exceeds the expected timeframe duration by the tolerance multiplier.

        Args:
            candles: List of sorted OHLCV candles
            timeframe: Timeframe string (e.g., '1h', '5m')
            tolerance_multiplier: Allow gaps up to this multiple of timeframe duration
                                 (default 1.5 to account for timing variations)

        Returns:
            List of gap tuples (timestamp_before, timestamp_after, gap_duration_ms)
            or None if no gaps detected

        Notes:
            - Candles must be sorted by timestamp
            - Tolerance allows for minor timing variations and market conditions
            - Large gaps may indicate market halts, exchange issues, or cache corruption
        """
        if len(candles) < 2:
            return None

        # Calculate expected timeframe duration
        timeframe_seconds = self._timeframe_to_seconds(timeframe)
        timeframe_ms = timeframe_seconds * 1000
        max_allowed_gap = timeframe_ms * tolerance_multiplier

        gaps = []

        for i in range(len(candles) - 1):
            current_candle = candles[i]
            next_candle = candles[i + 1]

            gap_duration = next_candle.timestamp - current_candle.timestamp

            if gap_duration > max_allowed_gap:
                gaps.append((
                    current_candle.timestamp,
                    next_candle.timestamp,
                    gap_duration
                ))

        return gaps if gaps else None

    def _check_and_extend_forward(
        self,
        cached_data: CachedOHLCVData,
        symbol: str,
        timeframe: str,
        cache_key: str,
        exchange_client: ExchangeClient,
        disable_retries: bool
    ) -> CachedOHLCVData:
        """
        Check if cached data is stale and extend forward with newer candles if needed.

        Args:
            cached_data: Current cached OHLCV data
            symbol: Trading pair symbol
            timeframe: Timeframe string
            cache_key: Cache key for updating
            exchange_client: Exchange client for fetching data
            disable_retries: Whether to disable retries

        Returns:
            Updated CachedOHLCVData (or original if not stale)
        """
        # Calculate timeframe duration in milliseconds
        timeframe_seconds = self._timeframe_to_seconds(timeframe)
        timeframe_ms = timeframe_seconds * 1000

        # Check staleness: if newest candle is older than 2x timeframe duration, consider stale
        current_time_ms = int(time.time() * 1000)
        time_since_newest = current_time_ms - cached_data.newest_timestamp
        staleness_threshold = timeframe_ms * 2

        if time_since_newest < staleness_threshold:
            # Data is fresh enough
            return cached_data

        # Data is stale - fetch newer candles
        expected_new_candles = max(10, int(time_since_newest / timeframe_ms))
        self.logger.debug(
            f"Cached data for {cache_key} is stale (newest: {cached_data.newest_timestamp}, "
            f"now: {current_time_ms}). Extending forward, expecting ~{expected_new_candles} new candles"
        )

        # Fetch recent candles (will include some we already have)
        recent_candles = exchange_client.retrieve_ohlcv(
            symbol=symbol,
            timeframe=timeframe,
            limit=expected_new_candles + 50,  # Fetch extra to ensure we get new ones
            since=None,
            disable_retries=disable_retries
        )

        # Filter to only candles newer than our cached data
        newer_candles = [c for c in recent_candles if c.timestamp > cached_data.newest_timestamp]

        if newer_candles:
            # Merge: cached candles + newer candles
            merged_candles = cached_data.candles + newer_candles

            # Deduplicate and sort to ensure data integrity
            merged_candles = self._deduplicate_and_sort_candles(merged_candles)

            # Detect gaps in merged data
            gaps = self._detect_gaps(merged_candles, timeframe)
            if gaps:
                self.logger.warning(
                    f"Detected {len(gaps)} gap(s) in forward-extended data for {cache_key}. "
                    f"First gap: {gaps[0][2]/1000:.1f}s between timestamps {gaps[0][0]} and {gaps[0][1]}"
                )
                # If multiple gaps or very large gap, invalidate cache
                timeframe_ms = self._timeframe_to_seconds(timeframe) * 1000
                critical_gap_threshold = timeframe_ms * 5  # 5x timeframe is critical
                if len(gaps) > 3 or any(gap[2] > critical_gap_threshold for gap in gaps):
                    self.logger.error(
                        f"Critical gaps detected in {cache_key}, invalidating cache"
                    )
                    if self._cache:
                        self._cache.delete(cache_key)
                    return cached_data  # Return original unextended data

            # Update cache with extended data
            if self._cache:
                ttl_sec = self._get_ttl_for_timeframe(timeframe)
                extended_data = CachedOHLCVData.from_candles(merged_candles)
                self._cache.set(cache_key, extended_data, ttl_sec=ttl_sec)
                self.logger.debug(
                    f"Extended cache forward: added {len(newer_candles)} newer candles, "
                    f"total now {extended_data.count}"
                )
                return extended_data
        else:
            self.logger.debug(f"No newer candles available for {cache_key}")

        return cached_data

    def retrieve_ohlcv(
        self,
        symbol: str,
        timeframe: str,
        limit: int = 500,
        since: Optional[int] = None,
        disable_retries: bool = False
    ) -> List[OHLCV]:
        """
        Retrieve OHLCV candles with incremental caching.

        Uses canonical cache keys (without limit) for recent data, enabling
        intelligent slicing and backward extension when more historical data is needed.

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
            ExchangeError: If data retrieval fails
        """
        # Build canonical cache key with client_id to prevent collisions
        # between different exchange client instances (e.g., spot vs futures)
        if since is None:
            cache_key = f"{self._client_id}:{symbol}:{timeframe}:recent"
        else:
            # For historical range queries, use traditional caching
            cache_key = f"{self._client_id}:{symbol}:{timeframe}:{limit}:{since}"

        exchange_client = self._get_dependency(ExchangeClient)
        if not exchange_client:
            raise RuntimeError("ExchangeClient dependency not available")

        # Try cache if available
        cached_ohlcv: Optional[CachedOHLCVData] = None
        if self._cache:
            cached_ohlcv = self._cache.get(cache_key)

        # Case 1: Cache hit with sufficient data
        if cached_ohlcv is not None and cached_ohlcv.count >= limit:
            # Check for staleness and extend forward if needed (only for recent data)
            if since is None:
                cached_ohlcv = self._check_and_extend_forward(
                    cached_data=cached_ohlcv,
                    symbol=symbol,
                    timeframe=timeframe,
                    cache_key=cache_key,
                    exchange_client=exchange_client,
                    disable_retries=disable_retries
                )

            # Slice the most recent 'limit' candles
            result = cached_ohlcv.candles[-limit:]
            self.logger.debug(
                f"Cache hit for {cache_key}, sliced {cached_ohlcv.count} -> {limit} candles"
            )
            return result

        # Case 2: Cache hit but insufficient data - extend backward
        if cached_ohlcv is not None and cached_ohlcv.count < limit:
            # First, check for staleness and extend forward if needed (only for recent data)
            if since is None:
                cached_ohlcv = self._check_and_extend_forward(
                    cached_data=cached_ohlcv,
                    symbol=symbol,
                    timeframe=timeframe,
                    cache_key=cache_key,
                    exchange_client=exchange_client,
                    disable_retries=disable_retries
                )

                # After forward extension, check if we now have enough data
                if cached_ohlcv.count >= limit:
                    result = cached_ohlcv.candles[-limit:]
                    self.logger.debug(
                        f"After forward extension, now have sufficient data: {cached_ohlcv.count} candles"
                    )
                    return result

            # Check extension threshold - avoid inefficient extensions
            extension_ratio = limit / cached_ohlcv.count
            extension_threshold = 3.0  # Re-fetch if requesting >3x cached data

            if extension_ratio > extension_threshold:
                self.logger.info(
                    f"Extension ratio {extension_ratio:.1f}x exceeds threshold {extension_threshold}x "
                    f"for {cache_key}. Invalidating cache and re-fetching {limit} candles fresh."
                )
                if self._cache:
                    self._cache.delete(cache_key)
                # Set to None to fall through to Case 3 (fresh fetch)
                cached_ohlcv = None

        # Only continue with backward extension if we still have cached data
        if cached_ohlcv is not None and cached_ohlcv.count < limit:
            # Still need more data - extend backward
            additional_needed = limit - cached_ohlcv.count
            self.logger.debug(
                f"Cache hit for {cache_key}, but need {additional_needed} more candles. "
                f"Extending backward from timestamp {cached_ohlcv.oldest_timestamp}"
            )

            # Fetch older candles before the oldest cached candle
            # Note: We fetch slightly more to account for potential gaps/overlaps
            fetch_limit = additional_needed + 10
            older_candles = exchange_client.retrieve_ohlcv(
                symbol=symbol,
                timeframe=timeframe,
                limit=fetch_limit,
                since=None,  # Get recent candles, we'll filter by timestamp
                disable_retries=disable_retries
            )

            # Filter to only candles older than our cached data
            older_candles = [c for c in older_candles if c.timestamp < cached_ohlcv.oldest_timestamp]

            if older_candles:
                # Merge: older candles + cached candles
                merged_candles = older_candles + cached_ohlcv.candles

                # Deduplicate and sort to ensure data integrity
                merged_candles = self._deduplicate_and_sort_candles(merged_candles)

                # Detect gaps in merged data
                gaps = self._detect_gaps(merged_candles, timeframe)
                if gaps:
                    self.logger.warning(
                        f"Detected {len(gaps)} gap(s) in backward-extended data for {cache_key}. "
                        f"First gap: {gaps[0][2]/1000:.1f}s between timestamps {gaps[0][0]} and {gaps[0][1]}"
                    )
                    # If multiple gaps or very large gap, invalidate cache and re-fetch
                    timeframe_ms = self._timeframe_to_seconds(timeframe) * 1000
                    critical_gap_threshold = timeframe_ms * 5  # 5x timeframe is critical
                    if len(gaps) > 3 or any(gap[2] > critical_gap_threshold for gap in gaps):
                        self.logger.error(
                            f"Critical gaps detected in {cache_key}, invalidating cache and re-fetching"
                        )
                        if self._cache:
                            self._cache.delete(cache_key)
                        # Fall through to Case 3 (cache miss) by returning early
                        # This will trigger a fresh fetch below
                        cached_ohlcv = None
                    else:
                        # Minor gaps - log but continue
                        pass

                # Only update cache and return if no critical gaps
                if cached_ohlcv is not None:
                    # Update cache with extended data
                    if self._cache:
                        ttl_sec = self._get_ttl_for_timeframe(timeframe)
                        extended_data = CachedOHLCVData.from_candles(merged_candles)
                        self._cache.set(cache_key, extended_data, ttl_sec=ttl_sec)
                        self.logger.debug(
                            f"Extended cache backward: added {len(older_candles)} older candles, "
                            f"total now {extended_data.count}"
                        )

                    # Return the requested limit from merged data
                    return merged_candles[-limit:]
            else:
                # No older candles available, return what we have
                self.logger.warning(
                    f"Could not fetch older candles for {cache_key}, "
                    f"returning {cached_ohlcv.count} available candles"
                )
                return cached_ohlcv.candles

        # Case 3: Cache miss - fetch from exchange
        self.logger.debug(f"Cache miss for {cache_key}, fetching {limit} candles from exchange")
        ohlcv_data = exchange_client.retrieve_ohlcv(
            symbol=symbol,
            timeframe=timeframe,
            limit=limit,
            since=since,
            disable_retries=disable_retries
        )

        # Store in cache with metadata (only for recent data queries)
        if self._cache and since is None and ohlcv_data:
            ttl_sec = self._get_ttl_for_timeframe(timeframe)
            cached_data = CachedOHLCVData.from_candles(ohlcv_data)
            self._cache.set(cache_key, cached_data, ttl_sec=ttl_sec)
            self.logger.debug(
                f"Cached {len(ohlcv_data)} candles for {cache_key} with TTL={ttl_sec}s"
            )

        return ohlcv_data

