# Signal Handlers Specification

Handlers are the business logic layer that compute market signals on demand. They receive a config dict, a logger, and a `Context` for infrastructure access (services + composing other signals). Return structured `Outcome` results. `quant_pulse` is a plain importable library — no server, no network interface, no backtesting.

## Handler Contract

**Base class**: `SignalHandler` (ABC) in `src/quant_pulse/_core/handler_abc.py`

**Required methods** (subclasses implement these):
```python
def __init__(self, config: dict, logger: logging.Logger, context: 'Context')
def __enter__(self) -> self
def __exit__(self, exc_type, exc_val, exc_tb) -> bool
def get_metadata(self) -> HandlerMetadata
def _validate_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Optional[Outcome]
def _compute_signal_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Outcome
```

**Optional overrides**:
```python
@staticmethod
def requires() -> List[Type[Union['Service', 'SignalHandler']]]  # default: []
def generate_input(self) -> list[HandlerInput]  # default: []
```

**Template Method pattern**: Callers (external code and other handlers alike) call `validate()` and `compute_signal()` — never override these. They are framework methods:
- `validate()` stores `(target, signal_op, request)` on `self._validated_inputs`, then delegates to `_validate_impl()`.
- `compute_signal()` asserts the inputs passed match those from `validate()` (raises `RuntimeError` on mismatch — this is `_SignalProxy`'s job to trigger correctly, see below), then delegates to `_compute_signal_impl()`.

**Lifecycle**: Context manager pattern. `__enter__` called on instantiation (by `HandlerRegistry.get_handler()`), `__exit__` called after `compute_signal()` returns (by `_SignalProxy`). One fresh instance per `compute_signal()` call — never reused, never shared across calls.

**Configuration**: Store config as `self._config`, logger as `self.logger`, context as `self._ctx` (constructor receives `config`, `logger`, `context` positionally — storing under these names is convention, not enforced by the ABC). Config varies per profile.

## Outcome / DetailedOutcome

Defined in `handler_abc.py` as dataclasses.

```python
@dataclass
class Outcome:
    result: Optional[Any]          # native Python object (dict/list/str/etc), never serialized
    computation: str                # handler/computation name (raises ValueError if empty)
    target: Optional[str] = None
    computed_at: Optional[str] = None   # set by Context/_SignalProxy after compute_signal() returns, not by the handler
    errors: dict[str, str] = None       # empty dict if no errors (post_init defaults it)

@dataclass
class DetailedOutcome(Outcome):
    details: dict[str, str] = None      # empty dict by default
```

`result` can be `None` for error outcomes. There is no serialization step, no `.format`/`result_format` field — `result` is returned as-is to the caller.

**`OutcomeError` enum**: `PROCESSOR_ERROR`, `HANDLER_ERROR`, `INVALID_CONFIG`, `INVALID_TARGET`, `INVALID_OPERATION`, `INVALID_REQUEST`.

**`HandlerInput`** (`NamedTuple`): `target: str`, `signal_op: str`, `request: Optional[dict]`. Used only as the return type of `generate_input()`.

## Error Outcome Helpers

Available on every `SignalHandler` instance:
```python
self._error(message)          # -> Outcome(result=None, errors={HANDLER_ERROR: message})
self._invalid_target(message) # -> Outcome(result=None, errors={INVALID_TARGET: message})
self._invalid_op(message)     # -> Outcome(result=None, errors={INVALID_OPERATION: message})
self._invalid_req(message)    # -> Outcome(result=None, errors={INVALID_REQUEST: message})
```
Each sets `computation=self.get_metadata()['name']`. Use custom string keys in `errors` for handler-specific error codes not covered by `OutcomeError`.

## generate_input() — vestigial

`generate_input()` is a real method on the ABC (default returns `[]`; handlers like `rsi_signal.py` and `supertrend_signal.py` override it), documented as feeding a "doctor --verify-handlers" self-check. No code under `src/quant_pulse` currently calls `generate_input()` — grep the codebase before relying on this being exercised anywhere; treat it as an implemented-but-unconsumed hook.

## Handler Registry

**Class**: `HandlerRegistry` in `src/quant_pulse/_core/handler_registry.py`

**Strategy**: Cache handler **classes**, return fresh **instances** per `get_handler()` call. Avoids module re-import overhead.

**Discovery**: `load_all_handlers()` uses `pkgutil.iter_modules(quant_pulse.handlers.__path__)` to find every module in `quant_pulse.handlers` whose name ends in `_signal`, then `importlib.import_module('quant_pulse.handlers.<name>')` to load it. No filesystem/`sys.path` scanning, no config-driven discovery paths — handlers must live as modules inside the `quant_pulse.handlers` package. `get_handler(name, config)` also lazy-loads on demand if the class isn't cached yet.

**Metadata validation**: On first successful instantiation of a given handler name, `get_handler()` calls `get_metadata()`, runs `MetadataValidator.validate()`, and checks for GUID collisions against every other loaded handler. Failures return `None` (handler unusable) rather than raising.

**Dependency validation**: After `load_all_handlers()`, `_validate_all_dependencies()` walks every loaded handler's `requires()` list and checks each dependency type is a registered `Service` (by class name, matched against the `service_types` passed into the registry) or a loaded `SignalHandler` (by class name, matched against other cached handler classes). Handlers with unmet dependencies are rejected (removed from the registry, logged as critical).

**Lifecycle**: `HandlerRegistry` itself is not a singleton — one is created per `Context` (constructed in `Context.__init__`), so handler classes are cached per-`Context`, not process-wide.

## File Structure

**Single-file handler only**: `quant_pulse/handlers/{name}_signal.py` (e.g. `rsi_signal.py`, `supertrend_signal.py`). No directory-based handler packages, no `handler_core.py` convention.

**Naming convention**: Module `{name}_signal.py` must contain exactly one `SignalHandler` subclass (first one found via `dir(module)` wins if there are unexpectedly more than one — don't rely on this, keep one per module).

## Configuration

**Signal profiles** (in the dict passed to `Context.from_dict()`):
```yaml
signals:
  - happy_hello:
      _binding: hello_signal
      mood: happy
  - normal_hello:
      _binding: hello_signal
      mood: normal
```
`signals` accepts either a list of single-key dicts (as above) or an already-flat mapping (`{happy_hello: {...}, normal_hello: {...}}`) — see `_core/config.py: _flatten_section()`.

`_binding` maps the profile name to the handler module (minus `_signal.py`, i.e. `_binding: hello_signal` loads `quant_pulse/handlers/hello_signal.py`). `_core/config.py: resolve_signal()` resolves a profile name to `(handler_module_name, handler_config)`, stripping all `_`-prefixed system fields from the config handed to the handler constructor (`strip_system_fields()`). Different profiles bound to the same `_binding` get different configs and produce independently-configured handler instances.

There is no `_serializer` field and no global `server.serializer` — serialization does not exist in this library.

## Key Patterns

**Service access**: `self._ctx.get_service(name)` — retrieves a registered service instance by its config name from this `Context`'s service registry (fresh `ServiceRegistry` per `Context`, not a process-wide singleton).

**Signal composition**: `self._ctx.get_signal_handler(profile_name).compute_signal(target, signal_op, request)`. This is the exact same call shape used by external consumers of the library — handlers and callers both go through `Context.get_signal_handler()` / `_SignalProxy.compute_signal()`. There is no separate `process_signal()` method. See `supertrend_signal.py`'s `_compute_signal_impl()` for a real example: it calls its configured `atr_signal` profile to get ATR values before computing its own result.

**Validation**: `_validate_impl()` checks if the handler supports the given target/operation/request shape. Return `None` if valid, an `Outcome` (typically via `self._invalid_target/_invalid_op/_invalid_req`) if invalid.

**Error handling**: Set `result=None` and populate `errors` with `{OutcomeError_value: message}` (or a custom string key). `_SignalProxy` logs `outcome.errors` as an error-level log line if non-empty, but does not transform, wrap, or serialize the outcome further.

**Error examples**:
```python
# Validation error
return self._invalid_req("Missing required field 'period'")

# Computation error
except Exception as e:
    return self._error(str(e))

# Custom error code
return Outcome(
    result=None,
    computation=self.get_metadata()['name'],
    errors={'INSUFFICIENT_DATA': 'Need 100 candles, got 50'}
)
```

**State isolation**: Handlers are one-shot — a fresh instance is built and torn down on every `compute_signal()` call (see Signal Composition Mechanics below), so there is no cross-call state to worry about. Persistent state/caching belongs in a service.

## Signal Composition Mechanics

`Context.get_signal_handler(profile_name)` resolves the profile via `_core/config.py: resolve_signal()` and returns a `_SignalProxy` (`src/quant_pulse/context.py`) bound to that `Context`, the profile name, the resolved handler module name, and its config. Nothing is instantiated yet at this point.

`_SignalProxy.compute_signal(target, signal_op, request)`:
1. Increments `Context._depth`; if it exceeds `_MAX_COMPOSITION_DEPTH` (8), returns an `Outcome` with `HANDLER_ERROR` immediately (recursion guard against composition cycles) instead of raising.
2. Otherwise calls `HandlerRegistry.get_handler(handler_module_name, handler_config, context=self._context)` to get a fresh, `__enter__`-ed handler instance.
3. Calls `handler.validate(...)`; on validation failure, stamps `computed_at`, exits the handler (`__exit__`), and returns the validation `Outcome`.
4. Otherwise calls `handler.compute_signal(...)`, stamps `computed_at` on the result, exits the handler, logs errors if present, and returns the `Outcome`.
5. Any unexpected exception is caught, the handler is still exited, and an `Outcome` with `HANDLER_ERROR` is returned — `compute_signal()` never raises out of `_SignalProxy` for handler-side failures.
6. Decrements `Context._depth` in a `finally` block regardless of outcome.

Because handlers call `self._ctx.get_signal_handler(...).compute_signal(...)` — the same path — composite/composing signals go through the identical depth-guarded, one-shot-instance flow as top-level calls.

**Use cases** (still valid): composite signals combining multiple indicators (e.g. Supertrend composing ATR), meta-signals routing to specialized handlers, multi-market or risk-aggregation signals.

`_SignalProxy.get_metadata()` is also available: it instantiates a throwaway handler solely to read `get_metadata()`, then exits it. Raises `HandlerNotFound` if the handler can't be resolved.

## Integration Points

**`Context`** (`src/quant_pulse/context.py`) is the library's single entry point — construct via `Context.from_dict(cfg)`. It merges what used to be a separate `SignalProcessor`/`RuntimeContext` split: it loads and initializes all configured services (topologically sorted by `_using` dependencies), builds and owns one `HandlerRegistry`, and exposes `get_signal_handler(profile_name)` / `get_service(name)` / `close()`. It is itself a context manager (`__enter__`/`__exit__` call `close()`).

**No server layer**: there is no gRPC server, no REST server, no `src/server/*` path. The package lives entirely under `src/quant_pulse/`.
