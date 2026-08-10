"""
Unit tests for the HandlerDescriptor introspection contract.

Covers the default get_descriptor() derivation on SignalHandler (from
generate_input() + docstring), subclass overrides, and MetadataValidator
validation of malformed descriptors.
"""

import logging
import unittest
from typing import List, Optional

from quant_pulse._core.handler_abc import HandlerInput, Outcome, SignalHandler
from quant_pulse._core.metadata import HandlerDescriptor, MetadataValidator
from quant_pulse.handlers.atr_signal import ATRSignal
from quant_pulse.handlers.rsi_signal import RSISignal
from quant_pulse.handlers.supertrend_signal import SupertrendSignal


class DummyDescriptorHandler(SignalHandler):
    """Tells you whether the dummy signal is up or down"""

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
            'unique_id': 'dddd0001-0000-0000-0000-000000000001',
            'name': 'dummy_descriptor_handler',
            'version': '0.1.0',
            'author': 'test'
        }

    def generate_input(self) -> List[HandlerInput]:
        return [
            HandlerInput(target='BTC', signal_op='analyze', request={'period': 14}),
            HandlerInput(target='ETH', signal_op='trend', request={'window': 20, 'smooth': True}),
        ]

    def _validate_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Optional[Outcome]:
        return None

    def _compute_signal_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Outcome:
        return Outcome(result="DUMMY", computation=self.get_metadata()['name'])


class DummyNoDocstringHandler(SignalHandler):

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
            'unique_id': 'dddd0002-0000-0000-0000-000000000002',
            'name': 'dummy_no_docstring_handler',
            'version': '0.1.0',
            'author': 'test'
        }

    def _validate_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Optional[Outcome]:
        return None

    def _compute_signal_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Outcome:
        return Outcome(result="DUMMY", computation=self.get_metadata()['name'])


class DummyOverriddenDescriptorHandler(SignalHandler):
    """Docstring that must NOT be used once get_descriptor() is overridden"""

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
            'unique_id': 'dddd0003-0000-0000-0000-000000000003',
            'name': 'dummy_overridden_descriptor_handler',
            'version': '0.1.0',
            'author': 'test'
        }

    def get_descriptor(self) -> HandlerDescriptor:
        return HandlerDescriptor(
            tells="Custom hand-authored description",
            ops={'custom_op': {'foo': {'default': 1, 'type': 'int'}}},
            returns={'signal': 'The custom computed signal'}
        )

    def generate_input(self) -> List[HandlerInput]:
        # Present but should be ignored since get_descriptor() is overridden.
        return [HandlerInput(target='BTC', signal_op='should_not_appear', request={})]

    def _validate_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Optional[Outcome]:
        return None

    def _compute_signal_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Outcome:
        return Outcome(result="DUMMY", computation=self.get_metadata()['name'])


class TestDefaultDescriptorDerivation(unittest.TestCase):
    """Test the default get_descriptor() implementation on SignalHandler."""

    def setUp(self):
        self.logger = logging.getLogger('test_handler_descriptor')
        self.logger.setLevel(logging.CRITICAL)

    def test_default_descriptor_shape(self):
        handler = DummyDescriptorHandler({}, self.logger, None)
        descriptor = handler.get_descriptor()

        self.assertIsInstance(descriptor, dict)
        self.assertEqual(
            set(descriptor.keys()), {'tells', 'ops', 'returns'}
        )

    def test_default_descriptor_tells_from_docstring(self):
        handler = DummyDescriptorHandler({}, self.logger, None)
        descriptor = handler.get_descriptor()

        self.assertEqual(
            descriptor['tells'], "Tells you whether the dummy signal is up or down"
        )

    def test_default_descriptor_ops_derived_from_generate_input(self):
        handler = DummyDescriptorHandler({}, self.logger, None)
        descriptor = handler.get_descriptor()

        self.assertEqual(set(descriptor['ops'].keys()), {'analyze', 'trend'})
        self.assertEqual(descriptor['ops']['analyze'], {'period': {'default': 14}})
        self.assertEqual(
            descriptor['ops']['trend'],
            {'window': {'default': 20}, 'smooth': {'default': True}}
        )

    def test_default_descriptor_returns_is_empty(self):
        handler = DummyDescriptorHandler({}, self.logger, None)
        descriptor = handler.get_descriptor()

        self.assertEqual(descriptor['returns'], {})

    def test_default_descriptor_no_docstring_falls_back_to_empty_tells(self):
        handler = DummyNoDocstringHandler({}, self.logger, None)
        descriptor = handler.get_descriptor()

        self.assertEqual(descriptor['tells'], "")
        self.assertEqual(descriptor['ops'], {})
        self.assertEqual(descriptor['returns'], {})

    def test_default_descriptor_is_valid(self):
        handler = DummyDescriptorHandler({}, self.logger, None)
        descriptor = handler.get_descriptor()

        is_valid, error_msg = MetadataValidator.validate_descriptor(descriptor)
        self.assertTrue(is_valid, error_msg)
        self.assertEqual(error_msg, "")


