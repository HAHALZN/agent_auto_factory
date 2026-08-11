from datetime import UTC, datetime

import pytest
from agent_contracts import (
    BusinessStageNodeV4,
    BusinessStageSpec,
    EndNodeV4,
    HumanTaskTemplate,
    InitializeGraphOperation,
    StageExecutionPolicy,
    StartNodeV4,
    WorkflowEdgeV4,
    WorkflowEntrypointV4,
    WorkflowGraphV4,
    WorkflowNodeKindV4,
)
from pydantic import TypeAdapter, ValidationError
from workflow_core import applied_revision, build_graph_patch, initial_revision


def stage_node(stage_id: str = "stage_one") -> BusinessStageNodeV4:
    return BusinessStageNodeV4(
        id=stage_id,
        stage=BusinessStageSpec(
            id=stage_id,
            name="业务步骤",
            objective="完成业务步骤",
            output_schema={"type": "object"},
            execution_policy=StageExecutionPolicy(),
            human_task_template=HumanTaskTemplate(title="人工完成"),
            source_message_ids=["message-1"],
            requirement_revision=1,
        ),
    )


def graph() -> WorkflowGraphV4:
    return WorkflowGraphV4(
        id="hybrid-workflow",
        revision=1,
        name="Hybrid Workflow",
        entrypoints=[WorkflowEntrypointV4(id="main", start_node="start")],
        nodes=[StartNodeV4(id="start"), stage_node(), EndNodeV4(id="end")],
        edges=[
            WorkflowEdgeV4(id="edge_1", source="start", target="stage_one"),
            WorkflowEdgeV4(id="edge_2", source="stage_one", target="end"),
        ],
    )


def test_v4_has_exactly_six_discriminated_top_level_kinds() -> None:
    assert {item.value for item in WorkflowNodeKindV4} == {
        "START",
        "END",
        "BUSINESS_STAGE",
        "ROUTER",
        "JOIN",
        "HUMAN_GATE",
    }
    with pytest.raises(ValidationError):
        TypeAdapter(WorkflowGraphV4).validate_python(
            {**graph().model_dump(mode="json"), "schema_version": "workflow.graph.v3"}
        )


def test_v4_stage_cannot_disable_hybrid_fallback() -> None:
    with pytest.raises(ValidationError, match="AUTO_WITH_HUMAN_FALLBACK"):
        BusinessStageNodeV4(
            id="stage_one",
            stage=stage_node().stage.model_copy(
                update={
                    "execution_policy": StageExecutionPolicy(
                        mode="AUTO", max_automation_attempts=3
                    )
                }
            ),
        )


def test_revision_zero_patch_confirmation_checks_hash_and_creates_revision_one() -> None:
    committed = initial_revision(session_id="session-1", actor_id="user-1")
    patch = build_graph_patch(
        session_id="session-1",
        base_revision=0,
        operations=[InitializeGraphOperation(graph=graph())],
        message_id="message-1",
    )
    revision, applied = applied_revision(
        committed,
        patch,
        actor_id="user-1",
        expected_hash=patch.patch_sha256,
    )
    assert revision.revision == 1
    assert revision.graph is not None
    assert applied.status.value == "APPLIED"
    assert revision.created_at <= datetime.now(UTC)
