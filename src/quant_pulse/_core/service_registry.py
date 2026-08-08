import logging
import threading
import importlib
from pathlib import Path
from typing import Optional, Dict, List, Type
from quant_pulse._core.metadata import MetadataValidator
from quant_pulse._core.service_abc import Service


class ServiceRegistry:
    """
    Registry for managing service instances.

    Provides centralized access to services throughout a Context's lifecycle.
    Services are registered by name and can be retrieved by any handler or component.

    Not a singleton: each Context constructs its own ServiceRegistry so that
    services are never shared between Context instances.
    """

    def __init__(self):
        self._services: Dict[str, Service] = {}  # name -> Service instance
        self._services_lock = threading.RLock()
        self.logger = logging.getLogger("service.registry")
        self.logger.info("ServiceRegistry initialized")

    def register(self, name: str, service: Service) -> None:
        """
        Register a service by config name.

        Multiple instances of the same service class are allowed (e.g., multiple OHLCVFetcher instances).
        Each instance must have a unique name.

        Args:
            name: Config name for the service (e.g., 'cache_manager', 'ohlcv_binance', 'ohlcv_hyperliquid')
            service: Service instance to register

        Raises:
            ValueError: If name is empty, service is None, or metadata is invalid
            TypeError: If service is not a Service instance
            RuntimeError: If a service with this name is already registered
        """
        if not name or name.isspace():
            raise ValueError("Service name cannot be empty")

        if service is None:
            raise ValueError("Service cannot be None")

        if not isinstance(service, Service):
            raise TypeError(f"Service must be an instance of Service, got {type(service)}")

        # Get and validate metadata
        metadata = service.get_metadata()
        is_valid, error_msg = MetadataValidator.validate(metadata)
        if not is_valid:
            raise ValueError(f"Invalid service metadata for '{name}': {error_msg}")

        guid = metadata['unique_id']

        with self._services_lock:
            # Check for name collision (same name registered twice)
            if name in self._services:
                existing = self._services[name]
                existing_meta = existing.get_metadata()
                raise RuntimeError(
                    f"Service name collision: '{name}' is already registered "
                    f"({existing_meta['name']} v{existing_meta['version']}, {existing.__class__.__name__})"
                )

            # Register by name (allows multiple instances of same class with different names)
            self._services[name] = service
            self.logger.info(
                f"Registered service: {name} -> {metadata['name']} "
                f"(v{metadata['version']}, {service.__class__.__name__}, id={guid[:8]}...)"
            )

    def get(self, name: str) -> Optional[Service]:
        """
        Retrieve a service by config name.

        Args:
            name: Config name for the service (e.g., 'cache_manager', 'ohlcv_binance')

        Returns:
            Service instance if found, None otherwise
        """
        with self._services_lock:
            service = self._services.get(name)
            if service is None:
                self.logger.warning(f"Service '{name}' not found in registry")
            return service

    def has(self, name: str) -> bool:
        """
        Check if a service is registered by config name.

        Args:
            name: Config name for the service

        Returns:
            True if service exists, False otherwise
        """
        with self._services_lock:
            return name in self._services

    def unregister(self, name: str) -> bool:
        """
        Remove a service from the registry by config name.

        Args:
            name: Config name for the service

        Returns:
            True if service was removed, False if not found
        """
        with self._services_lock:
            if name not in self._services:
                return False

            service = self._services[name]
            metadata = service.get_metadata()
            del self._services[name]
            self.logger.info(f"Unregistered service: {name} ({metadata['name']} v{metadata['version']})")
            return True

    def list_services(self) -> list[str]:
        """
        Get list of all registered service config names.

        Returns:
            List of config names
        """
        with self._services_lock:
            return list(self._services.keys())

    def get_service_types(self) -> List[Type[Service]]:
        """
        Get list of all registered service types (classes).

        Used by HandlerRegistry for dependency validation.

        Returns:
            List of unique Service subclass types currently registered
        """
        with self._services_lock:
            # Collect unique types from all registered services
            types_set = {type(service) for service in self._services.values()}
            return list(types_set)

    def shutdown_all(self) -> None:
        """
        Call shutdown() on all registered services and clear the registry.

        Safe to call multiple times. Errors during shutdown are logged but don't stop the process.
        """
        with self._services_lock:
            for name, service in self._services.items():
                try:
                    metadata = service.get_metadata()
                    service.shutdown()
                    self.logger.info(f"Shutdown service: {name} ({metadata['name']} v{metadata['version']})")
                except Exception as e:
                    self.logger.error(f"Error shutting down service '{name}': {e}", exc_info=True)

            self._services.clear()
            self.logger.info("All services shutdown and registry cleared")


