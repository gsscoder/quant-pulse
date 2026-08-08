import logging
import types
from pathlib import Path
from abc import ABC, abstractmethod
from typing import Optional, Dict, List, Type

from quant_pulse._core.metadata import ModuleMetadata


class Service(ABC):
    """
    Base class for all services.
    """

    def __init__(self, config: dict, parent_logger: logging.Logger, injected_deps: Dict[Type['Service'], 'Service'] = None):
        """
        Initialize the service with configuration and parent logger.

        Args:
            config: Service configuration dictionary
            parent_logger: Parent logger for creating service-specific child logger
            injected_deps: Pre-injected dependencies (provided by ServiceLoader)
        """
        self.config = config
        # Get metadata for logging and identification
        metadata = self.get_metadata()
        # Create service-specific child logger
        # Ensures proper logger hierarchy: root -> service.{name}
        self.logger = parent_logger.getChild(f"service.{metadata['name']}")
        self._initialized = False
        # Dependencies injected by ServiceLoader (available in subclass __init__)
        self._dependencies: Dict[Type['Service'], 'Service'] = injected_deps or {}

    @property
    def dependencies(self) -> types.MappingProxyType:
        """
        Read-only, immutable view of injected service dependencies.

        Returns:
            MappingProxyType (read-only dict) mapping service types to service instances.
            Attempts to modify will raise TypeError.

        Example:
            exchange_client = None
            for dep_type, dep_instance in service.dependencies.items():
                if isinstance(dep_instance, ExchangeClient):
                    exchange_client = dep_instance
        """
        return types.MappingProxyType(self._dependencies)

    @abstractmethod
    def get_metadata(self) -> ModuleMetadata:
        """
        Return module metadata.

        Must return a dictionary with:
        - unique_id: UUID string (unique in registry)
        - name: Human-readable module name
        - version: Semantic version (e.g., "1.0.0")
        - author: Author identifier without spaces
        """
        pass

    @staticmethod
    def requires() -> List[Type['Service']]:
        """
        Declare service type dependencies.

        Override this method to specify which service types this service needs.
        The framework will validate that services listed in _using config match these types.

        Returns:
            List of Service subclass types required by this service

        Example:
            @staticmethod
            def requires() -> List[Type[Service]]:
                return [ExchangeClient, CacheManager]
        """
        return []

    def _get_dependency(self, dep_type: Type['Service']) -> Optional['Service']:
        """
        Retrieve an injected dependency by type.

        Args:
            dep_type: The service type to retrieve (e.g., ExchangeClient)

        Returns:
            Service instance if found, None otherwise

        Example:
            exchange = self._get_dependency(ExchangeClient)
            cache = self._get_dependency(CacheManager)
        """
        return self._dependencies.get(dep_type)

    def initialize(self) -> None:
        """
        Initialize the service (optional hook).

        Called once when the service is loaded by the core.
        Use this for:
        - Establishing connections
        - Validating configuration
        - Warming up caches

        Override this if your service needs initialization.
        """
        self._initialized = True
        metadata = self.get_metadata()
        self.logger.info(f"Service '{metadata['name']}' initialized")
    
    def shutdown(self) -> None:
        """
        Cleanup resources (optional hook).

        Called when the framework is shutting down.
        Use this for:
        - Closing connections
        - Flushing buffers
        - Releasing resources

        Override this if your service needs cleanup.
        """
        self._initialized = False
        metadata = self.get_metadata()
        self.logger.info(f"Service '{metadata['name']}' shutdown")
    
    def __repr__(self) -> str:
        metadata = self.get_metadata()
        return f"<{self.__class__.__name__}(name='{metadata['name']}', id={metadata['unique_id'][:8]}...)>"
