"""
Module metadata protocol and validation.

Defines the metadata contract for all handlers and services in the system.
"""

import re
from uuid import UUID
from typing import Protocol, TypedDict
from enum import Enum


class ModuleMetadata(TypedDict):
    """
    Generic metadata type for modules.

    Fields:
        unique_id: UUID string identifying this module (must be unique in registry)
        name: Human-readable module name (used for logging and display)
        version: Semantic version string (e.g., "1.0.0", "0.1.0")
        author: Author identifier without spaces (e.g., "koder0x", "john.doe")
    """
    unique_id: str
    name: str
    version: str
    author: str

class HandlerMetadata(ModuleMetadata):
    pass


class HandlerDescriptor(TypedDict):
    """
    Generic introspection contract for signal handlers.

    Describes what a handler's operations accept and what they return, without
    coupling to any external protocol (e.g. JSON Schema, MCP types). Consumers
    can use this to build their own protocol-specific representations.

    Fields:
        tells: One-line statement of what this signal semantically tells you
        ops: Mapping of signal_op name -> mapping of param name -> spec
            (e.g. {'analyze': {'period': {'default': 14}}})
        returns: Mapping of result field name -> one-line meaning
            (may be empty if not yet documented)
    """
    tells: str
    ops: dict[str, dict]
    returns: dict[str, str]


class HasMetadata(Protocol):
    """
    Protocol for components with discoverable metadata.

    Both Service and SignalHandler implement this protocol to provide
    standardized metadata for instrumentation and registry management.
    """
    def get_metadata(self) -> ModuleMetadata:
        """Return module metadata."""
        ...


class MetadataValidator:
    """Validator for module metadata."""

    # Semantic versioning pattern: MAJOR.MINOR.PATCH with optional pre-release/build
    VERSION_PATTERN = re.compile(
        r'^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)'
        r'(?:-((?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*)'
        r'(?:\.(?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*))*))?'
        r'(?:\+([0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*))?$'
    )

    # Author pattern: no spaces, reasonable length
    AUTHOR_PATTERN = re.compile(r'^[^\s]{1,100}$')

    @classmethod
    def validate(cls, metadata: ModuleMetadata) -> tuple[bool, str]:
        """
        Validate module metadata format.

        Args:
            metadata: Metadata dictionary to validate

        Returns:
            Tuple of (is_valid, error_message)
            If valid, error_message is empty string
        """
        # Check all required fields present
        required_fields = {'unique_id', 'name', 'version', 'author'}
        missing = required_fields - metadata.keys()
        if missing:
            return False, f"Missing required fields: {', '.join(sorted(missing))}"

        # Validate unique_id is valid UUID
        try:
            UUID(metadata['unique_id'])
        except (ValueError, AttributeError, TypeError) as e:
            return False, f"Invalid unique_id: must be valid UUID format (got '{metadata['unique_id']}')"

        # Validate name is non-empty
        if not metadata['name'] or not metadata['name'].strip():
            return False, "Invalid name: cannot be empty"

        # Validate version format (semantic versioning)
        if not cls.VERSION_PATTERN.match(metadata['version']):
            return False, (
                f"Invalid version: must follow semantic versioning (e.g., '1.0.0', '0.1.0'), "
                f"got '{metadata['version']}'"
            )

        # Validate author format (no spaces)
        if not cls.AUTHOR_PATTERN.match(metadata['author']):
            return False, (
                f"Invalid author: must not contain spaces and be 1-100 chars, "
                f"got '{metadata['author']}'"
            )

        return True, ""

    @classmethod
    def validate_descriptor(cls, descriptor: HandlerDescriptor) -> tuple[bool, str]:
        """
        Validate handler descriptor format.

        Args:
            descriptor: Descriptor dictionary to validate

        Returns:
            Tuple of (is_valid, error_message)
            If valid, error_message is empty string
        """
        # Check all required fields present
        required_fields = {'tells', 'ops', 'returns'}
        missing = required_fields - descriptor.keys()
        if missing:
            return False, f"Missing required fields: {', '.join(sorted(missing))}"

        # Validate tells is a string
        if not isinstance(descriptor['tells'], str):
            return False, f"Invalid tells: must be a string, got {type(descriptor['tells']).__name__}"

        # Validate ops is a dict of dicts
        if not isinstance(descriptor['ops'], dict):
            return False, f"Invalid ops: must be a dict, got {type(descriptor['ops']).__name__}"
        for op_name, op_spec in descriptor['ops'].items():
            if not isinstance(op_spec, dict):
                return False, (
                    f"Invalid ops['{op_name}']: must be a dict, got {type(op_spec).__name__}"
                )

        # Validate returns is a dict
        if not isinstance(descriptor['returns'], dict):
            return False, f"Invalid returns: must be a dict, got {type(descriptor['returns']).__name__}"

        return True, ""