class ServiceLoader:
    """
    Loader for dynamically loading service classes from the services directory.

    Handles both single-file and directory-based service implementations.
    """

    def __init__(self, logger: logging.Logger, registry: 'ServiceRegistry'):
        """
        Initialize the service loader.

        Args:
            logger: Logger instance for error reporting
            registry: ServiceRegistry to use for dependency lookups (this Context's registry)
        """
        self.logger = logger
        self.registry = registry

    def load_service(self, service_name: str, service_module: str, service_class: str, config: dict, using_services: Optional[List[str]] = None) -> Optional[Service]:
        """
        Load a service class from a module and instantiate it.

        Args:
            service_name: Name for the service instance (for logging)
            service_module: Module path relative to services directory (e.g., 'hyperliquid', 'exchange/binance_client', 'blockchain/eth/data')
            service_class: Class name within the module (e.g., 'OHLCVFetcher')
            config: Configuration dictionary to pass to the service constructor
            using_services: Optional list of service names this service depends on (from _using config)

        Returns:
            Service instance or None if loading failed
        """
        # Security validation: prevent path traversal attacks
        if not service_module or not isinstance(service_module, str):
            self.logger.error(f"Invalid service module: must be a non-empty string")
            return None

        # Normalize path separators
        service_module = service_module.replace('\\', '/')

        # Security checks
        if Path(service_module).is_absolute():
            self.logger.error(f"Security error: absolute paths not allowed in service module: {service_module}")
            return None

        if '..' in service_module.split('/'):
            self.logger.error(f"Security error: parent directory traversal (..) not allowed in service module: {service_module}")
            return None

        if '.' in service_module.split('/'):
            self.logger.error(f"Security error: current directory (.) not allowed in service module: {service_module}")
            return None

        # Limit nesting depth to 3 levels (e.g., blockchain/eth/data)
        path_parts = service_module.split('/')
        if len(path_parts) > 3:
            self.logger.error(f"Security error: maximum nesting depth is 3 levels, got {len(path_parts)}: {service_module}")
            return None

        # Build fully qualified import path under quant_pulse.services
        # e.g., 'quant_pulse.services.cache' or 'quant_pulse.services.exchange.hyperliquid_client'
        module_name = 'quant_pulse.services.' + service_module.replace('/', '.')

        self.logger.debug(f"Loading service from: {module_name}")

        try:
            try:
                module = importlib.import_module(module_name)
            except ModuleNotFoundError as e:
                self.logger.error(f"Service module '{service_module}' not found (import '{module_name}' failed): {e}")
                return None

            # Find service class in module (must inherit from Service)
            if not hasattr(module, service_class):
                self.logger.error(f"Class '{service_class}' not found in module {service_module}")
                return None

            cls = getattr(module, service_class)
            if not isinstance(cls, type) or not issubclass(cls, Service):
                self.logger.error(f"'{service_class}' in {service_module} is not a Service subclass")
                return None

            # Validate dependencies before instantiation
            if not self._validate_dependencies(service_name, cls, using_services or []):
                return None

            # Prepare dependencies BEFORE instantiation
            # This allows services to access dependencies in their __init__
            injected_deps = {}
            if using_services:
                required_types = cls.requires()
                registry = self.registry
                for dep_name, required_type in zip(using_services, required_types):
                    dep_service = registry.get(dep_name)
                    if dep_service is not None:
                        injected_deps[required_type] = dep_service
                        self.logger.debug(f"Prepared {required_type.__name__} ('{dep_name}') for injection into {service_name}")

            # Instantiate the service with config, logger, and pre-injected dependencies
            service_instance = cls(config, self.logger, injected_deps=injected_deps)

            self.logger.info(f"Loaded service '{service_name}' ({service_class} from {service_module})")
            return service_instance

        except Exception as e:
            self.logger.error(f"Failed to load service '{service_name}' from {service_module}: {e}", exc_info=True)
            return None

    def _validate_dependencies(self, service_name: str, service_class: Type[Service], using_services: List[str]) -> bool:
        """
        Validate that service dependencies match required types.

        Args:
            service_name: Name of the service being loaded
            service_class: The service class being instantiated
            using_services: List of service names from _using config

        Returns:
            True if validation passes, False otherwise
        """
        # Get required types from service class
        required_types = service_class.requires()

        # If no requirements, nothing to validate
        if not required_types:
            return True

        # Check count matches
        if len(using_services) != len(required_types):
            self.logger.critical(
                f"Failed to load service '{service_name}': dependency count mismatch\n"
                f"  - Required {len(required_types)} dependencies, got {len(using_services)} in _using"
            )
            return False

        # Get registry to look up services
        registry = self.registry
        errors = []

        # Validate each dependency
        for dep_name, required_type in zip(using_services, required_types):
            # Check service exists
            if not registry.has(dep_name):
                errors.append(f"  - Required: {required_type.__name__} (from _using: '{dep_name}') - service not found")
                continue

            # Get the service instance
            dep_service = registry.get(dep_name)
            if dep_service is None:
                errors.append(f"  - Required: {required_type.__name__} (from _using: '{dep_name}') - service not found")
                continue

            # Check type matches
            if not isinstance(dep_service, required_type):
                actual_type = type(dep_service).__name__
                errors.append(f"  - Required: {required_type.__name__} (from _using: '{dep_name}') - got {actual_type}")
                continue

            # Check for self-reference (service cannot depend on same type as itself)
            # This prevents ExchangeClient from depending on another ExchangeClient
            if issubclass(service_class, required_type):
                errors.append(f"  - Required: {required_type.__name__} (from _using: '{dep_name}') - self-reference not allowed")
                continue

        # Log all errors if any
        if errors:
            error_msg = f"Failed to load service '{service_name}': dependency validation failed\n" + "\n".join(errors)
            self.logger.critical(error_msg)
            return False

        return True