class TestDescriptorOverride(unittest.TestCase):
    """Test that subclasses can fully override get_descriptor()."""

    def setUp(self):
        self.logger = logging.getLogger('test_handler_descriptor')
        self.logger.setLevel(logging.CRITICAL)

    def test_override_wins_over_default_logic(self):
        handler = DummyOverriddenDescriptorHandler({}, self.logger, None)
        descriptor = handler.get_descriptor()

        self.assertEqual(descriptor['tells'], "Custom hand-authored description")
        self.assertEqual(
            descriptor['ops'], {'custom_op': {'foo': {'default': 1, 'type': 'int'}}}
        )
        self.assertEqual(descriptor['returns'], {'signal': 'The custom computed signal'})

        # Confirm the default derivation (from generate_input/docstring) was not used.
        self.assertNotIn('should_not_appear', descriptor['ops'])


class TestHandlerDescriptorValidation(unittest.TestCase):
    """Test MetadataValidator.validate_descriptor() against malformed descriptors."""

    def test_valid_descriptor_passes(self):
        descriptor = HandlerDescriptor(
            tells="Something",
            ops={'op': {'param': {'default': 1}}},
            returns={'field': 'meaning'}
        )
        is_valid, error_msg = MetadataValidator.validate_descriptor(descriptor)
        self.assertTrue(is_valid)
        self.assertEqual(error_msg, "")

    def test_missing_field_fails(self):
        descriptor = {'tells': 'Something', 'ops': {}}
        is_valid, error_msg = MetadataValidator.validate_descriptor(descriptor)
        self.assertFalse(is_valid)
        self.assertIn('returns', error_msg)

    def test_wrong_type_for_tells_fails(self):
        descriptor = {'tells': 123, 'ops': {}, 'returns': {}}
        is_valid, error_msg = MetadataValidator.validate_descriptor(descriptor)
        self.assertFalse(is_valid)
        self.assertIn('tells', error_msg)

    def test_wrong_type_for_ops_fails(self):
        descriptor = {'tells': 'Something', 'ops': ['not', 'a', 'dict'], 'returns': {}}
        is_valid, error_msg = MetadataValidator.validate_descriptor(descriptor)
        self.assertFalse(is_valid)
        self.assertIn('ops', error_msg)

    def test_wrong_type_for_op_spec_fails(self):
        descriptor = {'tells': 'Something', 'ops': {'op': 'not_a_dict'}, 'returns': {}}
        is_valid, error_msg = MetadataValidator.validate_descriptor(descriptor)
        self.assertFalse(is_valid)
        self.assertIn("ops['op']", error_msg)

    def test_wrong_type_for_returns_fails(self):
        descriptor = {'tells': 'Something', 'ops': {}, 'returns': ['not', 'a', 'dict']}
        is_valid, error_msg = MetadataValidator.validate_descriptor(descriptor)
        self.assertFalse(is_valid)
        self.assertIn('returns', error_msg)


class TestRichDescriptorsMatchValidation(unittest.TestCase):
    """
    Drift-detection tests: each hand-authored rich descriptor's declared
    'default' values must actually pass the handler's own _validate_impl().
    Catches a descriptor lying about what the real validator accepts.
    """

    def setUp(self):
        self.logger = logging.getLogger('test_handler_descriptor')
        self.logger.setLevel(logging.CRITICAL)

    def _assert_descriptor_defaults_are_valid(self, handler: SignalHandler, target: str):
        descriptor = handler.get_descriptor()

        is_valid, error_msg = MetadataValidator.validate_descriptor(descriptor)
        self.assertTrue(is_valid, error_msg)

        for signal_op, params in descriptor['ops'].items():
            request = {param: spec['default'] for param, spec in params.items()}
            outcome = handler._validate_impl(target, signal_op, request)
            self.assertIsNone(
                outcome,
                f"Descriptor defaults for op '{signal_op}' failed _validate_impl: "
                f"{outcome.errors if outcome else None}"
            )

    def test_rsi_descriptor_defaults_pass_validation(self):
        handler = RSISignal({'ohlcv_service': 'binance_ohlcv'}, self.logger, None)
        self._assert_descriptor_defaults_are_valid(handler, target='BTC/USDT')

    def test_atr_descriptor_defaults_pass_validation(self):
        handler = ATRSignal({'ohlcv_service': 'binance_ohlcv'}, self.logger, None)
        self._assert_descriptor_defaults_are_valid(handler, target='BTC/USDT')

    def test_supertrend_descriptor_defaults_pass_validation(self):
        handler = SupertrendSignal(
            {'ohlcv_service': 'binance_ohlcv', 'atr_signal': 'atr_binance'},
            self.logger,
            None,
        )
        self._assert_descriptor_defaults_are_valid(handler, target='BTC/USDT')


if __name__ == '__main__':
    unittest.main()
