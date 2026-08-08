# Services Specification

Services are the infrastructure layer providing reusable functionality (data fetching, caching, etc.). One instance per configured service, loaded and initialized when a `Context` is constructed, registered in that `Context`'s `ServiceRegistry`, and accessed by handlers via dependency injection.

## Service Contract

**Base class**:
`Service` (ABC) in `src/quant_pulse/_core/service_abc.py`

**Required methods**:
```python
def __init__(self, config: dict, parent_logger: logging.Logger, injected_deps: Dict[Type['Service'], 'Service'] = None)
def initialize(self) -> None
def shutdown(self) -> None
@abstractmethod
def get_metadata(self) -> ModuleMetadata  # Returns {unique_id, name, version, author}
@staticmethod
def requires() -> List[Type[Service]]  # Optional, defaults to []
def _get_dependency(self, dep_type: Type[Service]) -> Optional[Service]  # Retrieve injected dependency
```

**Metadata contract**:
All services must implement `get_metadata()` returning a dictionary with:
- `unique_id`: UUID string (must be globally unique across all services and handlers)
- `name`: Service name (lowercase, no spaces, used for logging)
- `version`: Semantic version string (e.g., "0.1.0")
- `author`: Author identifier (no spaces, e.g., "phasequant.com")

Example:
```python
def get_metadata(self):
    return {
        'unique_id': 'e42ca339-5ca9-4683-be18-e2195fd914bf',
        'name': 'binance_client',
        'version': '0.1.0',
        'author': 'phasequant.com'
    }
```

**Metadata validation**:
- Format validated by `MetadataValidator` (`src/quant_pulse/_core/metadata.py`) during `ServiceRegistry.register()`
- UUID format, semantic-version format, and author format (no spaces) checked via regex
- Invalid metadata raises `ValueError` from `register()`, unchanged since inception

**Constructor constraint**:
All services MUST use exact signature `(config: dict, parent_logger: logging.Logger, injected_deps: Dict[Type['Service'], 'Service'] = None)`. The `injected_deps` parameter is prepared by `ServiceLoader` and contains pre-injected dependencies available during `__init__()`

**Logging**:
Automatically set up by `Service.__init__` as `self.logger = parent_logger.getChild(f"service.{self.get_metadata()['name']}")`

## Dependency Injection

**Declaration**: Services declare type dependencies via `requires()`:
```python
@staticmethod
def requires() -> List[Type[Service]]:
    return [ExchangeClient, CacheManager]
```

**Configuration**: Map dependencies using `_using` field:
```yaml
services:
  - binance_spot_ohlcv:
      _service: exchange/data_providers
      _binding: OHLCVFetcher
      _using:
        - binance_spot_client   # Must be ExchangeClient instance
        - cache_manager         # Must be CacheManager instance
```

