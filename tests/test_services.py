"""
Unit tests for ServiceRegistry
Tests service registration, retrieval, and lifecycle management
"""

import unittest
import logging

from mock_types import DummyServiceA, DummyServiceB
from quant_pulse._core.service_abc import Service
from quant_pulse._core.service_registry import ServiceRegistry, ServiceLoader


class TestServiceRegistry(unittest.TestCase):
    """Test cases for ServiceRegistry"""

    def setUp(self):
        """Set up test fixtures"""
        # Suppress log output during tests
        logging.getLogger('service.registry').setLevel(logging.CRITICAL)
        logging.getLogger('service.dummy').setLevel(logging.CRITICAL)
        logging.getLogger('service.another_dummy').setLevel(logging.CRITICAL)
        logging.getLogger('context.service').setLevel(logging.CRITICAL)

        # Create test logger
        self.test_logger = logging.getLogger('test')
        self.test_logger.setLevel(logging.CRITICAL)

    def test_two_registries_are_independent(self):
        """
        Test that ServiceRegistry is NOT a singleton: two instances are
        independent and never share services (each Context gets its own).
        """
        registry1 = ServiceRegistry()
        registry2 = ServiceRegistry()

        self.assertIsNot(registry1, registry2)

        service = DummyServiceA({}, self.test_logger)
        registry1.register('shared_name', service)

        self.assertTrue(registry1.has('shared_name'))
        self.assertFalse(registry2.has('shared_name'))

    def test_register_service(self):
        """Test registering a service"""
        registry = ServiceRegistry()
        service = DummyServiceB({'seed': 123}, self.test_logger)

        registry.register('test_service', service)

        self.assertTrue(registry.has('test_service'))
        self.assertIn('test_service', registry.list_services())

    def test_get_service(self):
        """Test retrieving a registered service"""
        registry = ServiceRegistry()
        service = DummyServiceA({'seed': 456}, self.test_logger)

        registry.register('my_service', service)
        retrieved = registry.get('my_service')

        self.assertIs(service, retrieved)
        self.assertEqual(retrieved.get_metadata()['name'], 'dummy_a')

    def test_get_nonexistent_service(self):
        """Test retrieving a service that doesn't exist"""
        registry = ServiceRegistry()

        result = registry.get('nonexistent')

        self.assertIsNone(result)

    def test_has_service(self):
        """Test checking if service exists"""
        registry = ServiceRegistry()
        service = DummyServiceA({}, self.test_logger)

        self.assertFalse(registry.has('test'))
        registry.register('test', service)
        self.assertTrue(registry.has('test'))

    def test_register_duplicate_service_raises_error(self):
        """Test that registering duplicate service name raises error"""
        registry = ServiceRegistry()
        service1 = DummyServiceA({'seed': 1}, self.test_logger)
        service2 = DummyServiceA({'seed': 2}, self.test_logger)

        registry.register('duplicate', service1)

        with self.assertRaises(RuntimeError) as context:
            registry.register('duplicate', service2)

        self.assertIn("already registered", str(context.exception))

    def test_register_empty_name_raises_error(self):
        """Test that empty service name raises error"""
        registry = ServiceRegistry()
        service = DummyServiceA({}, self.test_logger)

        with self.assertRaises(ValueError) as context:
            registry.register('', service)

        self.assertIn("cannot be empty", str(context.exception))

    def test_register_none_service_raises_error(self):
        """Test that None service raises error"""
        registry = ServiceRegistry()

        with self.assertRaises(ValueError) as context:
            registry.register('test', None)

        self.assertIn("cannot be None", str(context.exception))

    def test_register_non_service_instance_raises_error(self):
        """Test that non-Service instance raises error"""
        registry = ServiceRegistry()
        not_a_service = "just a string"

        with self.assertRaises(TypeError) as context:
            registry.register('test', not_a_service)

        self.assertIn("must be an instance of Service", str(context.exception))

    def test_unregister_service(self):
        """Test unregistering a service"""
        registry = ServiceRegistry()
        service = DummyServiceA({}, self.test_logger)

        registry.register('to_remove', service)
        self.assertTrue(registry.has('to_remove'))

        result = registry.unregister('to_remove')

        self.assertTrue(result)
        self.assertFalse(registry.has('to_remove'))

    def test_unregister_nonexistent_service(self):
        """Test unregistering a service that doesn't exist"""
        registry = ServiceRegistry()

        result = registry.unregister('nonexistent')

        self.assertFalse(result)

    def test_list_services(self):
        """Test listing all registered services"""
        registry = ServiceRegistry()
        service1 = DummyServiceA({'seed': 1}, self.test_logger)
        service2 = DummyServiceB({'value': 'test'}, self.test_logger)

        registry.register('service1', service1)
        registry.register('service2', service2)

        services = registry.list_services()

        self.assertEqual(len(services), 2)
        self.assertIn('service1', services)
        self.assertIn('service2', services)

    def test_list_services_empty(self):
        """Test listing services when registry is empty"""
        registry = ServiceRegistry()

        services = registry.list_services()

        self.assertEqual(len(services), 0)
        self.assertIsInstance(services, list)

    def test_shutdown_all(self):
        """Test shutting down all services"""
        registry = ServiceRegistry()
        service1 = DummyServiceA({'seed': 1}, self.test_logger)
        service2 = DummyServiceB({'seed': 2}, self.test_logger)

        registry.register('service1', service1)
        registry.register('service2', service2)

        registry.shutdown_all()

        # Verify shutdown was called on both services
        self.assertTrue(service1.shutdown_called)
        self.assertTrue(service2.shutdown_called)

        # Verify registry is empty
        self.assertEqual(len(registry.list_services()), 0)

    def test_shutdown_all_handles_exceptions(self):
        """Test that shutdown_all continues even if one service fails"""
        registry = ServiceRegistry()
        service1 = DummyServiceA({'seed': 1}, self.test_logger)
        service2 = DummyServiceB({'seed': 2}, self.test_logger)

        # Mock service1.shutdown to raise exception
        def failing_shutdown():
            raise Exception("Shutdown failed!")

        service1.shutdown = failing_shutdown

        registry.register('service1', service1)
        registry.register('service2', service2)

        # Should not raise exception
        registry.shutdown_all()

        # service2 should still be shutdown
        self.assertTrue(service2.shutdown_called)
        self.assertEqual(len(registry.list_services()), 0)

    def test_multiple_services_different_types(self):
        """Test registering multiple services of different types"""
        registry = ServiceRegistry()
        dummy = DummyServiceA({'seed': 789}, self.test_logger)
        another = DummyServiceB({'value': 'custom'}, self.test_logger)

        registry.register('dummy', dummy)
        registry.register('another', another)

        retrieved_dummy = registry.get('dummy')
        retrieved_another = registry.get('another')

        self.assertIsInstance(retrieved_dummy, DummyServiceA)
        self.assertIsInstance(retrieved_another, DummyServiceB)
        self.assertEqual(retrieved_another.get_value(), 'custom')

    def test_service_functionality_after_registration(self):
        """Test that services remain functional after registration"""
        registry = ServiceRegistry()
        service = DummyServiceA({'seed': 999}, self.test_logger)

        registry.register('func_test', service)
        retrieved = registry.get('func_test')

        # Service should still work
        random_num = retrieved.get_random_number()
        self.assertIsInstance(random_num, int)
        self.assertGreaterEqual(random_num, 1)
        self.assertLessEqual(random_num, 100)


