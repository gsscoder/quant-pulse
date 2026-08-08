import sys
import time
import threading
import logging
from typing import Any, Callable, Optional, Dict, List, Tuple, Type
from dataclasses import dataclass, field
from collections import OrderedDict
from enum import Enum

# Import Service base class
from quant_pulse._core.service_abc import Service

# ============================================================================
# Core Data Structures
# ============================================================================

@dataclass(slots=True)
class CacheEntry:
    """Individual cache entry with metadata."""
    value: Any
    expiry_unix_sec : float
    size_bytes: int
    access_count: int = 0
    created_at_sec: float = field(default_factory=time.time)


@dataclass(slots=True)
class CacheStats:
    """Statistics for monitoring and observability."""
    hits: int = 0
    misses: int = 0
    evictions: int = 0
    evictions_memory: int = 0
    evictions_ttl: int = 0
    sets: int = 0
    compute_operations: int = 0
    compute_timeouts: int = 0
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization."""
        total_ops = self.hits + self.misses
        hit_ratio = (self.hits / total_ops) if total_ops > 0 else 0.0
        
        return {
            'hits': self.hits,
            'misses': self.misses,
            'hit_ratio': round(hit_ratio, 4),
            'evictions': self.evictions,
            'evictions_memory': self.evictions_memory,
            'evictions_ttl': self.evictions_ttl,
            'sets': self.sets,
            'compute_operations': self.compute_operations,
            'compute_timeouts': self.compute_timeouts,
        }


class EvictionReason(Enum):
    """Why an entry was evicted."""
    TTL_EXPIRED = "ttl_expired"
    MEMORY_PRESSURE = "memory_pressure"
    EXPLICIT_CLEAR = "explicit_clear"
    OVERWRITE = "overwrite"


# ============================================================================
# Memory Estimation
# ============================================================================

def estimate_memory_recursive(obj: Any, seen: Optional[set] = None) -> int:
    """
    Estimate memory usage of an object recursively.
    
    Handles common financial data types:
    - Primitives (int, float, str, bytes)
    - Collections (list, dict, tuple, set)
    - pandas DataFrames (if available)
    - numpy arrays (if available)
    
    :param seen: Set of object IDs already counted (prevents infinite recursion)
    :return: Estimated size in bytes
    """
    if seen is None:
        seen = set()
    
    obj_id = id(obj)
    if obj_id in seen:
        return 0
    
    seen.add(obj_id)
    size = sys.getsizeof(obj)
    
    # Handle pandas DataFrames
    try:
        import pandas as pd
        if isinstance(obj, pd.DataFrame):
            return int(obj.memory_usage(deep=True).sum())
    except (ImportError, AttributeError, TypeError):
        pass
    
    # Handle numpy arrays
    if hasattr(obj, 'nbytes'):
        try:
            return int(obj.nbytes)
        except (AttributeError, TypeError):
            pass
    
    # Recursively estimate collections
    if isinstance(obj, dict):
        size += sum(estimate_memory_recursive(k, seen) + estimate_memory_recursive(v, seen) 
                    for k, v in obj.items())
    elif isinstance(obj, (list, tuple, set)):
        size += sum(estimate_memory_recursive(item, seen) for item in obj)
    
    return size


# ============================================================================
# ScopedCache - Core Cache Implementation
# ============================================================================

class ScopedCache:
    """
    Production-grade plugin-scoped cache with memory limits and TTL support.
    
    Features:
    - Per-item TTL with lazy expiration
    - LRU eviction under memory pressure
    - Thread-safe with lock striping for compute operations
    - Accurate memory tracking
    - Comprehensive statistics
    
    Thread-safety model:
    - Single cache lock for all mutations (get/set/delete)
    - Striped locks for expensive compute operations
    - Stats updated atomically within cache lock
    """
    
    def __init__(
        self,
        namespace: str,
        max_size_items: int = 10_000,
        max_size_bytes: Optional[int] = None,
        lock_stripe_count: int = 128,
        cleanup_interval_sec: float = 60.0,
    ):
        """
        :param namespace: Unique identifier for this cache (e.g., "portfolio_plugin")
        :param max_size_items: Maximum number of items (hard limit)
        :param max_size_bytes: Maximum memory in bytes (soft limit with LRU eviction)
        :param lock_stripe_count: Number of compute locks for concurrency
        :param cleanup_interval_sec: How often to run background expiry cleanup
        """
        if not namespace or not isinstance(namespace, str):
            raise ValueError("namespace must be a non-empty string")

        self._namespace = namespace
        self._max_size_items = max_size_items
        self._max_size_bytes = max_size_bytes
        
        # Core storage: OrderedDict for LRU behavior
        self._data: OrderedDict[str, CacheEntry] = OrderedDict()
        self._current_size_bytes = 0
        
        # Thread safety
        self._cache_lock = threading.RLock()  # Protects _data and _current_size_bytes
        self._lock_stripes = [threading.RLock() for _ in range(lock_stripe_count)]
        self._lock_stripe_count = lock_stripe_count
        
        # Statistics and monitoring
        self._stats = CacheStats()
        self._logger = logging.getLogger(f"cache.{namespace}")
        
        # Background cleanup
        self._cleanup_interval_sec = cleanup_interval_sec
        self._cleanup_thread: Optional[threading.Thread] = None
        self._stop_cleanup = threading.Event()
        self._start_cleanup_thread()
    
    # ------------------------------------------------------------------------
    # Core Operations
    # ------------------------------------------------------------------------
    
    def get(self, key: str) -> Optional[Any]:
        """
        Retrieve value from cache.
        
        :return: Cached value or None if not found/expired
        """
        with self._cache_lock:
            entry = self._data.get(key)
            
            if entry is None:
                self._stats.misses += 1
                return None
            
            # Check expiration
            if self._is_expired(entry):
                self._evict_entry(key, entry, EvictionReason.TTL_EXPIRED)
                self._stats.misses += 1
                return None
            
            # Update LRU order and stats
            self._data.move_to_end(key)
            entry.access_count += 1
            self._stats.hits += 1
            
            return entry.value
    
    def set(
        self,
        key: str,
        value: Any,
        ttl_sec: float,
    ) -> bool:
        """
        Store value in cache with explicit TTL.

        :param ttl_sec: Time-to-live in seconds (required, must be positive)
        :return: True if stored successfully, False if rejected
        """
        if ttl_sec <= 0:
            raise ValueError("ttl_sec must be positive")
        
        # Estimate memory before acquiring lock
        size_bytes = estimate_memory_recursive(value)
        expiry_unix_sec  = time.time() + ttl_sec
        
        with self._cache_lock:
            # Check if we're overwriting existing entry
            existing_entry = self._data.get(key)
            if existing_entry:
                self._evict_entry(key, existing_entry, EvictionReason.OVERWRITE)
            
            # Enforce hard item limit
            if len(self._data) >= self._max_size_items and key not in self._data:
                self._evict_lru(EvictionReason.MEMORY_PRESSURE)
            
            # Enforce memory limit with LRU eviction
            if self._max_size_bytes:
                while (self._current_size_bytes + size_bytes > self._max_size_bytes 
                       and len(self._data) > 0):
                    evicted = self._evict_lru(EvictionReason.MEMORY_PRESSURE)
                    if not evicted:
                        # Can't make room
                        self._logger.warning(
                            f"Cannot cache key='{key}' size={size_bytes}B: "
                            f"would exceed memory limit {self._max_size_bytes}B"
                        )
                        return False
            
            # Store new entry
            new_entry = CacheEntry(
                value=value,
                expiry_unix_sec =expiry_unix_sec ,
                size_bytes=size_bytes,
            )
            
            self._data[key] = new_entry
            self._data.move_to_end(key)  # Mark as most recently used
            self._current_size_bytes += size_bytes
            self._stats.sets += 1
            
            return True
    
    def delete(self, key: str) -> bool:
        """
        Explicitly remove a key from cache.
        
        :return: True if key existed and was deleted
        """
        with self._cache_lock:
            entry = self._data.get(key)
            if entry:
                self._evict_entry(key, entry, EvictionReason.EXPLICIT_CLEAR)
                return True
            return False
    
    def get_or_compute(
        self,
        key: str,
        compute_func: Callable[[], Any],
        ttl_sec: float,
        compute_timeout_sec: float = 30.0,
    ) -> Any:
        """
        Get value from cache or compute it if missing.

        Uses lock striping to prevent thundering herd while allowing
        concurrent computations for different keys.

        :param compute_func: Function to compute value if not cached
        :param ttl_sec: Time-to-live in seconds (required, must be positive)
        :param compute_timeout_sec: Max time to wait for compute lock
        :return: Cached or computed value
        :raises TimeoutError: If unable to acquire compute lock
        """
        # Fast path: check cache without compute lock
        value = self.get(key)
        if value is not None:
            return value
        
        # Slow path: acquire stripe lock and compute
        stripe_idx = hash(key) % self._lock_stripe_count
        compute_lock = self._lock_stripes[stripe_idx]
        
        acquired = compute_lock.acquire(timeout=compute_timeout_sec)
        if not acquired:
            with self._cache_lock:
                self._stats.compute_timeouts += 1
            raise TimeoutError(
                f"Could not acquire compute lock for key='{key}' "
                f"within {compute_timeout_sec}s"
            )
        
        try:
            # Double-check cache after acquiring lock
            value = self.get(key)
            if value is not None:
                return value
            
            # Compute new value
            start_time_sec = time.time()
            value = compute_func()
            compute_duration_sec = time.time() - start_time_sec
            
            with self._cache_lock:
                self._stats.compute_operations += 1
            
            # Cache the computed value
            success = self.set(key, value, ttl_sec)
            if not success:
                self._logger.warning(
                    f"Computed value for key='{key}' (took {compute_duration_sec:.2f}s) "
                    f"but failed to cache it"
                )
            
            return value
            
        finally:
            compute_lock.release()
    
    def clear(self) -> int:
        """
        Clear all entries from this cache.
        
        :return: Number of entries cleared
        """
        with self._cache_lock:
            count = len(self._data)
            
            for key in list(self._data.keys()):
                entry = self._data[key]
                self._evict_entry(key, entry, EvictionReason.EXPLICIT_CLEAR)
            
            return count
    
    # ------------------------------------------------------------------------
    # Statistics and Monitoring
    # ------------------------------------------------------------------------
    
    def get_stats(self) -> Dict[str, Any]:
        """Get comprehensive cache statistics."""
        with self._cache_lock:
            return {
                'namespace': self._namespace,
                **self._stats.to_dict(),
                'current_items': len(self._data),
                'current_bytes': self._current_size_bytes,
                'max_items': self._max_size_items,
                'max_bytes': self._max_size_bytes,
                'utilization_items': round(len(self._data) / self._max_size_items, 4),
                'utilization_bytes': (
                    round(self._current_size_bytes / self._max_size_bytes, 4)
                    if self._max_size_bytes else None
                ),
            }
    
    def get_keys(self) -> List[str]:
        """Get list of all cached keys (for debugging/admin)."""
        with self._cache_lock:
            return list(self._data.keys())
    
    def reset_stats(self):
        """Reset statistics counters (useful for testing/monitoring windows)."""
        with self._cache_lock:
            self._stats = CacheStats()
    
    # ------------------------------------------------------------------------
    # Internal Helpers
    # ------------------------------------------------------------------------
    
    def _is_expired(self, entry: CacheEntry) -> bool:
        """Check if entry has expired."""
        return time.time() >= entry.expiry_unix_sec 
    
    def _evict_entry(self, key: str, entry: CacheEntry, reason: EvictionReason):
        """
        Remove entry and update bookkeeping.
        
        Must be called within _cache_lock.
        """
        del self._data[key]
        self._current_size_bytes -= entry.size_bytes
        self._stats.evictions += 1
        
        if reason == EvictionReason.TTL_EXPIRED:
            self._stats.evictions_ttl += 1
        elif reason == EvictionReason.MEMORY_PRESSURE:
            self._stats.evictions_memory += 1
    
    def _evict_lru(self, reason: EvictionReason) -> bool:
        """
        Evict least-recently-used entry.
        
        Must be called within _cache_lock.
        :return: True if evicted, False if cache was empty
        """
        if not self._data:
            return False
        
        # OrderedDict maintains insertion order; first item is LRU
        lru_key, lru_entry = self._data.popitem(last=False)
        self._current_size_bytes -= lru_entry.size_bytes
        self._stats.evictions += 1
        
        if reason == EvictionReason.MEMORY_PRESSURE:
            self._stats.evictions_memory += 1
        
        return True

    def _cleanup_expired(self):
        """
        Background task to proactively remove expired entries.
        
        This prevents expired entries from accumulating and consuming
        memory until they're accessed.
        """
        with self._cache_lock:
            current_time_sec = time.time()
            expired_items = [
                (key, entry) for key, entry in self._data.items()
                if entry.expiry_unix_sec  <= current_time_sec
            ]
            
            for key, entry in expired_items:
                self._evict_entry(key, entry, EvictionReason.TTL_EXPIRED)
            
            if expired_items:
                self._logger.debug(f"Cleaned up {len(expired_items)} expired entries")

    def _cleanup_loop(self):
        """Background thread function for periodic cleanup."""
        while not self._stop_cleanup.wait(timeout=self._cleanup_interval_sec):
            try:
                self._cleanup_expired()
            except Exception as e:
                self._logger.error(f"Error in cleanup loop: {e}", exc_info=True)
    
    def _start_cleanup_thread(self):
        """Start background cleanup thread."""
        if self._cleanup_thread is None or not self._cleanup_thread.is_alive():
            self._cleanup_thread = threading.Thread(
                target=self._cleanup_loop,
                name=f"cache-cleanup-{self._namespace}",
                daemon=True,
            )
            self._cleanup_thread.start()
    
    def shutdown(self):
        """
        Gracefully shutdown cache and cleanup thread.
        
        Call this when destroying the cache to prevent thread leaks.
        """
        self._stop_cleanup.set()
        if self._cleanup_thread and self._cleanup_thread.is_alive():
            self._cleanup_thread.join(timeout=5.0)
        self.clear()

# ============================================================================
# CacheManager - Global Coordination Service
# ============================================================================

class CacheManager(Service):
    """
    Service for managing multiple scoped caches with resource limits.

    Responsibilities:
    - Cache lifecycle (creation, retrieval, destruction)
    - Resource enforcement
    - Aggregate statistics
    - Health monitoring

    Thread-safety: Uses double-checked locking pattern for cache creation.
    """

    def __init__(self, config: dict, parent_logger: logging.Logger, injected_deps: Dict[Type['Service'], 'Service'] = None):
        """
        Initialize CacheManager service.

        Args:
            config: Configuration dictionary with cache settings
            parent_logger: Parent logger for creating service-specific logger
            injected_deps: Dictionary of injected service dependencies

        Configuration parameters:
        - max_items: Default item limit per cache (default: 10000)
        - max_bytes: Default memory limit per cache in bytes (default: 104857600 = 100MB)
        """
        super().__init__(config, parent_logger, injected_deps=injected_deps)

        # Extract configuration with defaults
        default_max_items = config.get('max_items', 10_000)
        default_max_bytes = config.get('max_bytes', 100 * 1024 * 1024)

        self._default_config = {
            'max_size_items': default_max_items,
            'max_size_bytes': default_max_bytes,
        }

        self._caches: Dict[str, ScopedCache] = {}
        self._creation_lock = threading.RLock()

    def get_metadata(self):
        """Return module metadata."""
        return {
            'unique_id': '2921d725-3cd4-4ea5-bc57-453b30ebe02b',
            'name': 'cache_manager',
            'version': '0.1.0',
            'author': 'koder0x'
        }
    
    def get_or_create_cache(
        self,
        namespace: str,
        **overrides,
    ) -> ScopedCache:
        """
        Get existing cache or create new one with optional config overrides.

        Thread-safe with double-checked locking pattern.

        :param namespace: Unique identifier for the cache
        :param overrides: Optional config overrides (max_size_items, max_size_bytes, etc.)
        :return: ScopedCache instance
        :raises ValueError: If namespace is invalid
        """
        if not namespace or not isinstance(namespace, str):
            raise ValueError("namespace must be a non-empty string")

        # Fast path: cache exists (no lock needed - dict reads are atomic)
        cache = self._caches.get(namespace)
        if cache is not None:
            return cache

        # Slow path: create new cache with lock
        with self._creation_lock:
            # Double-check after acquiring lock
            cache = self._caches.get(namespace)
            if cache is not None:
                return cache

            # Merge config
            config = self._default_config.copy()
            config.update(overrides)

            # Create new cache
            cache = ScopedCache(namespace=namespace, **config)
            self._caches[namespace] = cache

            self.logger.info(
                f"Created cache for namespace='{namespace}' "
                f"(total caches: {len(self._caches)})"
            )

            return cache
    
    def get_cache(self, namespace: str) -> Optional[ScopedCache]:
        """
        Get existing cache without creating it.
        
        :return: Cache if exists, None otherwise
        """
        return self._caches.get(namespace)
    
    def delete_cache(self, namespace: str) -> bool:
        """
        Delete a cache and free resources.

        :return: True if cache existed and was deleted
        """
        with self._creation_lock:
            cache = self._caches.pop(namespace, None)
            if cache:
                cache.shutdown()
                self.logger.info(f"Deleted cache for namespace='{namespace}'")
                return True
            return False
    
    def list_namespaces(self) -> List[str]:
        """Get list of all registered cache namespaces."""
        with self._creation_lock:
            return list(self._caches.keys())
    
    def get_global_stats(self) -> Dict[str, Any]:
        """
        Aggregate statistics across all caches.

        Useful for monitoring overall system health.
        """
        with self._creation_lock:
            total_hits = 0
            total_misses = 0
            total_items = 0
            total_bytes = 0
            total_evictions = 0

            cache_stats = {}

            for namespace, cache in self._caches.items():
                stats = cache.get_stats()
                cache_stats[namespace] = stats

                total_hits += stats['hits']
                total_misses += stats['misses']
                total_items += stats['current_items']
                total_bytes += stats['current_bytes']
                total_evictions += stats['evictions']

            total_ops = total_hits + total_misses
            global_hit_ratio = (total_hits / total_ops) if total_ops > 0 else 0.0

            return {
                'total_caches': len(self._caches),
                'total_hits': total_hits,
                'total_misses': total_misses,
                'global_hit_ratio': round(global_hit_ratio, 4),
                'total_items': total_items,
                'total_bytes': total_bytes,
                'total_evictions': total_evictions,
                'caches': cache_stats,
            }
    
    def clear_all(self) -> Dict[str, int]:
        """
        Clear all caches (useful for testing or emergency situations).
        
        :return: Map of namespace -> count of cleared items
        """
        with self._creation_lock:
            results = {}
            for namespace, cache in self._caches.items():
                count = cache.clear()
                results[namespace] = count
            return results
    
    def shutdown(self) -> None:
        """
        Gracefully shutdown all caches.

        Called during service shutdown to clean up resources.
        """
        with self._creation_lock:
            for cache in self._caches.values():
                cache.shutdown()
            self._caches.clear()
        super().shutdown()
