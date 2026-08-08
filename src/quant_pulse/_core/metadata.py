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
