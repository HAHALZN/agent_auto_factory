"""Capability registry and graph validation."""

from capability_registry.errors import (
    CapabilityNotFound,
    DuplicateCapability,
    ManifestValidationError,
    RegistryError,
)
from capability_registry.manifest_validator import ManifestValidator
from capability_registry.registry import CapabilityQuery, CapabilityRegistry
from capability_registry.schema_compatibility import is_schema_compatible

__all__ = [
    "CapabilityNotFound",
    "CapabilityQuery",
    "CapabilityRegistry",
    "DuplicateCapability",
    "ManifestValidationError",
    "ManifestValidator",
    "RegistryError",
    "is_schema_compatible",
]
