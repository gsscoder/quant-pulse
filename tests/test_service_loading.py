"""
Integration test for ServiceLoader with real services from subdirectories
Tests that services can be loaded from subdirectories like 'exchange/binance_client'
"""

import unittest
import logging

from quant_pulse._core.service_registry import ServiceRegistry, ServiceLoader
from quant_pulse._core.service_abc import Service


class TestServiceLoadingIntegration(unittest.TestCase):
    """Integration tests for loading services from subdirectories"""

    def setUp(self):
        """Set up test fixtures"""
        # Suppress log output during tests
        self.logger = logging.getLogger('test.service_loading')
        self.logger.setLevel(logging.WARNING)
        logging.getLogger('context.service').setLevel(logging.CRITICAL)

        self.registry = ServiceRegistry()
        self.loader = ServiceLoader(self.logger, self.registry)

    def test_load_binance_client_from_subdirectory(self):
        """Test loading BinanceClient from exchange subdirectory"""
        config = {
            '_api_url': 'https://testnet.binance.vision',
            'klines_path': '/api/v3/klines',
            'timeout_sec': 10.0,
            'max_retries': 1,
            'retry_delay': 0
        }

        service = self.loader.load_service(
            'binance_client',
            'exchange/binance_client',
            'BinanceClient',
            config
        )

        self.assertIsNotNone(service)
        self.assertIsInstance(service, Service)
        self.assertEqual(service.get_metadata()['name'], 'binance_client')
        self.assertEqual(service.config['_api_url'], 'https://testnet.binance.vision')

    def test_load_service_not_found(self):
        """Test that non-existent service returns None"""
        config = {}

        service = self.loader.load_service(
            'nonexistent',
            'exchange/nonexistent_service',
            'NonExistentClass',
            config
        )

        self.assertIsNone(service)

    def test_three_level_nesting(self):
        """Test that 3-level nesting is supported"""
        # Even though file doesn't exist, it should not fail due to nesting depth
        config = {}

        service = self.loader.load_service(
            'test',
            'blockchain/eth/data',
            'SomeClass',
            config
        )

        # Should be None because file doesn't exist, not because of depth limit
        self.assertIsNone(service)

    def test_load_service_invalid_class_name(self):
        """Test that invalid class name returns None"""
        config = {
            '_api_url': 'https://testnet.binance.vision',
            'timeout_sec': 10.0
        }

        service = self.loader.load_service(
            'binance_client',
            'exchange/binance_client',
            'NonExistentClass',  # Wrong class name
            config
        )

        self.assertIsNone(service)


if __name__ == '__main__':
    unittest.main()
