"""
Mock types for testing handler and service dependencies.

This module provides dummy handlers and services that can be used
across different test files to test dependency validation, loading, etc.
"""

import logging
from typing import Optional, List, Type, Union
import random

from quant_pulse._core.handler_abc import Outcome, SignalHandler
from quant_pulse._core.service_abc import Service


# =============================================================================
# Mock HTTP response
# =============================================================================

class MockResponse:
    """
    Minimal stand-in for a `requests.Response`, for monkeypatching a
    client's `self._session.get` in exchange-client unit tests.
    """

    def __init__(self, json_data, status_code: int = 200):
        self._json_data = json_data
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            import requests
            raise requests.exceptions.HTTPError(f"HTTP {self.status_code}")

    def json(self):
        return self._json_data


# =============================================================================
# Dummy Services
# =============================================================================

class DummyServiceA(Service):
    """Test service A - no dependencies"""

    def __init__(self, config: dict, parent_logger: logging.Logger, injected_deps=None):
        super().__init__(config, parent_logger, injected_deps=injected_deps)
        self.random_seed = config.get('seed', 42)
        self._random = random.Random(self.random_seed)
        self.initialized_called = False
        self.shutdown_called = False

    def get_metadata(self):
        return {
            'unique_id': '58037344-ccfe-4d34-9907-6416deae1402',
            'name': 'dummy_a',
            'version': '0.1.0',
            'author': 'koder0x'
        }

    def get_random_number(self) -> int:
        """Return a random number between 1 and 100"""
        return self._random.randint(1, 100)

    def initialize(self) -> None:
        super().initialize()
        self.initialized_called = True

    def shutdown(self) -> None:
        super().shutdown()
        self.shutdown_called = True


class DummyServiceB(Service):
    """Test service B - no dependencies"""

    def __init__(self, config: dict, parent_logger: logging.Logger, injected_deps=None):
        super().__init__(config, parent_logger, injected_deps=injected_deps)
        self.value = config.get('value', 'default')
        self.initialized_called = False
        self.shutdown_called = False

    def get_metadata(self):
        return {
            'unique_id': 'a654fc72-76d3-4094-90bb-e189761dece0',
            'name': 'dummy_b',
            'version': '0.1.0',
            'author': 'koder0x'
        }

    def get_value(self) -> str:
        return self.value

    def initialize(self) -> None:
        super().initialize()
        self.initialized_called = True

    def shutdown(self) -> None:
        super().shutdown()
        self.shutdown_called = True


class DummyServiceC(Service):
    """Test service C - depends on DummyServiceA"""

    @staticmethod
    def requires() -> List[Type[Service]]:
        return [DummyServiceA]

    def get_metadata(self):
        return {
            'unique_id': 'c3c3c3c3-0000-0000-0000-000000000003',
            'name': 'dummy_service_c',
            'version': '0.1.0',
            'author': 'test'
        }


# =============================================================================
# Dummy Handlers
# =============================================================================

class DummyHandlerBase(SignalHandler):
    """Base dummy handler - no dependencies"""

    def __init__(self, config: dict, logger: logging.Logger, context):
        super().__init__(config, logger, context)
        self._config = config
        self.logger = logger
        self._ctx = context

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return False

    def get_metadata(self):
        return {
            'unique_id': 'aaaa1111-0000-0000-0000-000000000001',
            'name': 'dummy_handler_base',
            'version': '0.1.0',
            'author': 'test'
        }

    def _validate_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Optional[Outcome]:
        return None

    def _compute_signal_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Outcome:
        return Outcome(result="BASE", computation=self.get_metadata()['name'])


class DummyHandlerWithServiceDep(SignalHandler):
    """Dummy handler that depends on DummyServiceA"""

    @staticmethod
    def requires() -> List[Type[Union[Service, SignalHandler]]]:
        return [DummyServiceA]

    def __init__(self, config: dict, logger: logging.Logger, context):
        super().__init__(config, logger, context)
        self._config = config
        self.logger = logger
        self._ctx = context

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return False

    def get_metadata(self):
        return {
            'unique_id': 'bbbb2222-0000-0000-0000-000000000002',
            'name': 'dummy_handler_service_dep',
            'version': '0.1.0',
            'author': 'test'
        }

    def _validate_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Optional[Outcome]:
        return None

    def _compute_signal_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Outcome:
        return Outcome(result="SERVICE_DEP", computation=self.get_metadata()['name'])


class DummyHandlerWithHandlerDep(SignalHandler):
    """Dummy handler that depends on DummyHandlerBase"""

    @staticmethod
    def requires() -> List[Type[Union[Service, SignalHandler]]]:
        return [DummyHandlerBase]

    def __init__(self, config: dict, logger: logging.Logger, context):
        super().__init__(config, logger, context)
        self._config = config
        self.logger = logger
        self._ctx = context

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return False

    def get_metadata(self):
        return {
            'unique_id': 'cccc3333-0000-0000-0000-000000000003',
            'name': 'dummy_handler_handler_dep',
            'version': '0.1.0',
            'author': 'test'
        }

    def _validate_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Optional[Outcome]:
        return None

    def _compute_signal_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Outcome:
        return Outcome(result="HANDLER_DEP", computation=self.get_metadata()['name'])


class DummyHandlerWithMixedDeps(SignalHandler):
    """Dummy handler that depends on both service and handler"""

    @staticmethod
    def requires() -> List[Type[Union[Service, SignalHandler]]]:
        return [DummyServiceA, DummyServiceB, DummyHandlerBase]

    def __init__(self, config: dict, logger: logging.Logger, context):
        super().__init__(config, logger, context)
        self._config = config
        self.logger = logger
        self._ctx = context

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return False

    def get_metadata(self):
        return {
            'unique_id': 'dddd4444-0000-0000-0000-000000000004',
            'name': 'dummy_handler_mixed_deps',
            'version': '0.1.0',
            'author': 'test'
        }

    def _validate_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Optional[Outcome]:
        return None

    def _compute_signal_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Outcome:
        return Outcome(result="MIXED_DEP", computation=self.get_metadata()['name'])


class DummyHandlerWithMissingDeps(SignalHandler):
    """Dummy handler that depends on unregistered service"""

    @staticmethod
    def requires() -> List[Type[Union[Service, SignalHandler]]]:
        # DummyServiceC won't be registered in tests
        return [DummyServiceC]

    def __init__(self, config: dict, logger: logging.Logger, context):
        super().__init__(config, logger, context)
        self._config = config
        self.logger = logger
        self._ctx = context

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return False

    def get_metadata(self):
        return {
            'unique_id': 'eeee5555-0000-0000-0000-000000000005',
            'name': 'dummy_handler_missing_deps',
            'version': '0.1.0',
            'author': 'test'
        }

    def _validate_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Optional[Outcome]:
        return None

    def _compute_signal_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Outcome:
        return Outcome(result="MISSING_DEP", computation=self.get_metadata()['name'])
