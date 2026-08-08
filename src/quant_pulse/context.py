"""
Context: the library's single entry point.

Merges the old server-side SignalProcessor (service loading, dependency
ordering, handler registry setup) and RuntimeContext (per-request signal
composition, service access) into one object with a one-shot handler
lifecycle: each call to compute_signal() builds and disposes a fresh
handler instance.
"""

from datetime import datetime, timezone
from typing import Optional

import logging

from quant_pulse._core import config as _config
from quant_pulse._core.handler_abc import Outcome, OutcomeError
from quant_pulse._core.handler_registry import HandlerRegistry
from quant_pulse._core.service_registry import ServiceRegistry, ServiceLoader
from quant_pulse.errors import ConfigError, HandlerNotFound

_MAX_COMPOSITION_DEPTH = 8


class Context:
    """
    Runtime context for computing signals.

    Construct via Context.from_dict(cfg). Loads and initializes all
    configured services, discovers all bundled handlers, and exposes
    get_signal_handler() to obtain a proxy for computing a given signal
    profile.
    """

    def __init__(self, signals: dict, services: dict, logger: Optional[logging.Logger] = None):
        self._logger = logger if logger is not None else logging.getLogger('quant_pulse')
        self._signals = signals
        self._depth = 0

        # Fresh, non-singleton registry - never shared between Contexts.
        self._service_registry = ServiceRegistry()
        self._load_services(services)

        service_types = self._service_registry.get_service_types()
        self._handler_registry = HandlerRegistry(
            logger=self._logger,
            context=None,  # passed per-handler instantiation
            service_types=service_types,
        )
        self._handler_registry.load_all_handlers()

    @classmethod
    def from_dict(cls, cfg: dict, logger: Optional[logging.Logger] = None) -> 'Context':
        """
        Build a Context from a plain config dict.

        Args:
            cfg: Raw configuration dict with 'signals'/'services' sections
            logger: Optional logger instance (defaults to logging.getLogger('quant_pulse'))
        Returns:
            A ready-to-use Context
        Raises:
            ConfigError: On any structural or dependency problem in cfg
        """
        signals, services = _config.normalize(cfg)
        return cls(signals, services, logger=logger)

    # ------------------------------------------------------------------
    # Service loading
    # ------------------------------------------------------------------

    def _topological_sort_services(self, services: dict) -> list:
        """
        Sort services in dependency order using topological sort (Kahn's algorithm).

        Args:
            services: Dictionary of service_name -> service_config
        Returns:
            List of service names in correct load order (dependencies first)
        Raises:
            ConfigError: If circular dependency or missing dependency detected
        """
        graph = {}  # service_name -> list of services that depend on it
        in_degree = {}  # service_name -> count of dependencies

        for service_name in services:
            graph[service_name] = []
            in_degree[service_name] = 0

        for service_name, service_config in services.items():
            dependencies = service_config.get('_using', [])

            for dep_name in dependencies:
                if dep_name not in services:
                    raise ConfigError(
                        f"Service '{service_name}' depends on '{dep_name}' which is not configured. "
                        f"Add '{dep_name}' to services section in config."
                    )

                graph[dep_name].append(service_name)
                in_degree[service_name] += 1

        queue = [name for name in services if in_degree[name] == 0]
        sorted_order = []

        while queue:
            current = queue.pop(0)
            sorted_order.append(current)

            for dependent in graph[current]:
                in_degree[dependent] -= 1
                if in_degree[dependent] == 0:
                    queue.append(dependent)

        if len(sorted_order) != len(services):
            unprocessed = [name for name in services if name not in sorted_order]
            raise ConfigError(
                f"Circular dependency detected among services: {', '.join(unprocessed)}. "
                f"Check '_using' fields to break the cycle."
            )

        return sorted_order

    def _load_services(self, services: dict) -> None:
        """
        Load and register all services from configuration.

        Services are automatically sorted in dependency order, so config order is irrelevant.

        Raises:
            ConfigError: If any service fails to load or initialize
        """
        if not services:
            self._logger.info("No services configured")
            return

        sorted_service_names = self._topological_sort_services(services)
        self._logger.info(f"Services will be loaded in dependency order: {', '.join(sorted_service_names)}")

        service_loader = ServiceLoader(self._logger, self._service_registry)

        for service_name in sorted_service_names:
            service_config = services[service_name]

            service_module = service_config.get('_service')
            service_class = service_config.get('_binding')
            using_services = service_config.get('_using', [])

            if not service_module or not service_class:
                raise ConfigError(f"Service '{service_name}' missing required fields (_service, _binding)")

            # Strip framework system fields but keep service configuration fields
            # System fields: _service, _binding, _using (used by framework for loading/injection)
            # Service config fields: _api_url, _run_mode, etc. (passed through to the service, even
            # though underscore-prefixed - unlike signal profiles, services keep those fields)
            system_fields = {'_service', '_binding', '_using'}
            clean_config = {k: v for k, v in service_config.items() if k not in system_fields}

            try:
                service_instance = service_loader.load_service(
                    service_name=service_name,
                    service_module=service_module,
                    service_class=service_class,
                    config=clean_config,
                    using_services=using_services,
                )

                if service_instance is None:
                    raise ConfigError(f"Failed to load service '{service_name}'")

                service_instance.initialize()

                self._service_registry.register(service_name, service_instance)
                self._logger.info(f"Service '{service_name}' registered successfully")

            except ConfigError:
                raise
            except Exception as e:
                raise ConfigError(f"Error loading service '{service_name}': {e}") from e

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def get_signal_handler(self, profile_name: str) -> '_SignalProxy':
        """
        Resolve a signal profile name to a proxy for computing that signal.

        Args:
            profile_name: Name of the signal profile (e.g., 'rsi_hyperliquid')
        Returns:
            _SignalProxy bound to this Context and the resolved handler
        Raises:
            HandlerNotFound: If profile_name isn't a valid signal profile
        """
        handler_module_name, handler_config = _config.resolve_signal(profile_name, self._signals)
        return _SignalProxy(self, profile_name, handler_module_name, handler_config)

    def get_service(self, name: str):
        """
        Retrieve a registered service by config name.

        Args:
            name: Config name for the service
        Returns:
            Service instance if found, None otherwise
        """
        return self._service_registry.get(name)

    def close(self) -> None:
        """Shutdown all handlers and services, releasing resources."""
        self._handler_registry.shutdown()
        self._service_registry.shutdown_all()

    def __enter__(self) -> 'Context':
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> bool:
        self.close()
        return False


