"""
Minimal tests for service dependency resolution (topological sort)

Run with: python -m pytest test_service_dependencies.py -v
"""

import unittest
import logging

from quant_pulse import Context
from quant_pulse.errors import ConfigError


class TestServiceDependencyResolution(unittest.TestCase):
    """Test automatic service dependency ordering"""

    def setUp(self):
        """Set up test logger"""
        self.logger = logging.getLogger("test")
        self.logger.setLevel(logging.CRITICAL)  # Suppress logs during tests

    def test_1_automatic_dependency_reordering(self):
        """
        Test 1: Services in wrong order are automatically reordered correctly

        Config has: [cache, ohlcv, client]
        Expected: [cache, client, ohlcv] (dependencies first)
        """
        services = {
            'cache_manager': {
                '_service': 'cache',
                '_binding': 'CacheManager'
            },
            'ohlcv_hyperliquid': {  # Depends on hyperliquid_client (listed AFTER)
                '_service': 'exchange/data_providers',
                '_binding': 'OHLCVFetcher',
                '_using': ['hyperliquid_client', 'cache_manager']
            },
            'hyperliquid_client': {  # Should be loaded BEFORE ohlcv
                '_service': 'exchange/hyperliquid_client',
                '_binding': 'HyperliquidClient'
            }
        }

        # Test the topological sort method directly (no full initialization)
        ctx = Context.__new__(Context)

        sorted_names = ctx._topological_sort_services(services)

        # Verify correct order: dependencies come first
        # cache_manager has no deps, can be first or second
        # hyperliquid_client has no deps, can be first or second
        # ohlcv_hyperliquid depends on both, MUST be last
        self.assertEqual(sorted_names[-1], 'ohlcv_hyperliquid',
                        "ohlcv_hyperliquid should be last (has dependencies)")

        # Verify all services present
        self.assertEqual(set(sorted_names), {'cache_manager', 'hyperliquid_client', 'ohlcv_hyperliquid'})

        # Verify dependencies come before dependents
        cache_idx = sorted_names.index('cache_manager')
        client_idx = sorted_names.index('hyperliquid_client')
        ohlcv_idx = sorted_names.index('ohlcv_hyperliquid')

        self.assertLess(cache_idx, ohlcv_idx,
                       "cache_manager must come before ohlcv_hyperliquid")
        self.assertLess(client_idx, ohlcv_idx,
                       "hyperliquid_client must come before ohlcv_hyperliquid")

        print(f"[PASS] Test 1: Auto-reordered to {sorted_names}")

    def test_2_circular_dependency_detection(self):
        """
        Test 2: Circular dependencies are detected and raise clear error

        A -> B -> C -> A (circular)
        """
        services = {
            'service_a': {
                '_service': 'cache',
                '_binding': 'CacheManager',
                '_using': ['service_c']  # A depends on C
            },
            'service_b': {
                '_service': 'cache',
                '_binding': 'CacheManager',
                '_using': ['service_a']  # B depends on A
            },
            'service_c': {
                '_service': 'cache',
                '_binding': 'CacheManager',
                '_using': ['service_b']  # C depends on B -> CIRCULAR!
            }
        }

        ctx = Context.__new__(Context)

        # Should raise ConfigError with "Circular dependency" message
        with self.assertRaises(ConfigError) as context:
            ctx._topological_sort_services(services)

        error_msg = str(context.exception)
        self.assertIn('Circular dependency', error_msg,
                     "Error should mention circular dependency")

        print(f"[PASS] Test 2: Circular dependency detected: {error_msg}")

    def test_3_missing_dependency_detection(self):
        """
        Test 3: Missing dependencies are detected and raise clear error

        Service depends on 'missing_service' which doesn't exist
        """
        services = {
            'cache_manager': {
                '_service': 'cache',
                '_binding': 'CacheManager'
            },
            'ohlcv_hyperliquid': {
                '_service': 'exchange/data_providers',
                '_binding': 'OHLCVFetcher',
                '_using': ['missing_service', 'cache_manager']  # Missing!
            }
        }

        ctx = Context.__new__(Context)

        # Should raise ConfigError with "not configured" message
        with self.assertRaises(ConfigError) as context:
            ctx._topological_sort_services(services)

        error_msg = str(context.exception)
        self.assertIn('missing_service', error_msg,
                     "Error should mention the missing service name")
        self.assertIn('not configured', error_msg,
                     "Error should indicate service is not configured")

        print(f"[PASS] Test 3: Missing dependency detected: {error_msg}")


if __name__ == '__main__':
    # Run tests with verbose output
    unittest.main(verbosity=2)
