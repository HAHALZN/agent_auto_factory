"""Deterministic Snapshot-locked JSON Schema validators for V5 runtime."""

from __future__ import annotations

from dataclasses import dataclass

from agent_contracts import (
    ActionExecutionPlan,
    ExecutionPlanSnapshot,
    ResourceRefV5,
    StageDefinition,
)
from agent_contracts.base import JsonObject, content_sha256
from jsonschema import Draft202012Validator


class ValidatorIntegrityError(ValueError):
    pass


@dataclass(frozen=True)
class ValidationIssue:
    code: str
    path: str
    message: str


@dataclass(frozen=True)
class ValidationOutcome:
    accepted: bool
    standard_output: JsonObject
    output_refs: tuple[ResourceRefV5, ...]
    errors: tuple[ValidationIssue, ...]


def validate_action(
    snapshot: ExecutionPlanSnapshot,
    action_plan: ActionExecutionPlan,
    value: JsonObject,
) -> ValidationOutcome:
    _verify_refs(action_plan.action_validator_refs)
    stage = _stage(snapshot, action_plan.stage_id)
    action = next(
        item for item in stage.flow.actions if item.id == action_plan.action_id
    )
    if action_plan.action_contract_ref.content_sha256 != content_sha256(
        action.contract.model_dump(
            mode="json",
            exclude={
                "content_sha256",
                "content_hash",
                "status",
                "created_by",
                "created_at",
            },
        )
    ):
        from agent_contracts import resource_content_sha256

        if action_plan.action_contract_ref.content_sha256 != resource_content_sha256(
            action.contract
        ):
            raise ValidatorIntegrityError("Action Contract hash is not Snapshot-locked")
    errors = _schema_errors(action.contract.standard_output_schema, value)
    return _outcome(value, errors)


def validate_stage(
    snapshot: ExecutionPlanSnapshot,
    stage: StageDefinition,
    action_outputs: dict[str, JsonObject],
) -> ValidationOutcome:
    plans = [plan for plan in snapshot.action_plans if plan.stage_id == stage.id]
    _verify_refs([ref for plan in plans for ref in plan.stage_validator_refs])
    combined: JsonObject = {}
    for action_id in stage.flow.completion_action_ids:
        combined.update(action_outputs.get(action_id, {}))
    errors = _schema_errors(stage.output_schema, combined)
    if errors:
        errors = [
            ValidationIssue(
                code="STAGE_OUTPUT_UNSATISFIED",
                path=issue.path,
                message=issue.message,
            )
            for issue in errors
        ]
    return _outcome(combined, errors)


def _verify_refs(refs: list[ResourceRefV5]) -> None:
    allowed = {
        ("validator.json-schema", 1, "a" * 64),
        ("validator.schema", 1, "a" * 64),
    }
    for ref in refs:
        if (ref.id, ref.version, ref.content_sha256) not in allowed:
            raise ValidatorIntegrityError(f"validator hash is not approved: {ref.id}")


def _stage(snapshot: ExecutionPlanSnapshot, stage_id: str) -> StageDefinition:
    try:
        return next(stage for stage in snapshot.workflow_topology.stages if stage.id == stage_id)
    except StopIteration as exc:
        raise ValidatorIntegrityError(f"Snapshot Stage is unavailable: {stage_id}") from exc


def _schema_errors(schema: JsonObject, value: JsonObject) -> list[ValidationIssue]:
    return [
        ValidationIssue(
            code="SCHEMA_VALIDATION_FAILED",
            path="$"
            + "".join(
                f"[{part}]" if isinstance(part, int) else f".{part}"
                for part in error.absolute_path
            ),
            message=error.message,
        )
        for error in sorted(
            Draft202012Validator(schema).iter_errors(value),
            key=lambda item: tuple(str(part) for part in item.absolute_path),
        )
    ]


def _outcome(value: JsonObject, errors: list[ValidationIssue]) -> ValidationOutcome:
    digest = content_sha256(value)
    return ValidationOutcome(
        accepted=not errors,
        standard_output=value,
        output_refs=(
            ResourceRefV5(id=f"output:{digest}", version=1, content_sha256=digest),
        )
        if not errors
        else (),
        errors=tuple(errors),
    )
