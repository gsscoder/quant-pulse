"""
Unit tests for service dependency validation.
Tests the _using config and requires() method integration.
"""

import unittest
import logging
from typing import List, Type

from quant_pulse._core.service_registry import ServiceRegistry, ServiceLoader
from quant_pulse._core.service_abc import Service


class BaseService(Service):
    """Base test service"""
    def get_metadata(self):
        return {
            'unique_id': 'a1b2c3d4-0000-0000-0000-000000000001',
            'name': 'base_service',
            'version': '0.1.0',
            'author': 'koder0x'
        }


class DependentService(Service):
    """Service that requires BaseService"""
    def get_metadata(self):
        return {
            'unique_id': 'a1b2c3d4-0000-0000-0000-000000000002',
            'name': 'dependent_service',
            'version': '0.1.0',
            'author': 'koder0x'
        }

    @staticmethod
    def requires() -> List[Type[Service]]:
        return [BaseService]


class MultipleDepsService(Service):
    """Service that requires multiple dependencies"""
    def get_metadata(self):
        return {
            'unique_id': 'a1b2c3d4-0000-0000-0000-000000000003',
            'name': 'multiple_deps_service',
            'version': '0.1.0',
            'author': 'koder0x'
        }

    @staticmethod
    def requires() -> List[Type[Service]]:
        return [BaseService, DependentService]


class TestDependencyValidation(unittest.TestCase):
    """Test cases for dependency validation"""

    def setUp(self):
        """Set up test fixtures"""
        # Suppress log output during tests
        logging.getLogger('service.registry').setLevel(logging.CRITICAL)
        logging.getLogger('context.service').setLevel(logging.CRITICAL)
        logging.getLogger('test').setLevel(logging.CRITICAL)

        # Create test logger and a fresh (non-singleton) registry
        self.test_logger = logging.getLogger('test')
        self.registry = ServiceRegistry()

    def test_service_without_dependencies(self):
        """Test service with no dependencies loads successfully"""
        base_svc = BaseService({}, self.test_logger)
        self.assertEqual(base_svc.requires(), [])

    def test_service_with_dependencies_declared(self):
        """Test service correctly declares dependencies"""
        deps = DependentService.requires()
        self.assertEqual(len(deps), 1)
        self.assertEqual(deps[0], BaseService)

    def test_multiple_dependencies_declared(self):
        """Test service with multiple dependencies"""
        deps = MultipleDepsService.requires()
        self.assertEqual(len(deps), 2)
        self.assertIn(BaseService, deps)
        self.assertIn(DependentService, deps)

    def test_dependency_count_validation(self):
        """Test validation fails when dependency count doesn't match"""
        loader = ServiceLoader(self.test_logger, self.registry)

        # Create a mock service class that requires 2 dependencies
        class TwoDepsService(Service):
            def get_metadata(self):
                return {
                    'unique_id': 'a1b2c3d4-0000-0000-0000-000000000004',
                    'name': 'two_deps',
                    'version': '0.1.0',
                    'author': 'koder0x'
                }

            @staticmethod
            def requires():
                return [BaseService, DependentService]

        # Validation should fail - provides 1, needs 2
        result = loader._validate_dependencies('test_svc', TwoDepsService, ['base'])
        self.assertFalse(result)

    def test_dependency_service_not_found(self):
        """Test validation fails when required service doesn't exist"""
        loader = ServiceLoader(self.test_logger, self.registry)

        # Validation should fail - service 'nonexistent' not in registry
        result = loader._validate_dependencies('test_svc', DependentService, ['nonexistent'])
        self.assertFalse(result)

    def test_dependency_type_mismatch(self):
        """Test validation fails when service type doesn't match"""
        loader = ServiceLoader(self.test_logger, self.registry)

        # Register wrong type of service
        wrong_type = DependentService({}, self.test_logger)
        self.registry.register('wrong', wrong_type)

        # Validation should fail - requires BaseService, got DependentService
        result = loader._validate_dependencies('test_svc', DependentService, ['wrong'])
        self.assertFalse(result)

    def test_dependency_self_reference_validation(self):
        """Test validation fails when service tries to depend on same type"""
        loader = ServiceLoader(self.test_logger, self.registry)

        # Register a BaseService instance
        base = BaseService({}, self.test_logger)
        self.registry.register('base1', base)

        # Create service that requires its own type
        class SelfRefService(BaseService):
            def get_metadata(self):
                return {
                    'unique_id': 'a1b2c3d4-0000-0000-0000-000000000005',
                    'name': 'self_ref',
                    'version': '0.1.0',
                    'author': 'test'
                }

            @staticmethod
            def requires():
                return [BaseService]

        # Validation should fail - self-reference
        result = loader._validate_dependencies('self_ref', SelfRefService, ['base1'])
        self.assertFalse(result)

    def test_successful_dependency_validation(self):
        """Test validation succeeds when all dependencies are correct"""
        loader = ServiceLoader(self.test_logger, self.registry)

        # Register correct dependency
        base = BaseService({}, self.test_logger)
        self.registry.register('base', base)

        # Validation should succeed
        result = loader._validate_dependencies('dependent', DependentService, ['base'])
        self.assertTrue(result)

    def test_multiple_dependencies_validation_success(self):
        """Test validation succeeds with multiple correct dependencies"""
        loader = ServiceLoader(self.test_logger, self.registry)

        # Register both dependencies
        base = BaseService({}, self.test_logger)
        dependent = DependentService({}, self.test_logger)
        self.registry.register('base', base)
        self.registry.register('dependent', dependent)

        # Validation should succeed
        result = loader._validate_dependencies('multi', MultipleDepsService, ['base', 'dependent'])
        self.assertTrue(result)

    def test_no_dependencies_validation_always_passes(self):
        """Test that services with no dependencies always pass validation"""
        loader = ServiceLoader(self.test_logger, self.registry)

        # Service with no requirements should always pass, even with empty _using
        result = loader._validate_dependencies('base', BaseService, [])
        self.assertTrue(result)


if __name__ == '__main__':
    unittest.main()
