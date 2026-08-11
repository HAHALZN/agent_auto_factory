from __future__ import annotations

import pytest
from agent_contracts import (
    BusinessStageSpec,
    HumanTaskRequest,
    HumanTaskSubmission,
    StageExecutionMode,
    StageExecutionPolicy,
    StageExecutionResult,
    StageFailureAction,
    StageFailureCategory,
    WorkflowGraph,
    WorkflowGraphV3,
    WorkflowNode,
    WorkflowNodeKind,
)
from pydantic import ValidationError


def test_human_stage_automatically_gets_a_task_template() -> None:
    stage = BusinessStageSpec(
        id="contract_review",
        name="合同审核",
        objective="审核合同并给出结构化结果",
        execution_policy=StageExecutionPolicy(mode=StageExecutionMode.HUMAN),
    )

    assert stage.execution_policy.max_automation_attempts == 0
    assert stage.human_task_template is not None
    assert stage.human_task_template.title == "合同审核"


def test_policy_failure_cannot_be_configured_to_dispatch_human() -> None:
    with pytest.raises(ValidationError, match="POLICY_FAILURE"):
        StageExecutionPolicy(
            failure_actions={
                StageFailureCategory.POLICY_FAILURE: (
                    StageFailureAction.DISPATCH_HUMAN_TASK
                )
            }
        )


def test_business_stage_node_requires_contract() -> None:
    with pytest.raises(ValidationError, match="stage contract"):
        WorkflowNode(id="review", kind=WorkflowNodeKind.BUSINESS_STAGE)


def test_agent_delegation_contract_has_no_assignee_field() -> None:
    request = HumanTaskRequest(
        objective="判断候选合同",
        input={"candidate_ids": ["a", "b"]},
        output_schema={"type": "object"},
    )

    assert "assignee" not in request.model_dump()
    with pytest.raises(ValidationError):
        HumanTaskRequest.model_validate(
            {**request.model_dump(), "assignee": "some-user"}
        )


def test_stage_result_and_submission_keep_task_and_standard_output_identity() -> None:
    submission = HumanTaskSubmission(
        task_id="task-1",
        submission_id="submission-1",
        output={"approved": True},
    )
    result = StageExecutionResult(
        stage_id="contract_review",
        node_id="contract_review",
        attempt=0,
        status="WAITING_EXTERNAL",
        human_task_id=submission.task_id,
    )

    assert result.human_task_id == "task-1"
    assert result.standard_output is None


def test_workflow_graph_v3_requires_business_stage() -> None:
    with pytest.raises(ValidationError, match="business_stage"):
        WorkflowGraphV3(
            id="missing-stage",
            name="Missing stage",
            entrypoints=[{"id": "main", "start_node": "start"}],
            nodes=[
                {"id": "start", "kind": "start"},
                {"id": "end", "kind": "end"},
            ],
            edges=[{"id": "done", "source": "start", "target": "end"}],
        )

    with pytest.raises(ValidationError, match="business_stage"):
        WorkflowGraph(
            schema_version="workflow.graph.v3",
            id="missing-stage-base-contract",
            name="Missing stage",
            entrypoints=[{"id": "main", "start_node": "start"}],
            nodes=[
                {"id": "start", "kind": "start"},
                {"id": "end", "kind": "end"},
            ],
            edges=[{"id": "done", "source": "start", "target": "end"}],
        )
