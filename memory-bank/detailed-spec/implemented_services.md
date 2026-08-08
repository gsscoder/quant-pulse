# Implemented Services

Quick reference for all Service-derived types in the codebase.

## Service Hierarchy
```
Service (ABC)
├── CacheManager
├── ExchangeClient (ABC)
│   ├── BinanceClient
│   └── HyperliquidClient
└── OHLCVFetcher
```

## Abstract Services

### ExchangeClient
**Path**: `src/quant_pulse/services/exchange/abstractions.py`
**Purpose**: Base class for exchange API clients (data retrieval, rate limiting, retries)

**Config**:
- `_api_url` (required): API endpoint URL (system field, stripped before passing to service)
- `timeout_sec`: Request timeout in seconds (default: 30.0)
- `max_retries`: Retry attempts (default: 3)
- `retry_delay`: Delay between retries in seconds (default: 1.0)
- `rate_limit_per_second`: Optional rate limit (default: None)

**Key Methods**:
- `retrieve_ohlcv(symbol, timeframe, limit, since, disable_retries)`: Fetch OHLCV with retries
- `_retrieve_ohlcv_impl(symbol, timeframe, limit, since)`: Subclass implementation (abstract)
- `get_exchange_name()`: Return exchange name (abstract)

**Design Notes**:
- Implements retry logic, rate limiting, parameter validation
- Subclasses only implement `_retrieve_ohlcv_impl()` for exchange-specific API calls

**Dependencies**: None

## Concrete Services

### CacheManager
**Path**: `src/quant_pulse/services/cache.py`
**Purpose**: Manages multiple scoped caches with TTL and memory limits

**Config**:
- `max_items`: Default item limit per cache (default: 10000)
- `max_bytes`: Default memory limit per cache in bytes (default: 104857600 = 100MB)

**Key Methods**:
- `get_or_create_cache(namespace, **overrides)`: Get/create cache by namespace
- `get_cache(namespace)`: Retrieve existing cache without creating it
- `delete_cache(namespace)`: Delete a cache and free resources
- `list_namespaces()`: List all registered cache namespaces
- `get_global_stats()`: Aggregate stats across all caches (hits/misses/hit ratio/items/bytes/evictions + per-namespace breakdown)
- `clear_all()`: Clear every cache (namespace -> cleared item count)

**Design Notes**:
- Returns `ScopedCache` instances with LRU eviction, TTL support
- Thread-safe with double-checked locking
- Memory tracking via `estimate_memory_recursive()`

**Dependencies**: None

### BinanceClient
**Path**: `src/quant_pulse/services/exchange/binance_client.py`
**Extends**: `ExchangeClient`
**Purpose**: Binance exchange client (spot, USDT-margined futures, coin-margined futures)

**Config**:
- Inherits ExchangeClient config
- `_api_url`: API endpoint - use `https://api.binance.com` (spot), `https://testnet.binance.vision` (spot testnet), `https://fapi.binance.com` (USDT-M futures), `https://testnet.binancefuture.com` (USDT-M futures testnet), or `https://dapi.binance.com` (coin-M futures)
- `klines_path` (required): API path for the klines endpoint, must match `_api_url`'s market (`/api/v3/klines` for spot, `/fapi/v1/klines` for USDT-M, `/dapi/v1/klines` for coin-M)

**Supported Timeframes**: `1m`, `3m`, `5m`, `15m`, `30m`, `1h`, `2h`, `4h`, `6h`, `8h`, `12h`, `1d`, `3d`, `1w`, `1M`

**Design Notes**:
- Normalizes symbols: strips a `namespace:` prefix (e.g. `spot:ETH/USDT` -> `ETH/USDT`) and removes the `/` separator, then uppercases (`ETHUSDT`)
- Max 1000 candles per request (enforced, excess is clamped with a warning)
- Returns validated OHLCV objects

**Dependencies**: None

