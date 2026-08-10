from uuid import UUID

import pytest
from agent_sdk.db.models import WorkflowRunRecord
from runtime_api.debugger import checkpoint_state, checkpoints


def _run() -> WorkflowRunRecord:
    return WorkflowRunRecord(
        id=UUID("00000000-0000-0000-0000-000000000010"),
        workspace_id=UUID("00000000-0000-0000-0000-000000000001"),
        release_id=UUID("00000000-0000-0000-0000-000000000002"),
        graph_id="graph-v3",
        graph_version="3.0.0",
        entrypoint_id="main",
        status="WAITING_USER",
        input={},
        trace_id="trace-v3",
        thread_id="thread-v3",
        compiler_version="graph-factory-v3",
        execution_request={},
        checkpoint={
            "history": [
                {
                    "checkpoint_id": "checkpoint-1",
                    "node_id": "work",
                    "step": 1,
                    "created_at": "2026-08-05T00:00:00+00:00",
                    "values": {
                        "result": "ok",
                        "api_token": "must-not-leak",
                        "nested": {"password": "must-not-leak"},
                    },
                }
            ]
        },
        waiting_node_id="approval",
        created_by="tester",
    )


def test_checkpoint_list_and_state_are_projected_and_redacted() -> None:
    run = _run()
    listing = checkpoints(run)
    state = checkpoint_state(run, "checkpoint-1")
    expected_redaction = "[" + "REDACTED]"

    assert listing.checkpoints[0].node_id == "work"
    assert state.values["result"] == "ok"
    assert state.values["api_token"] == expected_redaction
    assert state.values["nested"] == {"password": expected_redaction}


def test_unknown_checkpoint_is_not_exposed() -> None:
    with pytest.raises(KeyError, match="checkpoint"):
        checkpoint_state(_run(), "other-workspace-checkpoint")
