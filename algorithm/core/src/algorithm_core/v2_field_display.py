from __future__ import annotations

from collections.abc import Mapping, Sequence

from agent_contracts import FieldDisplay


def field_display(schema: Mapping[str, object], key: str) -> FieldDisplay:
    metadata = _property_metadata(schema, key)
    title = metadata.get("title")
    description = metadata.get("description")
    return FieldDisplay(
        key=key,
        label=str(title).strip() if isinstance(title, str) and title.strip() else key,
        description=(
            str(description).strip() if isinstance(description, str) and description.strip() else ""
        ),
    )


def field_displays(schema: Mapping[str, object], keys: Sequence[str]) -> list[FieldDisplay]:
    return [field_display(schema, key) for key in keys]


def output_role(schema: Mapping[str, object], key: str) -> str | None:
    role = _property_metadata(schema, key).get("x-output-role")
    return str(role) if isinstance(role, str) else None


def input_role(schema: Mapping[str, object], key: str) -> str | None:
    role = _property_metadata(schema, key).get("x-input-role")
    return str(role) if isinstance(role, str) else None


def _property_metadata(schema: Mapping[str, object], key: str) -> Mapping[str, object]:
    properties = schema.get("properties")
    if not isinstance(properties, Mapping):
        return {}
    metadata = properties.get(key)
    return metadata if isinstance(metadata, Mapping) else {}