### HyperliquidClient
**Path**: `src/quant_pulse/services/exchange/hyperliquid_client.py`
**Extends**: `ExchangeClient`
**Purpose**: Hyperliquid DEX client (perpetuals and spot)

**Config**:
- Inherits ExchangeClient config

**Supported Timeframes**: `1m`, `5m`, `15m`, `1h`, `4h`, `1d`

**Design Notes**:
- Uses Hyperliquid Python SDK (`hyperliquid.info.Info`), constructed with `skip_ws=True`
- `Info()` is passed an explicit empty `spot_meta` stub (`{'universe': [], 'tokens': []}`) to skip its eager live spot-metadata fetch, which is broken against the response shape of `hyperliquid-python-sdk==0.20.1`; safe because this client only ever calls `candles_snapshot()`, never the spot asset name/index mapping that fetch would build
- Max ~500 candles per request (enforced, excess is clamped with a warning)
- Symbols are passed through as-is (no normalization) - caller is responsible for correct format (`'BTC'` for perps, `'PURR/USDC'` / `'@107'` for spot)

**Dependencies**: None

### OHLCVFetcher
**Path**: `src/quant_pulse/services/exchange/data_providers.py`
**Purpose**: High-level OHLCV retrieval with incremental caching (combines ExchangeClient + CacheManager)

**Config**:
- `ttl_{timeframe}`: TTL in seconds for specific timeframe (e.g., `ttl_1h: 3600`)
- `ttl_default`: Fallback TTL (numeric or `"closest"` for nearest match)

**Key Methods**:
- `retrieve_ohlcv(symbol, timeframe, limit, since, disable_retries)`: Cached OHLCV fetch with intelligent extension

**Instance Binding**:
- Each OHLCVFetcher instance is bound to exactly one `ExchangeClient` and one `CacheManager` via `_using`
- Cache keys are prefixed with a `_client_id` derived from the bound ExchangeClient's `_api_url` (protocol stripped, e.g. `api.binance.com`), so distinct client instances (spot vs futures, mainnet vs testnet) never collide even when sharing one CacheManager

**TTL Resolution**:
1. Exact match: `ttl_1h` for timeframe `1h`
2. Fallback numeric: Use `ttl_default` value
3. Fallback `"closest"`: Find nearest configured TTL by duration

**Caching Strategy**:
- **Canonical cache keys**: For recent data (`since=None`), cache key omits `limit` parameter
  - Format: `{client_id}:{symbol}:{timeframe}:recent`, e.g. `api.binance.com:BTC/USDT:1h:recent`
  - Enables data reuse across different limit requests (e.g., limit=12 and limit=26 share cache)
  - Historical queries (`since` given) use `{client_id}:{symbol}:{timeframe}:{limit}:{since}` instead
- **Bidirectional extension**:
  - **Backward**: When requesting more candles than cached, fetches older historical data incrementally
  - **Forward**: When cached data becomes stale (>2x timeframe duration), appends newer candles
- **Data integrity**:
  - Timestamp-based deduplication during merges
  - Gap detection with configurable tolerance (1.5x timeframe)
  - Critical gap invalidation (>3 gaps or gap >5x timeframe) triggers cache refresh
- **Extension threshold**: Re-fetches instead of extending when ratio >3x (e.g., 10 cached, 500 requested)

**Design Notes**:
- Cache stores `CachedOHLCVData` (candles + metadata: oldest/newest timestamps, fetch time, count)
- TTL varies by timeframe (shorter TTL for smaller timeframes)
- Staleness threshold: 2x timeframe duration
- Historical queries (`since` parameter) use traditional parameter-specific caching

**Dependencies**: `[ExchangeClient, CacheManager]`

## Data Types

### OHLCV (dataclass, frozen)
**Path**: `src/quant_pulse/services/exchange/abstractions.py`

Fields:
- `timestamp: int` - Unix timestamp in milliseconds
- `open: float`
- `high: float`
- `low: float`
- `close: float`
- `volume: float`
- `symbol: str`

