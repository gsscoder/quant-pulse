"""
Handler registry for managing signal handler classes.
"""

import importlib
import pkgutil
from typing import List, Optional, Dict, Type, TYPE_CHECKING
import logging

import quant_pulse.handlers
from quant_pulse._core.handler_abc import SignalHandler

# Import metadata types - handle both relative and absolute imports
try:
    from .metadata import MetadataValidator
except ImportError:
    from quant_pulse._core.metadata import MetadataValidator

if TYPE_CHECKING:
    from quant_pulse.context import Context
    from quant_pulse._core.service_abc import Service


class HandlerRegistry:
    """
    Registry for managing signal handler classes.

    Loads handler modules once at startup and caches the handler classes.
    Returns fresh handler instances on each get_handler() call to avoid state pollution.

    This is much faster than re-importing modules on every request.
    """

    def __init__(self, logger: logging.Logger, context: Optional['Context'] = None, service_types: Optional[List[Type['Service']]] = None):
        """
        Initialize the handler registry.

        Args:
            logger: Logger instance for error reporting
            context: Context to inject into handlers
            service_types: List of registered Service types for dependency validation
        """
        self.logger = logger
        self.context = context
        self.service_types = service_types or []

        # Cache for loaded handler classes: handler_name -> handler_class
        self._handler_classes: Dict[str, Type[SignalHandler]] = {}

        # Mapping from handler_name (config key) to GUID
        self._name_to_guid: Dict[str, str] = {}

    def load_all_handlers(self, handler_names: Optional[List[str]] = None) -> None:
        """
        Load all handler classes at startup and validate dependencies.

        Args:
            handler_names: Optional list of specific handler names to load.
                          If None, discovers and loads all handlers in quant_pulse.handlers.
        """
        if handler_names:
            # Load specific handlers
            for handler_name in handler_names:
                try:
                    self._load_handler_class(handler_name)
                    self.logger.info(f"Pre-loaded handler class: {handler_name}")
                except Exception as e:
                    self.logger.error(f"Failed to pre-load handler '{handler_name}': {e}", exc_info=True)
        else:
            # Auto-discover and load all handlers
            for module_info in pkgutil.iter_modules(quant_pulse.handlers.__path__):
                handler_name = module_info.name
                if not handler_name.endswith('_signal'):
                    continue
                if handler_name in self._handler_classes:
                    continue
                try:
                    self._load_handler_class(handler_name)
                    self.logger.info(f"Pre-loaded handler class: {handler_name}")
                except Exception as e:
                    self.logger.warning(f"Failed to pre-load handler '{handler_name}': {e}")

        # Validate dependencies after all handlers are loaded
        self._validate_all_dependencies()

    def _load_handler_class(self, handler_name: str) -> Type[SignalHandler]:
        """
        Load a handler class from module (internal method).

        Args:
            handler_name: Name of the handler (e.g., 'hello_signal')

        Returns:
            Handler class (not instance)

        Raises:
            ModuleNotFoundError: If handler module cannot be found
            ValueError: If no valid SignalHandler subclass found in module
        """
        try:
            module = importlib.import_module(f'quant_pulse.handlers.{handler_name}')
        except ModuleNotFoundError as e:
            raise ModuleNotFoundError(
                f"Handler '{handler_name}' not found in quant_pulse.handlers"
            ) from e

        # Find handler class in module (must inherit from SignalHandler)
        handler_class = None
        for name in dir(module):
            cls = getattr(module, name)
            if isinstance(cls, type) and issubclass(cls, SignalHandler) and cls is not SignalHandler:
                handler_class = cls
                break

        if handler_class is None:
            raise ValueError(f"No valid SignalHandler subclass found in {module.__file__}")

        # Cache the class by handler_name
        # Metadata validation happens later in get_handler() when we have real config
        self._handler_classes[handler_name] = handler_class

        self.logger.debug(f"Loaded handler class: {handler_name} ({handler_class.__name__})")
        return handler_class

    def get_handler(self, handler_name: str, config: dict, context=None) -> Optional[SignalHandler]:
        """
        Get a handler instance (fresh instance from cached class).

        Validates metadata on first instantiation with real config.

        Args:
            handler_name: Config name for the handler (e.g., 'hello_signal')
            config: Configuration dictionary to pass to the handler
            context: Context instance (overrides self.context if provided)

        Returns:
            Fresh SignalHandler instance or None if not found
        """
        # Check if handler class is already loaded
        if handler_name not in self._handler_classes:
            # Try to load it on-demand
            try:
                self._load_handler_class(handler_name)
            except Exception as e:
                self.logger.error(f"Failed to load handler '{handler_name}': {e}")
                return None

        # Get cached class
        handler_class = self._handler_classes[handler_name]

        # Use provided context or fall back to instance variable
        ctx = context if context is not None else self.context

        try:
            # Create handler-specific logger
            handler_logger = self.logger.getChild(f"handler.{handler_name}")
            handler_instance = handler_class(config, handler_logger, ctx)

            # Validate metadata on first successful instantiation
            if handler_name not in self._name_to_guid:
                metadata = handler_instance.get_metadata()

                # Validate metadata format
                is_valid, error_msg = MetadataValidator.validate(metadata)
                if not is_valid:
                    self.logger.error(f"Invalid handler metadata for '{handler_name}': {error_msg}")
                    return None

                guid = metadata['unique_id']

                # Check for GUID collision
                for other_name, other_guid in self._name_to_guid.items():
                    if other_guid == guid:
                        self.logger.error(
                            f"Handler GUID collision: '{handler_name}' has GUID {guid} which is already "
                            f"used by '{other_name}'"
                        )
                        return None

                # Store GUID mapping
                self._name_to_guid[handler_name] = guid
                self.logger.info(
                    f"Validated handler: {handler_name} -> {metadata['name']} "
                    f"(v{metadata['version']}, id={guid[:8]}...)"
                )

            handler_instance.__enter__()  # Enter context manager
            self.logger.debug(f"Created fresh instance of {handler_name}")
            return handler_instance

        except Exception as e:
            self.logger.error(f"Failed to instantiate handler '{handler_name}': {e}", exc_info=True)
            return None

    def has_handler(self, handler_name: str) -> bool:
        """
        Check if a handler class is loaded.

        Args:
            handler_name: Config name for the handler

        Returns:
            True if handler class is cached, False otherwise
        """
        return handler_name in self._handler_classes

    def list_handlers(self) -> List[str]:
        """
        Get list of all loaded handler class names.

        Returns:
            List of handler names
        """
        return list(self._handler_classes.keys())

    def _validate_all_dependencies(self) -> None:
        """
        Validate dependencies for all loaded handlers.

        For each handler, checks that:
        1. Each dependency type is either Service or SignalHandler
        2. Service dependencies are registered in ServiceRegistry
        3. Handler dependencies are loaded in HandlerRegistry

        Handlers with missing/invalid dependencies are rejected (removed from registry).
        """
        # Import Service here to avoid circular dependency issues
        from quant_pulse._core.service_abc import Service

        # Collect handlers to reject (can't modify dict during iteration)
        handlers_to_reject = []

        for handler_name, handler_class in self._handler_classes.items():
            try:
                # Get dependencies from handler class
                required_deps = handler_class.requires()

                # Skip if no dependencies
                if not required_deps:
                    continue

                errors = []

                # Validate each dependency
                for dep_type in required_deps:
                    # Check if type is valid (Service or SignalHandler)
                    if not isinstance(dep_type, type):
                        errors.append(f"  - Invalid dependency: not a type (got {dep_type})")
                        continue

                    is_service = issubclass(dep_type, Service)
                    is_handler = issubclass(dep_type, SignalHandler)

                    if not is_service and not is_handler:
                        errors.append(
                            f"  - Invalid dependency: {dep_type.__name__} is not a Service or SignalHandler subtype"
                        )
                        continue

                    # Check if dependency is registered
                    if is_service:
                        # Check if this service type is registered
                        # Compare by class name (dynamic loading creates different class objects than static imports)
                        found = any(
                            stype.__name__ == dep_type.__name__
                            for stype in self.service_types
                        )
                        if not found:
                            errors.append(
                                f"  - Required service type not registered: {dep_type.__name__}"
                            )
                    elif is_handler:
                        # For handler dependencies, compare by class name
                        # (dynamic loading creates different class objects than static imports)
                        found = any(
                            hclass.__name__ == dep_type.__name__
                            for hclass in self._handler_classes.values()
                        )
                        if not found:
                            errors.append(
                                f"  - Required handler type not loaded: {dep_type.__name__}"
                            )

                # If there are errors, reject the handler
                if errors:
                    error_msg = (
                        f"Handler '{handler_name}' has unmet dependencies:\n" +
                        "\n".join(errors)
                    )
                    self.logger.critical(error_msg)
                    handlers_to_reject.append(handler_name)

            except Exception as e:
                self.logger.error(
                    f"Error validating dependencies for handler '{handler_name}': {e}",
                    exc_info=True
                )
                handlers_to_reject.append(handler_name)

        # Remove rejected handlers
        for handler_name in handlers_to_reject:
            if handler_name in self._handler_classes:
                del self._handler_classes[handler_name]
                self.logger.critical(f"Rejected handler '{handler_name}' due to dependency validation failure")

        # Log summary if any handlers were rejected
        if handlers_to_reject:
            self.logger.warning(
                f"Rejected {len(handlers_to_reject)} handler(s) due to dependency issues: "
                f"{', '.join(handlers_to_reject)}"
            )

    def shutdown(self) -> None:
        """
        Cleanup resources.
        """
        self._handler_classes.clear()
        self._name_to_guid.clear()
        self.logger.info("HandlerRegistry shutdown complete")
