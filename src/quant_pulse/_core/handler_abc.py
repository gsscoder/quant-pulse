"""
Handler abstractions and outcome types.
Base classes for signal handlers - no heavy dependencies.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, List, Optional, TYPE_CHECKING, Type, Union, NamedTuple
from enum import Enum
import logging

if TYPE_CHECKING:
    from quant_pulse.context import Context
    from quant_pulse._core.service_abc import Service

# Import metadata types - handle both relative and absolute imports
try:
    from .metadata import HandlerMetadata, HandlerDescriptor
except ImportError:
    from quant_pulse._core.metadata import HandlerMetadata, HandlerDescriptor


class OutcomeError(Enum):
    PROCESSOR_ERROR = 'PROCESSOR_ERROR' # Problem in SignalProcessor
    HANDLER_ERROR = 'HANDLER_ERROR' # Problem in a given SignalHandler implementation
    INVALID_CONFIG = 'INVALID_CONFIG' # Misconfiguration problem
    INVALID_TARGET = 'INVALID_TARGET' # Invalid SignalHandler target
    INVALID_OPERATION = 'INVALID_OPERATION' # Invalid SignalHandler operation
    INVALID_REQUEST = 'INVALID_REQUEST' # Invalid SignalHandler request parameter


@dataclass
class Outcome:
    """
    Represents the outcome of a signal calculation.
    Simplified version with core fields and errors.

    Note: result is the native computed value (dict/list/etc) - never serialized.
    """
    result: Optional[Any]  # Signal result (native Python object)
    computation: str  # Name of the handler or the triggered computation (if multiple are handled)
    target: Optional[str] = None # Target of signal computation request
    computed_at: Optional[str] = None  # Timestamp when signal was computed (set by Context)
    errors: dict[str, str] = None  # Dictionary of error messages (empty if no errors)

    def __post_init__(self):
        if self.errors is None:
            self.errors = {}
        # result can be None for error outcomes
        if not self.computation or self.computation.isspace():
            raise ValueError("computation cannot be empty")


class HandlerInput(NamedTuple):
    """Input parameters for handler verification"""
    target: str
    signal_op: str
    request: Optional[dict]


@dataclass
class DetailedOutcome(Outcome):
    """
    Extended outcome with additional diagnostic information.
    Inherits from Outcome and adds detail tracking.
    """
    details: dict[str, str] = None  # Dictionary with optional computation details

    def __post_init__(self):
        super().__post_init__()
        if self.details is None:
            self.details = {}


class SignalHandler(ABC):
    """
    Abstract base class defining the interface that all signal handlers must implement.
    This ensures handlers follow a consistent contract for validation and signal computation.

    Uses Template Method Pattern to enforce input consistency between validate() and compute_signal().
    Subclasses implement _validate_impl() and _compute_signal_impl() instead of validate() and compute_signal().

    Handlers should store config in __init__ as self._config, logger as self.logger,
    and context as self._ctx.

    Infrastructure access:
    - Services (data, cache, etc.): self._ctx.get_service()
    - Runtime capabilities (signal composition): self._ctx.get_signal_handler(profile).compute_signal()
    """

    def __init__(self, config: dict, logger: logging.Logger, context: 'Context'):
        """
        Initialize the handler with configuration, logger, and context.

        Args:
            config: Handler configuration from config file (store as self._config)
            logger: Logger instance for this handler (store as self.logger)
            context: Context for infrastructure access (store as self._ctx)
        """
        self._validated_inputs = None

    @abstractmethod
    def __enter__(self):
        """
        Enter context manager
        Called when handler is instantiated with 'with' statement
        Returns:
            self
        """
        pass

    @abstractmethod
    def __exit__(self, exc_type, exc_val, exc_tb):
        """
        Exit context manager
        Called when leaving 'with' block for cleanup
        Args:
            exc_type: Exception type if an exception occurred
            exc_val: Exception value if an exception occurred
            exc_tb: Exception traceback if an exception occurred
        Returns:
            False to propagate exceptions, True to suppress them
        """
        pass

    @abstractmethod
    def get_metadata(self) -> HandlerMetadata:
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
    def requires() -> List[Type[Union['Service', 'SignalHandler']]]:
        """
        Declare handler and service type dependencies (DIRECT dependencies only).

        Override this method to specify which handler/service types this handler needs.
        The framework will validate that all types listed are registered in the system.

        Important:
        - List only DIRECT dependencies (1 level)
        - Dependencies must be Service or SignalHandler subclass types
        - Framework validates types are registered at handler load time
        - Wrong name in config is developer's bug (fails at runtime, not validated here)

        Returns:
            List of Service or SignalHandler subclass types required by this handler

        Example:
            @staticmethod
            def requires() -> List[Type[Union[Service, SignalHandler]]]:
                return [RSISignal, MASignal, CacheManager]
        """
        return []

    def validate(self, target: str, signal_op: str, request: Optional[dict]) -> Optional[Outcome]:
        """
        FRAMEWORK METHOD - DO NOT OVERRIDE

        Validates inputs and stores them for verification in compute_signal().
        Subclasses implement _validate_impl() instead.

        Args:
            target: The target (e.g., 'BTC', 'Overall_Market')
            signal_op: The signal operation
            request: Request data (runtime parameters)
        Returns:
            None if validation passes, Outcome with error details if validation fails
        """
        # Store inputs for verification in compute_signal()
        self._validated_inputs = (target, signal_op, request)

        # Call subclass validation implementation
        return self._validate_impl(target, signal_op, request)

    def compute_signal(self, target: str, signal_op: str, request: Optional[dict]) -> Outcome:
        """
        FRAMEWORK METHOD - DO NOT OVERRIDE

        Verifies inputs match those from validate(), then computes signal.
        Subclasses implement _compute_signal_impl() instead.

        Args:
            target: The target (e.g., 'BTC', 'Overall_Market')
            signal_op: The signal operation
            request: Request data (runtime parameters)
        Returns:
            Outcome object with result, errors, and details
        Raises:
            RuntimeError: If inputs don't match those used in validate()
        """
        # Verify inputs match those from validate()
        current_inputs = (target, signal_op, request)
        if self._validated_inputs != current_inputs:
            metadata = self.get_metadata()
            raise RuntimeError(
                f"[{metadata['name']}] Input mismatch between validate() and compute_signal(). "
                f"validate() called with {self._validated_inputs}, "
                f"compute_signal() called with {current_inputs}. "
                f"This indicates a framework bug or incorrect handler usage."
            )

        # Call subclass computation implementation
        return self._compute_signal_impl(target, signal_op, request)

    def generate_input(self) -> list[HandlerInput]:
        """
        Generate valid input combinations for handler verification (doctor --verify-handlers).

        Override this method to provide test inputs that will be used to verify the handler
        works correctly. The 'doctor' subcommand uses these inputs to test all configured
        handler profiles.

        Each HandlerInput should contain:
        - target: The target (e.g., 'BTC', 'Overall_Market')
        - signal_op: The signal operation to test
        - request: Optional request data (runtime parameters)

        Returns:
            List of HandlerInput tuples with valid test parameters.
            Empty list means handler cannot be verified (warning will be displayed).

        Examples:
            # Single test case
            return [HandlerInput(target='BTC', signal_op='analyze', request=None)]

            # Multiple test cases with different parameters
            return [
                HandlerInput(target='BTC', signal_op='analyze', request=None),
                HandlerInput(target='ETH', signal_op='analyze', request={'period': 20}),
                HandlerInput(target='SOL', signal_op='analyze', request={'threshold': 0.5}),
            ]

            # No verification possible (handler will show warning)
            return []
        """
        return []

    def get_descriptor(self) -> HandlerDescriptor:
        """
        Return a generic, protocol-agnostic description of what this handler's
        operations accept and what they return.

        Default implementation derives a thin descriptor from generate_input():
        - tells: first line of the handler's class docstring (empty string if none)
        - ops: {signal_op: {param: {'default': value}, ...}, ...} built from each
          HandlerInput's request dict returned by generate_input()
        - returns: empty dict (not yet documented at this level)

        Override this method to provide a richer, hand-authored descriptor.

        Returns:
            HandlerDescriptor with tells, ops, and returns
        """
        tells = (self.__doc__ or "").strip().split("\n")[0]

        ops: dict[str, dict] = {}
        for handler_input in self.generate_input():
            request = handler_input.request or {}
            ops[handler_input.signal_op] = {
                param: {'default': value} for param, value in request.items()
            }

        return HandlerDescriptor(tells=tells, ops=ops, returns={})

    @abstractmethod
    def _validate_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Optional[Outcome]:
        """
        IMPLEMENT THIS: Validation logic for your signal handler

        Validate if this handler supports the given target, operation, and request.

        Args:
            target: The target (e.g., 'BTC', 'Overall_Market')
            signal_op: The signal operation
            request: Request data (runtime parameters)
        Returns:
            None if validation passes, Outcome with error details if validation fails
        """
        pass

    @abstractmethod
    def _compute_signal_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Outcome:
        """
        IMPLEMENT THIS: Signal computation logic for your signal handler

        Compute the signal for the given target and signal operation.

        Args:
            target: The target (e.g., 'BTC', 'Overall_Market')
            signal_op: The signal operation
            request: Request data (runtime parameters)
        Returns:
            Outcome object with result, errors, and details

        """
        pass

    ###########################
    # Error results builders
    ###########################

    def _error(self, message: str) -> Outcome:
        return Outcome(
            result=None,
            computation=self.get_metadata()['name'],
            errors={OutcomeError.HANDLER_ERROR.value: message}
        )

    def _invalid_target(self, message: str) -> Outcome:
        return Outcome(
            result=None,
            computation=self.get_metadata()['name'],
            errors={OutcomeError.INVALID_TARGET.value: message}
        )
    
    def _invalid_op(self, message: str) -> Outcome:
        return Outcome(
            result=None,
            computation=self.get_metadata()['name'],
            errors={OutcomeError.INVALID_OPERATION.value: message}
        )

    def _invalid_req(self, message: str) -> Outcome:
        return Outcome(
            result=None,
            computation=self.get_metadata()['name'],
            errors={OutcomeError.INVALID_REQUEST.value: message}
        )