class TestServiceLoader(unittest.TestCase):
    """Test cases for ServiceLoader security and subdirectory support"""

    def setUp(self):
        """Set up test fixtures"""
        # Suppress log output during tests
        self.logger = logging.getLogger('test.service_loader')
        self.logger.setLevel(logging.CRITICAL)
        logging.getLogger('context.service').setLevel(logging.CRITICAL)

        self.registry = ServiceRegistry()
        self.loader = ServiceLoader(self.logger, self.registry)

    def test_absolute_path_rejected(self):
        """Test that absolute paths are rejected for security"""
        result = self.loader.load_service(
            'test',
            '/etc/passwd',
            'SomeClass',
            {}
        )
        self.assertIsNone(result)

    def test_parent_directory_traversal_rejected(self):
        """Test that parent directory traversal (..) is rejected"""
        result = self.loader.load_service(
            'test',
            '../../../etc/passwd',
            'SomeClass',
            {}
        )
        self.assertIsNone(result)

    def test_parent_directory_in_subdirectory_rejected(self):
        """Test that .. in subdirectories is also rejected"""
        result = self.loader.load_service(
            'test',
            'exchange/../../../etc/passwd',
            'SomeClass',
            {}
        )
        self.assertIsNone(result)

    def test_current_directory_rejected(self):
        """Test that current directory (.) is rejected"""
        result = self.loader.load_service(
            'test',
            './some_service',
            'SomeClass',
            {}
        )
        self.assertIsNone(result)

    def test_current_directory_in_path_rejected(self):
        """Test that . in path components is rejected"""
        result = self.loader.load_service(
            'test',
            'exchange/./binance',
            'SomeClass',
            {}
        )
        self.assertIsNone(result)

    def test_windows_absolute_path_rejected(self):
        """Test that Windows absolute paths are rejected"""
        result = self.loader.load_service(
            'test',
            'C:\\Windows\\System32\\config',
            'SomeClass',
            {}
        )
        self.assertIsNone(result)

    def test_empty_service_module_rejected(self):
        """Test that empty service module is rejected"""
        result = self.loader.load_service(
            'test',
            '',
            'SomeClass',
            {}
        )
        self.assertIsNone(result)

    def test_none_service_module_rejected(self):
        """Test that None service module is rejected"""
        result = self.loader.load_service(
            'test',
            None,
            'SomeClass',
            {}
        )
        self.assertIsNone(result)

    def test_subdirectory_path_normalized(self):
        """Test that subdirectory paths with backslashes are normalized"""
        # This should normalize but still fail (file doesn't exist)
        # We're just testing that normalization happens without error
        result = self.loader.load_service(
            'test',
            'exchange\\nonexistent_service',  # Windows-style path
            'SomeClass',
            {}
        )
        # Should fail because file doesn't exist, not because of path format
        self.assertIsNone(result)

    def test_max_nesting_depth_exceeded(self):
        """Test that nesting beyond 3 levels is rejected"""
        result = self.loader.load_service(
            'test',
            'level1/level2/level3/level4',  # 4 levels - too deep
            'SomeClass',
            {}
        )
        self.assertIsNone(result)

    def test_max_nesting_depth_allowed(self):
        """Test that 3 levels of nesting is allowed (even if file doesn't exist)"""
        result = self.loader.load_service(
            'test',
            'blockchain/eth/data',  # 3 levels - OK
            'SomeClass',
            {}
        )
        # Should fail because file doesn't exist, not because of nesting depth
        self.assertIsNone(result)


if __name__ == '__main__':
    unittest.main()
