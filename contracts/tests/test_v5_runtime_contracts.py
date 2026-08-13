from agent_contracts import (
    ActionExecution,
    ClaimHumanTaskV5Request,
    CreateWorkflowRunV5Request,
    HumanTaskV5,
    Invocation,
    LockedProviderExecutionRequest,
    RuntimeDebuggerV5View,
    SubmitHumanTaskV5Request,
)


def test_run_creation_embeds_snapshot_and_has_no_catalog() -> None:
    assert "snapshot" in CreateWorkflowRunV5Request.model_fields
    assert "catalog" not in CreateWorkflowRunV5Request.model_fields
    assert "provider_candidates" not in CreateWorkflowRunV5Request.model_fields


def test_runtime_lifecycle_and_task_mutations_are_versioned() -> None:
    assert "version" in ActionExecution.model_fields
    assert "candidate_ordinal" in Invocation.model_fields
    assert "governance_decision_id" in Invocation.model_fields
    assert {"expected_version", "idempotency_key"} == set(
        ClaimHumanTaskV5Request.model_fields
    )
    assert {"submission_id", "expected_version"} <= set(SubmitHumanTaskV5Request.model_fields)
    assert "workflow_topology" in RuntimeDebuggerV5View.model_fields


def test_human_work_and_gate_decision_have_disjoint_identity_fields() -> None:
    assert {"action_execution_id", "action_id", "gate_id", "kind"} <= set(
        HumanTaskV5.model_fields
    )
    assert "catalog" not in LockedProviderExecutionRequest.model_fields