Validation (on init):
- Timestamp > 0
- All prices/volume >= 0
- High >= Low
- High >= max(Open, Close)
- Low <= min(Open, Close)

### CachedOHLCVData (dataclass)
**Path**: `src/quant_pulse/services/exchange/data_providers.py`

Fields:
- `candles: List[OHLCV]` - List of OHLCV candles in chronological order
- `oldest_timestamp: int` - Timestamp of the oldest candle (milliseconds)
- `newest_timestamp: int` - Timestamp of the newest candle (milliseconds)
- `fetch_time: float` - Unix timestamp when data was fetched (seconds)
- `count: int` - Number of candles

Class Methods:
- `from_candles(candles: List[OHLCV])`: Create instance from candle list with auto-extracted metadata

Purpose:
- Wrapper for cached OHLCV data with metadata for incremental extension
- Enables intelligent cache decisions (backward/forward extension, staleness detection)
- Stored in cache instead of raw `List[OHLCV]`

## Usage Patterns

Services are only reachable through a `Context` (`from quant_pulse import Context`) via `ctx.get_service(name)`, where `name` is the service's config key. There is no free-standing `get_service()` function.

### Multiple ExchangeClients for Different Markets
```python
from quant_pulse import Context

ctx = Context.from_dict(cfg)  # cfg has 'signals' and 'services' sections

binance_spot = ctx.get_service('binance_spot_client')
binance_futures = ctx.get_service('binance_mf_client')

spot_btc = binance_spot.retrieve_ohlcv('BTC/USDT', '1h')
futures_btc = binance_futures.retrieve_ohlcv('BTC/USDT', '1h')

# Perfect for basis spread signals, arbitrage, etc.
spread = spot_btc[0].close - futures_btc[0].close
```

### Cached Data Retrieval
```python
spot_fetcher = ctx.get_service('binance_spot_ohlcv')

# First call: fetch from exchange, cache for 3600s
data = spot_fetcher.retrieve_ohlcv('ETH/USDT', '1h', limit=100)

# Second call (within TTL): instant cache hit
data = spot_fetcher.retrieve_ohlcv('ETH/USDT', '1h', limit=100)
```

### Cache Management
```python
cache_mgr = ctx.get_service('cache_manager')

# Get stats
stats = cache_mgr.get_global_stats()
# {'total_caches': 2, 'total_hits': 150, 'total_misses': 50, ...}

# Delete a specific cache
cache_mgr.delete_cache('ohlcv_fetcher')
```

## Config Examples

Field names below (`_service`, `_binding`, `_using`) and the `services:` list-of-single-key-mappings structure reflect the current config schema; see `config/dev.yaml` for a complete working example.

### ExchangeClient Config
```yaml
services:
  - binance_spot_client:
      _service: exchange/binance_client
      _binding: BinanceClient
      _api_url: https://api.binance.com
      klines_path: /api/v3/klines
      timeout_sec: 10.0
      max_retries: 1
      retry_delay: 0

  - binance_mf_client:
      _service: exchange/binance_client
      _binding: BinanceClient
      _api_url: https://fapi.binance.com
      klines_path: /fapi/v1/klines
      timeout_sec: 10.0
      max_retries: 1
      retry_delay: 0

  - hyperliquid_client:
      _service: exchange/hyperliquid_client
      _binding: HyperliquidClient
      _api_url: https://api.hyperliquid.xyz
      timeout_sec: 10.0
      max_retries: 1
      retry_delay: 0
```

### OHLCVFetcher with TTL Strategy
```yaml
services:
  - binance_spot_ohlcv:
      _service: exchange/data_providers
      _binding: OHLCVFetcher
      _using:
        - binance_spot_client
        - cache_manager
      ttl_1m: 60
      ttl_5m: 300
      ttl_1h: 3600
      ttl_1d: 86400
      ttl_default: closest  # Auto-select nearest TTL
```
