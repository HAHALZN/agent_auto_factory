import json
from pathlib import Path

import pytest
from agent_contracts import ExecutionPlanSnapshot
from runtime_api.v5_runtime.validators import (
    ValidatorIntegrityError,
    validate_action,
    validate_stage,
)

ROOT = Path(__file__).resolve().parents[4]
SNAPSHOT = ROOT / "tests/fixtures/top_down_v5/p3/multi-action-human-snapshot.v5.json"


def _snapshot() -> ExecutionPlanSnapshot:
    return ExecutionPlanSnapshot.model_validate(
        json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    )


def test_action_validator_returns_stable_json_paths() -> None:
    snapshot = _snapshot()
    result = validate_action(snapshot, snapshot.action_plans[0], {"wrong": "value"})
    assert result.accepted is False
    assert [error.path for error in result.errors] == ["$", "$"]


def test_action_and_stage_validators_accept_standard_outputs() -> None:
    snapshot = _snapshot()
    action = snapshot.action_plans[0]
    result = validate_action(snapshot, action, {"sources": "source-1"})
    assert result.accepted is True
    stage = snapshot.workflow_topology.stages[0]
    stage_result = validate_stage(snapshot, stage, {"synthesize_findings": {"draft": "ok"}})
    assert stage_result.accepted is True


def test_stage_validator_rejects_missing_required_action_output() -> None:
    snapshot = _snapshot()
    stage = snapshot.workflow_topology.stages[0]
    result = validate_stage(snapshot, stage, {"collect_sources": {"sources": "source-1"}})
    assert result.accepted is False
    assert result.errors[0].code == "STAGE_OUTPUT_UNSATISFIED"


def test_validator_hash_mismatch_fails_closed() -> None:
    snapshot = _snapshot()
    plan = snapshot.action_plans[0].model_copy(
        update={
            "action_validator_refs": [
                snapshot.action_plans[0].action_validator_refs[0].model_copy(
                    update={"content_sha256": "0" * 64}
                )
            ]
        }
    )
    with pytest.raises(ValidatorIntegrityError, match="validator hash"):
        validate_action(snapshot, plan, {"sources": "source-1"})
