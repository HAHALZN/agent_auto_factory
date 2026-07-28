from __future__ import annotations

import json
from pathlib import Path, PurePath

from agent_contracts.base import JsonObject
from agent_sdk.db.models import Artifact
from jsonschema import Draft202012Validator

from runtime_api.errors import InvalidRunRequest

SCHEMA_ROOT = Path(__file__).resolve().parents[5] / "contracts" / "schemas"


def validate_entrypoint_input(
    schema_ref: str,
    value: JsonObject,
    artifacts: list[Artifact],
) -> JsonObject:
    if artifacts:
        raise InvalidRunRequest(
            "generic entrypoints must declare artifact binding in a reviewed runtime adapter"
        )
    schema = resolve_schema(schema_ref)
    errors = sorted(
        Draft202012Validator(schema).iter_errors(value),
        key=lambda item: str(list(item.path)),
    )
    if errors:
        raise InvalidRunRequest(f"entrypoint input validation failed: {errors[0].message}")
    return value


def validate_entrypoint_output(schema_ref: str, state: JsonObject) -> JsonObject:
    candidate = state.get("result", state)
    if not isinstance(candidate, dict):
        raise ValueError("entrypoint output must be an object")
    schema = resolve_schema(schema_ref)
    errors = sorted(
        Draft202012Validator(schema).iter_errors(candidate),
        key=lambda item: str(list(item.path)),
    )
    if errors:
        raise ValueError(f"entrypoint output validation failed: {errors[0].message}")
    return candidate


def resolve_schema(schema_ref: str) -> JsonObject:
    filename = PurePath(schema_ref).name
    if not filename or filename != schema_ref.removeprefix("schemas/"):
        raise InvalidRunRequest("schema_ref must reference a trusted top-level schema")
    path = SCHEMA_ROOT / filename
    if not path.is_file():
        raise InvalidRunRequest(f"runtime has no trusted schema resolver for {schema_ref}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise InvalidRunRequest("trusted schema document is not an object")
    return payload
