from datetime import UTC, datetime
from uuid import UUID

import pytest
from agent_contracts import (
    ConfirmWorkflowCandidateRequest,
    StageFlowPatch,
    WorkflowPatch,
    WorkflowRevision,
    resource_content_sha256,
)
from algorithm_core import StageFirstAuthoringService
from algorithm_core.v5_authoring import BusinessStepIntent
from workflow_core import CandidateConflict, V5CandidateService

from algorithm.tests.test_v5_stage_first_authoring import SCHEMA_VALID, _schema


def _base() -> WorkflowRevision:
    graph = StageFirstAuthoringService().propose(
        workflow_id="review",
        name="Review",
        goal="Accepted output",
        steps=(
            BusinessStepIntent(
                key="review",
                name="Review",
                objective="Review material",
                depends_on=(),
                input_schema=_schema("request"),
                output_schema=_schema("report"),
                acceptance=(SCHEMA_VALID,),
            ),
        ),
        source_message_ids=("message-1",),
    )
    return WorkflowRevision(
        id=UUID(int=1),
        workspace_id=UUID(int=2),
        workflow_id=graph.id,
        revision=1,
        graph=graph,
        content_hash=resource_content_sha256(graph),
        created_by="designer",
        created_at=datetime(2026, 8, 12, tzinfo=UTC),
    )


def _workflow_patch(base: WorkflowRevision) -> WorkflowPatch:
    patch = WorkflowPatch(
        id=str(UUID(int=3)),
        workflow_id=base.workflow_id,
        base_revision=base.revision,
        base_content_sha256=base.content_hash,
        operations=[
            {
                "op": "replace",
                "path": "/nodes/1/stage/objective",
                "value": "Perform an independent review",
            }
        ],
        content_sha256="0" * 64,
        source_message_ids=["message-2"],
        created_by="designer",
        created_at=datetime(2026, 8, 12, tzinfo=UTC),
    )
    return patch.model_copy(update={"content_sha256": resource_content_sha256(patch)})


def test_candidate_is_stable_and_does_not_mutate_base() -> None:
    base = _base()
    candidate = V5CandidateService().propose_workflow(base, _workflow_patch(base))
    assert candidate.candidate_graph.nodes[1].kind == "STAGE"
    assert candidate.content_hash == resource_content_sha256(candidate.candidate_graph)
    assert base.graph.nodes[1].stage.objective == "Review material"  # type: ignore[union-attr]


def test_confirmation_is_hash_bound_and_creates_revision_two() -> None:
    base = _base()
    patch = _workflow_patch(base)
    service = V5CandidateService()
    candidate = service.propose_workflow(base, patch)
    request = ConfirmWorkflowCandidateRequest(
        candidate_id=candidate.candidate_id,
        base_revision=1,
        base_content_sha256=base.content_hash,
        patch_id=UUID(patch.id),
        patch_content_sha256=patch.content_sha256,
        candidate_content_sha256=candidate.content_hash,
    )
    revision = service.confirm(
        base,
        candidate,
        request,
        actor_id="designer-1",
        confirmed_at=datetime(2026, 8, 12, tzinfo=UTC),
    )
    assert revision.revision == 2
    assert revision.graph.revision == 2
    assert revision.created_from_patch_id == UUID(patch.id)
    assert revision.content_hash == resource_content_sha256(revision.graph)
    with pytest.raises(CandidateConflict, match="candidate hash mismatch"):
        service.confirm(
            base,
            candidate,
            request.model_copy(update={"candidate_content_sha256": "f" * 64}),
            actor_id="designer-1",
            confirmed_at=datetime(2026, 8, 12, tzinfo=UTC),
        )


def test_stage_flow_candidate_has_pointer_diff() -> None:
    base = _base()
    action = base.graph.nodes[1].stage.flow.actions[0]  # type: ignore[union-attr]
    changed = action.model_copy(
        update={"contract": action.contract.model_copy(update={"objective": "Review twice"})}
    )
    patch = StageFlowPatch(
        id=str(UUID(int=4)),
        workflow_id=base.workflow_id,
        stage_id=base.graph.nodes[1].id,
        base_revision=1,
        base_content_sha256=base.content_hash,
        operations=[
            {
                "op": "replace",
                "path": "/nodes/1/stage/flow/actions/0",
                "value": changed.model_dump(mode="json"),
            }
        ],
        content_sha256="0" * 64,
        source_message_ids=["message-2"],
        created_by="designer",
        created_at=datetime(2026, 8, 12, tzinfo=UTC),
    )
    patch = patch.model_copy(update={"content_sha256": resource_content_sha256(patch)})
    candidate = V5CandidateService().propose_stage_flow(base, patch)
    assert candidate.candidate_flow.actions[0].contract.objective == "Review twice"
    assert [(item.op, item.path) for item in candidate.diff] == [
        ("replace", f"/stages/{patch.stage_id}/flow")
    ]
