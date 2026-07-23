from __future__ import annotations

from typing import Any

JsonSchema = dict[str, Any]


def resolve_schema_port(schema: JsonSchema, port: str) -> JsonSchema:
    """Resolve a dot-separated property port against an object JSON Schema."""
    if port in {"", "input", "output"}:
        return schema
    current = schema
    for part in port.split("."):
        properties = current.get("properties")
        if not isinstance(properties, dict) or part not in properties:
            raise KeyError(f"schema port does not exist: {port}")
        child = properties[part]
        if not isinstance(child, dict):
            raise TypeError(f"schema port is not an object schema: {port}")
        current = child
    return current


def is_schema_compatible(source: JsonSchema, target: JsonSchema) -> tuple[bool, list[str]]:
    """Conservatively determine whether source values satisfy a target schema.

    This intentionally rejects ambiguous unions and unconstrained source schemas.
    Semantic ranking is never permitted to override this result.
    """
    errors: list[str] = []
    _compare(source, target, path="$", errors=errors)
    return not errors, errors


def _compare(source: JsonSchema, target: JsonSchema, *, path: str, errors: list[str]) -> None:
    source_type = source.get("type")
    target_type = target.get("type")
    if target_type and not source_type:
        errors.append(f"{path}: source type is unconstrained, target requires {target_type}")
        return
    if source_type and target_type and not _type_subset(source_type, target_type):
        errors.append(f"{path}: source type {source_type} is not compatible with {target_type}")
        return

    if target_type == "object":
        source_properties = source.get("properties", {})
        target_properties = target.get("properties", {})
        if not isinstance(source_properties, dict) or not isinstance(target_properties, dict):
            errors.append(f"{path}: invalid object properties")
            return
        for required_name in target.get("required", []):
            if required_name not in source_properties:
                errors.append(f"{path}: source does not provide required property {required_name}")
        for name, target_child in target_properties.items():
            source_child = source_properties.get(name)
            if source_child is None:
                continue
            if isinstance(source_child, dict) and isinstance(target_child, dict):
                _compare(source_child, target_child, path=f"{path}.{name}", errors=errors)

    if target_type == "array":
        source_items = source.get("items")
        target_items = target.get("items")
        if isinstance(target_items, dict):
            if not isinstance(source_items, dict):
                errors.append(f"{path}: source array items are unconstrained")
            else:
                _compare(source_items, target_items, path=f"{path}[]", errors=errors)

    target_enum = target.get("enum")
    source_enum = source.get("enum")
    if isinstance(target_enum, list):
        if not isinstance(source_enum, list) or not set(source_enum).issubset(set(target_enum)):
            errors.append(f"{path}: source enum is not a subset of target enum")


def _type_subset(source_type: Any, target_type: Any) -> bool:
    source_types = {source_type} if isinstance(source_type, str) else set(source_type or [])
    target_types = {target_type} if isinstance(target_type, str) else set(target_type or [])
    return bool(source_types) and source_types.issubset(target_types)