**Validation** (in `ServiceLoader._validate_dependencies`, before instantiation):
- All `_using` names must already be registered (loaded earlier in dependency order)
- Types must match `requires()` declaration
- Count must match exactly
- Self-reference forbidden (service can't depend on same type as itself)
- Validation failure logs CRITICAL and `load_service` returns `None` — this then makes `Context._load_services` raise `ConfigError` (fail-fast, not tolerated)

**Injection**: Before instantiation, `ServiceLoader.load_service` builds an `injected_deps` dict (`{required_type: dependency_instance}`) and passes it to the constructor. `Service.__init__` stores it as `self._dependencies`.

**Access**: Use `self._get_dependency(Type)` to retrieve injected dependencies (available in both `__init__()` and other methods), or iterate the read-only `self.dependencies` property (`MappingProxyType`):
```python
class OHLCVFetcher(Service):
    def __init__(self, config: dict, parent_logger, injected_deps: Dict[Type['Service'], 'Service'] = None):
        super().__init__(config, parent_logger, injected_deps=injected_deps)
        # Dependencies available during __init__
        cache = self._get_dependency(CacheManager)
        if cache:
            self._cache = cache.get_or_create_cache(self.get_metadata()['name'])

    @staticmethod
    def requires() -> List[Type[Service]]:
        return [ExchangeClient, CacheManager]
```

## ServiceRegistry

**Class**:
`ServiceRegistry` in `src/quant_pulse/_core/service_registry.py`

**Not a singleton**: plain class, no `__new__`/instance caching/locking around construction. `ServiceRegistry()` always builds a fresh registry. Each `Context` constructs exactly one in `Context.__init__` (`self._service_registry = ServiceRegistry()`) and never shares it with another `Context`.

**Storage**:
- `_services`: `Dict[str, Service]` — config name → Service instance mapping (single dict; no separate GUID index)
- `_services_lock`: `threading.RLock` guarding all mutation/read of `_services`

**API**:
- `register(name: str, service: Service) -> None` — register service instance
  - Validates metadata via `MetadataValidator`
  - Raises `ValueError`/`TypeError` for bad name/type/metadata
  - Raises `RuntimeError` on name collision (same config name registered twice — this replaces GUID-uniqueness rejection; uniqueness is now enforced per name, not per GUID)
- `get(name: str) -> Optional[Service]` — retrieve service by config name (logs a warning if missing)
- `has(name: str) -> bool` — check if service exists by config name
- `unregister(name: str) -> bool` — remove service by config name
- `list_services() -> List[str]` — get all registered config names
- `get_service_types() -> List[Type[Service]]` — unique registered classes (used by `HandlerRegistry` for handler dependency validation)
- `shutdown_all() -> None` — call `shutdown()` on every registered service (errors logged, not raised), then clear the registry

**Access pattern**:
Services don't access the registry directly. Dependencies are injected by `ServiceLoader` and accessed via `self._get_dependency(Type)`. Handlers reach services through `Context.get_service(name)`, which delegates to `self._service_registry.get(name)`.

## ServiceLoader

**Class**:
`ServiceLoader` in `src/quant_pulse/_core/service_registry.py`

**Constructor**: `ServiceLoader(logger: logging.Logger, registry: ServiceRegistry)` — no filesystem path parameter; the registry is the target `Context`'s `ServiceRegistry`, used for dependency lookups.

**Purpose**:
Resolve a service module path to a Python module under the `quant_pulse.services` package and instantiate the named class with validated, injected dependencies.

**Method**:
`load_service(service_name, service_module, service_class, config, using_services=None) -> Optional[Service]`

**Loading mechanism (current)**:
- `_service` config value format is unchanged from before: forward-slash-separated relative module path, e.g. `exchange/hyperliquid_client`, `cache`.
- What changed is *how that path is resolved*: it is no longer read off the filesystem via `spec_from_file_location`/manual `sys.path`/`sys.modules` package construction. Instead `ServiceLoader` normalizes separators, runs a few string-level sanity checks (non-empty, not absolute, no `..` or `.` segment, max 3 path segments), then does:
  ```python
  module_name = 'quant_pulse.services.' + service_module.replace('/', '.')
  module = importlib.import_module(module_name)
  ```
- Concrete services therefore live under `src/quant_pulse/services/` as a real importable package (e.g. `exchange/hyperliquid_client` → `src/quant_pulse/services/exchange/hyperliquid_client.py`), not an arbitrary configurable directory. There is no more `services_path` concept — the root is fixed to `quant_pulse.services`.
- After import, `getattr(module, service_class)` must exist and be a `Service` subclass, or loading fails.

**On failure**: `load_service` logs an error and returns `None` (missing module, missing/wrong class, dependency validation failure, or any exception during instantiation). It does not raise directly — the caller (`Context._load_services`) turns a `None` result into a raised `ConfigError`.

## File Structure

**Location**:
`src/quant_pulse/services/` — fixed package root, not configurable.

**Naming**:
- Module path in config: `exchange/hyperliquid_client` (forward slash; normalized internally, max 3 segments)
- File: `src/quant_pulse/services/exchange/hyperliquid_client.py`
- Class binding: `HyperliquidClient` (actual class name in module)

**Current concrete services** (`src/quant_pulse/services/`):
- `cache.py` — `CacheManager`
- `exchange/abstractions.py` — `ExchangeClient` (abstract base for exchange clients)
- `exchange/binance_client.py` — `BinanceClient`
- `exchange/hyperliquid_client.py` — `HyperliquidClient`
- `exchange/data_providers.py` — `OHLCVFetcher` (depends on `ExchangeClient` + `CacheManager` via `_using`)

## Configuration Pattern

**Config structure** (from `config/dev.yaml`):
```yaml
services:
  - cache_manager:
      _service: cache
      _binding: CacheManager
      max_items: 10000
      max_bytes: 104857600

  - hyperliquid_client:
      _service: exchange/hyperliquid_client
      _binding: HyperliquidClient
      _api_url: https://api.hyperliquid.xyz
      timeout_sec: 10.0

  - hyperliquid_ohlcv:
      _service: exchange/data_providers
      _binding: OHLCVFetcher
      _using:
        - hyperliquid_client
        - cache_manager
      ttl_1m: 60
```

**System fields**:
Fields starting with `_` are stripped before passing to service constructor — except `_using`/`_service`/`_binding` themselves are the only ones stripped; other underscore-prefixed fields (e.g. `_api_url`) are service-specific config and are passed through:
- `_service` — module path (stripped)
- `_binding` — class name (stripped)
- `_using` — dependency list (stripped)
- `_api_url` — example of a service-specific underscore field (kept, passed to the service; `ExchangeClient` validates it)

`Context._load_services` implements this as `system_fields = {'_service', '_binding', '_using'}` and filters the config dict against that set.

**Loading flow** (`Context.__init__` → `Context._load_services`, `src/quant_pulse/context.py`):
1. `Context.__init__` constructs a fresh `ServiceRegistry()` and calls `self._load_services(services)`
2. `_load_services` topologically sorts service names by `_using` edges (`_topological_sort_services`, Kahn's algorithm) — config order is irrelevant, circular or missing dependencies raise `ConfigError` immediately
3. One `ServiceLoader(self._logger, self._service_registry)` is created for the whole batch
4. For each service, in dependency order:
   - `_service`/`_binding` required or `ConfigError` is raised
   - system fields stripped from config
   - `service_loader.load_service(...)` called; `None` result raises `ConfigError`
   - `service_instance.initialize()` called
   - `service_instance` registered in the registry under its config name
   - any exception during this per-service block raises `ConfigError` (wrapped, except `ConfigError` itself which propagates as-is)
5. Once all services load, `Context.__init__` collects `self._service_registry.get_service_types()` and passes them to `HandlerRegistry` for handler-side dependency validation

Loading is fail-fast: the first failing service aborts `Context` construction with `ConfigError`. There is no "log CRITICAL and continue" tolerance at the `Context` level.

## Key Patterns

**Design**:
Services can have inheritance hierarchies. Abstract service classes (e.g. `ExchangeClient` in `exchange/abstractions.py`) define domain contracts, concrete classes (`BinanceClient`, `HyperliquidClient`) implement providers.

**Lifecycle**:
One instance per configured service name, created and initialized during `Context.__init__`, lives until `Context.close()` (or `__exit__`) calls `ServiceRegistry.shutdown_all()`. Not shared across `Context` instances — a new `Context` gets entirely fresh service instances.

**Dependency resolution**:
- Services declare types via `requires()`, list instances via `_using` config
- `ServiceLoader` validates type compatibility, prepares an `injected_deps` dict, passes it to the constructor
- Services access dependencies via `self._get_dependency(Type)` (available in `__init__()` and after)
- Dependencies are immutable after injection — `self.dependencies` is a `MappingProxyType` read-only view

**Error handling**:
- `ServiceLoader.load_service` returns `None` on any failure (validation, import errors, missing class, exceptions) and logs the cause
- `Context._load_services` treats a `None` result, or any exception, as fatal: raises `ConfigError`, aborting `Context` construction. Failure of one service is not tolerated / does not allow the rest to load.

**Shutdown**:
`Context.close()` (also triggered by `__exit__`) calls `self._service_registry.shutdown_all()`, which invokes each service's `shutdown()` method. Per-service shutdown errors are logged but don't stop the loop; the registry is cleared afterward.

## Integration Points

**Context** (`src/quant_pulse/context.py`):
- Constructs a fresh `ServiceRegistry` per instance (`Context.__init__`)
- Calls `_load_services()` to topologically sort, load, initialize, and register all configured services
- Passes `service_types = self._service_registry.get_service_types()` to `HandlerRegistry` for handler dependency validation
- Exposes `get_service(name)` for handler/consumer access
- `Context.close()` / context-manager `__exit__` shuts down handlers then services

**Tests** (`tests/test_services.py`, `tests/test_service_loading.py`, `tests/test_dependency_validation.py`, `tests/test_ohlcv_fetcher.py`, `tests/test_handler_registry.py`):
Each test constructs its own `ServiceRegistry()` fresh in `setUp` (no `reset()` call — there is nothing to reset since it's not a singleton). `tests/test_services.py::TestServiceRegistry` includes an explicit non-singleton assertion (`registry1 = ServiceRegistry(); registry2 = ServiceRegistry(); assertIsNot(registry1, registry2)`). Services under test receive a `test_logger` directly as `parent_logger`.
