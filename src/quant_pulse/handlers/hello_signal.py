"""
Hello Signal Handler
Sample handler that demonstrates the signal handler architecture

Example config.yaml:
hello_signal:
  mood: happy

Example request (via -r/--request):
{"subject": "Fabric"}
"""

from quant_pulse._core.handler_abc import Outcome, DetailedOutcome, SignalHandler, OutcomeError
import logging
from datetime import datetime, timezone
from typing import Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from quant_pulse.context import Context


class HelloSignal(SignalHandler):
    """Sample handler that returns a greeting outcome"""

    def __init__(self, config: dict, logger: logging.Logger, context: 'Context'):
        super().__init__(config, logger, context)
        self._config = config
        self.logger = logger
        self._ctx = context

        # Define the supported targets for this handler
        self._supported_targets = ['test', 'smpl']
        # Define the supported signal operations for this handler
        self._supported_ops = ['greet']

    def __enter__(self):
        """
        Enter context manager
        Returns:
            self
        """
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Exit context manager"""
        return False
    
    def get_metadata(self):
        """Return module metadata."""
        return {
            'unique_id': 'dbc4b9e4-24cb-4c3c-9c17-4bf135b4ba14',
            'name': 'hello',
            'version': '0.1.0',
            'author': 'koder0x'
        }

    def _validate_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Optional[Outcome]:
        # Check target and operation support
        if target.lower() not in self._supported_targets:
            return self._invalid_target(f"Unsupported target: '{target}'")

        if signal_op.lower() not in self._supported_ops:
            return self._invalid_op(f"Unsupported operation: '{signal_op}'")

        # Validate config has required 'mood' parameter
        if not self._config or 'mood' not in self._config:
            return Outcome(
                result=None,
                computation=self.get_metadata()['name'],
                errors={OutcomeError.INVALID_CONFIG.value: "Missing required config parameter: 'mood'"}
            )

        mood = self._config['mood'].lower()
        if mood not in ['happy', 'normal']:
            return Outcome(
                result=None,
                computation=self.get_metadata()['name'],
                errors={OutcomeError.INVALID_CONFIG.value: f"Invalid mood value: '{mood}'"}
            )

        # Validate request has required 'subject' parameter
        if not request or 'subject' not in request:
            return self._invalid_req("Missing required request parameter: 'subject'")

        return None

    def _compute_signal_impl(self, target: str, signal_op: str, request: Optional[dict]) -> Outcome:
        try:
            # Access config from self._config (validation already done in validate())
            mood = self._config['mood'].lower()
            is_happy = (mood == 'happy')

            # Get subject from request
            subject = request['subject']

            # Determine result and build greeting message
            result = 'HAPPY_GREET' if is_happy else 'NORMAL_GREET'

            # Simple emoji selection based on mood
            face = ':)' if is_happy else ':|'

            # Build greeting message
            greet_msg = f"Hi, {subject}! {face}" if is_happy else f"Hello, {subject}. {face}"

            computation = f"{self.get_metadata()['name']}/{signal_op}"

            # Build details
            details = {
                'greet_message': greet_msg,
                'mood': mood
            }

            return DetailedOutcome(
                result=result,
                computation=computation,
                errors=[],
                details=details
            )

        except Exception as e:
            return DetailedOutcome(
                result=None,
                computation=computation,
                errors={OutcomeError.HANDLER_ERROR: str(e)},
                details={}
            )
