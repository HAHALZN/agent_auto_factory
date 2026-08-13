from __future__ import annotations

import json
from pathlib import Path

from agent_contracts import ResourceRefV5, WorkflowGraphV5
from algorithm_core import derive_capability_requirement

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_REVISION_REF = ResourceRefV5(
    id="11111111-1111-4111-8111-111111111111",
    version=1,
    content_sha256="a" * 64,
)


def _contract():
    graph = WorkflowGraphV5.model_validate_json(
        (ROOT / "tests/fixtures/top_down_v5/p2/multi-action-human-workflow.v5.json").read_text()
    )
    stage = next(node.stage for node in graph.nodes if node.kind == "STAGE")
    return stage.flow.actions[0].contract


def test_requirement_is_derived_from_contract_not_action_display_name() -> None:
    action_contract = _contract()
    renamed = action_contract.model_copy(update={"name": "Unrelated display label"})
    original = derive_capability_requirement(
        action_contract,
        workflow_revision_ref=WORKFLOW_REVISION_REF,
        stage_id="review",
        non_functional_constraints={"timeout_seconds": 30, "minimum_reliability": 0.99},
    )
    changed = derive_capability_requirement(
        renamed,
        workflow_revision_ref=WORKFLOW_REVISION_REF,
        stage_id="review",
        non_functional_constraints={"timeout_seconds": 30, "minimum_reliability": 0.99},
    )

    assert changed.required_semantics == original.required_semantics
    assert changed.compatibility["input_schema"] == action_contract.input_schema
    assert changed.compatibility["standard_output_schema"] == action_contract.standard_output_schema
    assert changed.compatibility["acceptance"] == [
        item.model_dump(mode="json") for item in action_contract.acceptance
    ]
    assert changed.risk_constraints["data_classification"] == action_contract.data_classification
    assert "provider" not in json.dumps(changed.model_dump(mode="json")).casefold()


def test_schema_or_risk_change_changes_requirement_hash() -> None:
    contract = _contract()
    original = derive_capability_requirement(
        contract,
        workflow_revision_ref=WORKFLOW_REVISION_REF,
        stage_id="review",
        non_functional_constraints={},
    )
    changed = derive_capability_requirement(
        contract.model_copy(update={"risk_tags": ["external-transfer"]}),
        workflow_revision_ref=WORKFLOW_REVISION_REF,
        stage_id="review",
        non_functional_constraints={},
    )
    assert changed.content_sha256 != original.content_sha256
