from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

import agent_contracts
import pytest
from agent_contracts import (
    ActionContract,
    ResourceRefV5,
    StageDefinition,
    StageFlowPatch,
    WorkflowCandidateView,
    WorkflowGraphV5,
    WorkflowRevision,
    resource_content_sha256,
)
from pydantic import ValidationError

HASH = "a" * 64
WORKSPACE_ID = UUID(int=1)


def _validator_ref() -> dict[str, object]:
    return {"id": "validator.schema", "version": 1, "content_sha256": HASH}


def workflow_payload() -> dict[str, object]:
    criterion = {
        "id": "schema_valid",
        "description": "Output matches the contract",
        "validator_ref": _validator_ref(),
    }
    action = {
        "id": "default_action",
        "contract": {
            "id": "default_action",
            "version": 1,
            "name": "Review",
            "objective": "Review the supplied material",
            "input_schema": {"type": "object"},
            "standard_output_schema": {"type": "object"},
            "acceptance": [criterion],
            "failure_semantics": ["Return validation errors for revision"],
            "data_classification": "INTERNAL",
        },
        "source_message_ids": ["message-1"],
    }
    stage = {
        "id": "review",
        "name": "Review",
        "objective": "Review source material",
        "input_schema": {"type": "object"},
        "output_schema": {"type": "object"},
        "acceptance": [criterion],
        "flow": {
            "actions": [action],
            "entry_action_ids": ["default_action"],
            "completion_action_ids": ["default_action"],
        },
        "source_message_ids": ["message-1"],
    }
    return {
        "id": "workflow.review",
        "revision": 1,
        "name": "Review workflow",
        "goal": {"outcome": "Accepted review", "success_measures": ["Accepted"]},
        "business_maturity": "DEFINED",
        "entrypoints": [{"id": "default", "start_node": "start"}],
        "nodes": [
            {"id": "start", "kind": "START"},
            {"id": "review", "kind": "STAGE", "stage": stage},
            {"id": "end", "kind": "END"},
        ],
        "edges": [
            {"id": "start_review", "source": "start", "target": "review"},
            {"id": "review_end", "source": "review", "target": "end"},
        ],
    }


def test_v5_resource_ref_and_workflow_contract_are_strict() -> None:
    ref = ResourceRefV5(id="workflow.review", version=1, content_sha256=HASH)
    assert ref.model_dump(mode="json") == {
        "id": "workflow.review",
        "version": 1,
        "content_sha256": HASH,
    }
    graph = WorkflowGraphV5.model_validate(workflow_payload())
    stage = next(node.stage for node in graph.nodes if node.kind == "STAGE")
    assert stage.flow.actions[0].contract.standard_output_schema == {"type": "object"}
    forbidden = {"provider", "executor", "prompt", "model_route", "capability"}
    assert forbidden.isdisjoint(ActionContract.model_fields)
    assert forbidden.isdisjoint(StageDefinition.model_fields)
    assert forbidden.isdisjoint(WorkflowGraphV5.model_fields)


def test_stage_flow_rejects_unknown_action_reference() -> None:
    payload = workflow_payload()
    stage = payload["nodes"][1]["stage"]  # type: ignore[index]
    stage["flow"]["edges"] = [  # type: ignore[index]
        {"id": "bad", "source_action_id": "missing", "target_action_id": "default_action"}
    ]
    with pytest.raises(ValidationError, match="unknown Action"):
        WorkflowGraphV5.model_validate(payload)


def test_workflow_revision_is_hash_bound_and_candidate_has_one_name() -> None:
    graph = WorkflowGraphV5.model_validate(workflow_payload())
    revision = WorkflowRevision(
        id=UUID(int=2),
        workspace_id=WORKSPACE_ID,
        workflow_id=graph.id,
        revision=graph.revision,
        graph=graph,
        content_hash=resource_content_sha256(graph),
        created_by="designer",
        created_at=datetime(2026, 8, 12, tzinfo=UTC),
    )
    assert revision.content_hash == resource_content_sha256(revision.graph)
    assert WorkflowCandidateView.__name__ == "WorkflowCandidateView"
    assert not hasattr(agent_contracts, "WorkflowCandidate")


def test_stage_flow_patch_locks_revision_hash_and_source() -> None:
    patch = StageFlowPatch.model_validate(
        {
            "id": "00000000-0000-0000-0000-000000000003",
            "workflow_id": "workflow.review",
            "stage_id": "review",
            "base_revision": 1,
            "base_content_sha256": HASH,
            "operations": [
                {
                    "op": "replace",
                    "path": "/nodes/1/stage/flow/actions/0/contract/objective",
                    "value": "Perform an independent review",
                }
            ],
            "content_sha256": "b" * 64,
            "source_message_ids": ["message-1"],
            "created_by": "designer",
            "created_at": "2026-08-12T00:00:00Z",
        }
    )
    assert patch.base_revision == 1
    assert patch.source_message_ids == ["message-1"]
