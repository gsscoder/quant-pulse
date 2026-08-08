"""
Unit tests for HandlerRegistry dependency validation.
Tests handler loading with service and handler dependencies.

Handler discovery is now bundled-only (importlib.import_module off
quant_pulse.handlers - no filesystem signal_paths). Dummy handlers used here
aren't part of that package, so instead of writing them to disk and letting
load_all_handlers() discover them, we inject the already-loaded classes
directly into the registry's cache and drive the same dependency-validation
code path (_validate_all_dependencies) that load_all_handlers() calls.
"""

import unittest
import logging

from quant_pulse._core.handler_registry import HandlerRegistry
from quant_pulse._core.service_registry import ServiceRegistry
from mock_types import (
    DummyServiceA,
    DummyServiceB,
    DummyServiceC,
    DummyHandlerBase,
    DummyHandlerWithServiceDep,
    DummyHandlerWithHandlerDep,
    DummyHandlerWithMixedDeps,
    DummyHandlerWithMissingDeps
)


class TestHandlerRegistryDependencies(unittest.TestCase):
    """Test cases for HandlerRegistry dependency validation"""

    def setUp(self):
        """Set up test fixtures"""
        # Create logger
        self.logger = logging.getLogger('test_handler_registry')
        self.logger.setLevel(logging.CRITICAL)  # Suppress logs during tests

        # Fresh (non-singleton) ServiceRegistry instance
        self.service_registry = ServiceRegistry()

    def _inject_handlers(self, registry: HandlerRegistry, handler_classes: dict) -> None:
        """Directly populate the registry's handler class cache (bypassing module discovery)."""
        for handler_name, handler_class in handler_classes.items():
            registry._handler_classes[handler_name] = handler_class

    def test_dependencies_satisfied_mixed(self):
        """
        Test that handlers load successfully when all dependencies are satisfied.
        Tests both service and handler dependencies.
        """
        # Register required services
        service_a = DummyServiceA({}, self.logger)
        service_b = DummyServiceB({}, self.logger)

        self.service_registry.register('service_a', service_a)
        self.service_registry.register('service_b', service_b)

        # Get service types for HandlerRegistry
        service_types = self.service_registry.get_service_types()

        # Verify services are registered
        self.assertEqual(len(service_types), 2)
        self.assertIn(DummyServiceA, service_types)
        self.assertIn(DummyServiceB, service_types)

        # Create HandlerRegistry with service types
        registry = HandlerRegistry(
            logger=self.logger,
            context=None,
            service_types=service_types
        )

        self._inject_handlers(registry, {
            'dummy_base_signal': DummyHandlerBase,
            'dummy_service_dep_signal': DummyHandlerWithServiceDep,
            'dummy_handler_dep_signal': DummyHandlerWithHandlerDep,
            'dummy_mixed_deps_signal': DummyHandlerWithMixedDeps,
        })

        # Run the same dependency validation load_all_handlers() would run
        registry._validate_all_dependencies()

        # Verify all handlers were loaded successfully
        loaded_handlers = registry.list_handlers()

        self.assertEqual(len(loaded_handlers), 4,
            f"Expected 4 handlers to load, got {len(loaded_handlers)}: {loaded_handlers}")

        self.assertIn('dummy_base_signal', loaded_handlers)
        self.assertIn('dummy_service_dep_signal', loaded_handlers)
        self.assertIn('dummy_handler_dep_signal', loaded_handlers)
        self.assertIn('dummy_mixed_deps_signal', loaded_handlers)

        # Verify handlers can be retrieved
        handler_base = registry.get_handler('dummy_base_signal', {}, context=None)
        self.assertIsNotNone(handler_base)
        self.assertIsInstance(handler_base, DummyHandlerBase)
        handler_base.__exit__(None, None, None)

        handler_service_dep = registry.get_handler('dummy_service_dep_signal', {}, context=None)
        self.assertIsNotNone(handler_service_dep)
        self.assertIsInstance(handler_service_dep, DummyHandlerWithServiceDep)
        handler_service_dep.__exit__(None, None, None)

        handler_handler_dep = registry.get_handler('dummy_handler_dep_signal', {}, context=None)
        self.assertIsNotNone(handler_handler_dep)
        self.assertIsInstance(handler_handler_dep, DummyHandlerWithHandlerDep)
        handler_handler_dep.__exit__(None, None, None)

        handler_mixed_deps = registry.get_handler('dummy_mixed_deps_signal', {}, context=None)
        self.assertIsNotNone(handler_mixed_deps)
        self.assertIsInstance(handler_mixed_deps, DummyHandlerWithMixedDeps)
        handler_mixed_deps.__exit__(None, None, None)

    def test_dependencies_not_satisfied_mixed(self):
        """
        Test that handlers are rejected when dependencies are not satisfied.
        Tests both missing service and missing handler dependencies.
        """
        # Register only DummyServiceA (DummyServiceB and DummyServiceC are missing)
        service_a = DummyServiceA({}, self.logger)
        self.service_registry.register('service_a', service_a)

        # Get service types for HandlerRegistry
        service_types = self.service_registry.get_service_types()

        # Verify only one service is registered
        self.assertEqual(len(service_types), 1)
        self.assertIn(DummyServiceA, service_types)

        # Create HandlerRegistry with service types
        registry = HandlerRegistry(
            logger=self.logger,
            context=None,
            service_types=service_types
        )

        self._inject_handlers(registry, {
            'dummy_base_signal': DummyHandlerBase,
            'dummy_missing_deps_signal': DummyHandlerWithMissingDeps,
            'dummy_mixed_deps_signal': DummyHandlerWithMixedDeps,
        })

        # Run validation (should reject handlers with missing dependencies)
        registry._validate_all_dependencies()

        # Verify only DummyHandlerBase loaded (others should be rejected)
        loaded_handlers = registry.list_handlers()

        # DummyHandlerBase: no dependencies -> should load
        # DummyHandlerWithMissingDeps: requires DummyServiceC (not registered) -> should be rejected
        # DummyHandlerWithMixedDeps: requires DummyServiceB (not registered) -> should be rejected

        self.assertEqual(len(loaded_handlers), 1,
            f"Expected 1 handler to load, got {len(loaded_handlers)}: {loaded_handlers}")

        self.assertIn('dummy_base_signal', loaded_handlers)
        self.assertNotIn('dummy_missing_deps_signal', loaded_handlers)
        self.assertNotIn('dummy_mixed_deps_signal', loaded_handlers)

        # Verify base handler can be retrieved
        handler_base = registry.get_handler('dummy_base_signal', {}, context=None)
        self.assertIsNotNone(handler_base)
        handler_base.__exit__(None, None, None)

        # Verify rejected handlers are not in registry
        # Note: We don't call get_handler() on rejected handlers because it would
        # trigger on-demand loading which bypasses validation.
        # The important check is that they're not in the loaded handlers list.
        self.assertFalse(registry.has_handler('dummy_missing_deps_signal'),
            "Handler with missing dependencies should not be in registry")

        self.assertFalse(registry.has_handler('dummy_mixed_deps_signal'),
            "Handler with missing service dependency should not be in registry")


if __name__ == '__main__':
    unittest.main()