class _SignalProxy:
    """
    Thin proxy returned by Context.get_signal_handler().

    Each call to compute_signal() builds a fresh handler instance
    (one-shot lifecycle) and disposes of it before returning.
    """

    def __init__(self, context: Context, profile_name: str, handler_module_name: str, handler_config: dict):
        self._context = context
        self._profile_name = profile_name
        self._handler_module_name = handler_module_name
        self._handler_config = handler_config

    def compute_signal(self, target: str, signal_op: str, request: Optional[dict] = None) -> Outcome:
        """
        Compute a signal for the given target and operation.

        Args:
            target: The target (e.g., 'BTC', 'Overall_Market')
            signal_op: The signal operation to perform
            request: Optional request data (runtime parameters)
        Returns:
            Outcome object. Compute failures populate Outcome.errors rather than raising.
        """
        self._context._depth += 1
        try:
            if self._context._depth > _MAX_COMPOSITION_DEPTH:
                return Outcome(
                    result=None,
                    computation=self._profile_name,
                    errors={
                        OutcomeError.HANDLER_ERROR.value: (
                            f"Signal composition depth exceeded {_MAX_COMPOSITION_DEPTH} "
                            f"while resolving '{self._profile_name}'"
                        )
                    },
                )
            return self._compute_signal(target, signal_op, request)
        finally:
            self._context._depth -= 1

    def _compute_signal(self, target: str, signal_op: str, request: Optional[dict]) -> Outcome:
        signal_op = signal_op.lower()

        handler = self._context._handler_registry.get_handler(
            self._handler_module_name, self._handler_config, context=self._context
        )
        if handler is None:
            error_msg = f"Handler '{self._handler_module_name}' not found or failed to load"
            self._context._logger.error(error_msg)
            return Outcome(
                result=None,
                computation=self._handler_module_name,
                errors={OutcomeError.HANDLER_ERROR.value: error_msg},
            )

        try:
            validation_error = handler.validate(target, signal_op, request)
            if validation_error:
                validation_error.computed_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
                if validation_error.errors:
                    self._context._logger.error(
                        f"Validation failed for handler '{self._handler_module_name}': {validation_error.errors}"
                    )
                handler.__exit__(None, None, None)
                return validation_error

            outcome = handler.compute_signal(target, signal_op, request)
            outcome.computed_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
            handler.__exit__(None, None, None)

            if outcome.errors:
                self._context._logger.error(
                    f"Computation errors for {self._handler_module_name}: {outcome.errors}"
                )

            self._context._logger.info(
                f"Signal for {self._handler_module_name} (target: {target}, operation: {signal_op}): "
                f"<{type(outcome.result).__name__}>"
            )
            return outcome

        except Exception as e:
            try:
                handler.__exit__(None, None, None)
            except Exception:
                pass
            error_msg = (
                f"Unexpected error processing signal for handler '{self._handler_module_name}', "
                f"target '{target}', operation '{signal_op}': {str(e)}"
            )
            self._context._logger.exception(error_msg)
            return Outcome(
                result=None,
                computation=handler.get_metadata()['name'],
                errors={OutcomeError.HANDLER_ERROR.value: error_msg},
            )

    def get_metadata(self) -> dict:
        """
        Return the metadata of the resolved handler (unique_id/name/version/author).

        Instantiates a throwaway handler to read its metadata.
        """
        handler = self._context._handler_registry.get_handler(
            self._handler_module_name, self._handler_config, context=self._context
        )
        if handler is None:
            raise HandlerNotFound(
                f"Handler '{self._handler_module_name}' for profile '{self._profile_name}' "
                f"not found or failed to load"
            )
        try:
            return handler.get_metadata()
        finally:
            handler.__exit__(None, None, None)
