import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import pytest
from agent_contracts import (
    ClaimHumanTaskV5Request,
    CreateWorkflowRunV5Request,
    ExecutionPlanSnapshot,
    ResolutionOutcome,
    ResourceRefV5,
    SubmitHumanTaskV5Request,
    WorkflowReleaseV5,
    resource_content_sha256,
)
from runtime_api.v5_runtime import (
    RuntimeConflict,
    V5LangGraphRuntimeAdapter,
    V5RuntimeEngine,
)

ROOT = Path(__file__).resolve().parents[4] / "tests/fixtures/top_down_v5/p3"
NOW = datetime(2026, 8, 12, tzinfo=UTC)
WORKSPACE = UUID("00000000-0000-0000-0000-000000000001")
OPERATOR = UUID("00000000-0000-0000-0000-000000000077")


def _inputs(kind: str = "multi") -> tuple[ExecutionPlanSnapshot, WorkflowReleaseV5]:
    if kind == "multi":
        snapshot_name = "multi-action-human-snapshot.v5.json"
        release_name = "multi-action-human-release.v5.json"
    else:
        from control_api.v5_release_compiler import build_v5_release_package

        from backend.scripts.generate_v5_p3_fixtures import (
            ACTOR_ID,
            confirmed_candidate,
            revision,
        )
        from backend.scripts.generate_v5_p3_fixtures import (
            NOW as FIXTURE_NOW,
        )
        from backend.tests.unit.v5_p3_helpers import publish_request

        source = revision("human-gate-workflow.v5.json")
        candidate = confirmed_candidate("human-gate-workflow.v5.json")
        package = build_v5_release_package(
            source,
            candidate,
            publish_request("human-gate-workflow.v5.json"),
            compiler_version="5.0.0",
            published_by=ACTOR_ID,
            published_at=FIXTURE_NOW,
        )
        return package.snapshot, package.release
    return (
        ExecutionPlanSnapshot.model_validate(
            json.loads((ROOT / snapshot_name).read_text(encoding="utf-8"))
        ),
        WorkflowReleaseV5.model_validate(
            json.loads((ROOT / release_name).read_text(encoding="utf-8"))
        ),
    )


def _create(engine: V5RuntimeEngine, kind: str = "multi"):  # type: ignore[no-untyped-def]
    snapshot, release = _inputs(kind)
    entry_input = {"query": "human workflow"} if kind == "multi" else {"request": "publish"}
    return engine.create_run(
        CreateWorkflowRunV5Request(
            workspace_id=WORKSPACE,
            release_ref=ResourceRefV5(
                id=str(release.id),
                version=release.version,
                content_sha256=release.manifest_hash,
            ),
            snapshot=snapshot,
            input=entry_input,
            idempotency_key=f"run-{kind}",
        ),
        actor_id=OPERATOR,
    )


def _active_task(engine: V5RuntimeEngine, run_id: UUID):  # type: ignore[no-untyped-def]
    return next(
        task for task in engine.list_tasks(run_id) if task.status not in {"COMPLETED", "CANCELLED"}
    )


def _complete(engine: V5RuntimeEngine, run_id: UUID, output: dict[str, object], submission: str):
    task = _active_task(engine, run_id)
    task = engine.claim_task(
        task.id,
        ClaimHumanTaskV5Request(
            expected_version=task.version,
            idempotency_key=f"claim-{submission}",
        ),
        actor_id=OPERATOR,
    )
    return engine.submit_task(
        task.id,
        SubmitHumanTaskV5Request(
            submission_id=submission,
            expected_version=task.version,
            output=output,
        ),
        actor_id=OPERATOR,
    )


def test_langgraph_is_only_the_top_level_domain_coordinator_adapter() -> None:
    engine = V5RuntimeEngine(clock=lambda: NOW)
    assert isinstance(engine.langgraph, V5LangGraphRuntimeAdapter)
    assert set(engine.langgraph.compiled.get_graph().nodes) == {
        "__start__",
        "v5_domain_coordinator",
        "__end__",
    }

    run = _create(engine)
    assert run.status == "WAITING_FOR_HUMAN"
    assert engine.action_executions[run.id][0].status == "WAITING_FOR_HUMAN"


def test_multi_stage_human_run_revises_then_checkpoints_and_completes() -> None:
    engine = V5RuntimeEngine(clock=lambda: NOW)
    run = _create(engine)
    assert run.status == "WAITING_FOR_HUMAN"
    assert _active_task(engine, run.id).action_id == "collect_sources"
    _complete(engine, run.id, {"sources": "source-1"}, "submit-collect")
    assert _active_task(engine, run.id).action_id == "synthesize_findings"
    _complete(engine, run.id, {"draft": "draft-1"}, "submit-draft")
    assert len(engine.checkpoints[run.id]) == 1
    review = _active_task(engine, run.id)
    review = engine.claim_task(
        review.id,
        ClaimHumanTaskV5Request(expected_version=review.version, idempotency_key="claim-review"),
        actor_id=OPERATOR,
    )
    rejected = engine.submit_task(
        review.id,
        SubmitHumanTaskV5Request(
            submission_id="submit-review-invalid",
            expected_version=review.version,
            output={"wrong": "shape"},
        ),
        actor_id=OPERATOR,
    )
    assert rejected.task.status == "NEEDS_REVISION"
    accepted = engine.submit_task(
        review.id,
        SubmitHumanTaskV5Request(
            submission_id="submit-review-valid",
            expected_version=rejected.task.version,
            output={"approved_report": "approved"},
        ),
        actor_id=OPERATOR,
    )
    assert accepted.task.status == "COMPLETED"
    assert engine.require_run(run.id).status == "COMPLETED"
    assert engine.require_run(run.id).output == {"approved_report": "approved"}
    assert [item.stage_id for item in engine.checkpoints[run.id]] == [
        "stage_research",
        "stage_review",
    ]
    captures = engine.debugger(run.id).process_capture_events
    assert any(item.revision_count > 0 for item in captures)
    assert all(item.input_summary["values_redacted"] is True for item in captures)
    assert any(item.dataset_eligible for item in captures)
    assert all(item.content_sha256 == resource_content_sha256(item) for item in captures)


def test_submission_replay_does_not_advance_twice() -> None:
    engine = V5RuntimeEngine(clock=lambda: NOW)
    run = _create(engine)
    first = _complete(engine, run.id, {"sources": "source-1"}, "submit-once")
    replay = engine.submit_task(
        first.human_task_id,
        SubmitHumanTaskV5Request(
            submission_id="submit-once",
            expected_version=2,
            output={"sources": "source-1"},
        ),
        actor_id=OPERATOR,
    )
    assert replay.replayed is True
    assert (
        len(
            [
                item
                for item in engine.action_executions[run.id]
                if item.action_id == "collect_sources"
            ]
        )
        == 1
    )
    assert len(engine.list_tasks(run.id)) == 2


def test_submission_id_reuse_with_different_payload_is_rejected() -> None:
    engine = V5RuntimeEngine(clock=lambda: NOW)
    run = _create(engine)
    first = _complete(engine, run.id, {"sources": "source-1"}, "submit-once")
    with pytest.raises(RuntimeConflict, match="IDEMPOTENCY_CONFLICT"):
        engine.submit_task(
            first.human_task_id,
            SubmitHumanTaskV5Request(
                submission_id="submit-once",
                expected_version=2,
                output={"sources": "different-source"},
            ),
            actor_id=OPERATOR,
        )


def test_gate_decision_accepts_only_locked_route_and_never_creates_action_for_gate() -> None:
    engine = V5RuntimeEngine(clock=lambda: NOW)
    run = _create(engine, "gate")
    _complete(engine, run.id, {"release_candidate": "candidate"}, "submit-prepare")
    gate = _active_task(engine, run.id)
    assert gate.kind == "GATE_DECISION"
    gate = engine.claim_task(
        gate.id,
        ClaimHumanTaskV5Request(expected_version=gate.version, idempotency_key="claim-gate"),
        actor_id=OPERATOR,
    )
    with pytest.raises(RuntimeConflict, match="Snapshot-locked branch"):
        engine.submit_task(
            gate.id,
            SubmitHumanTaskV5Request(
                submission_id="invented",
                expected_version=gate.version,
                decision_id="approval",
                selected_route="invented",
            ),
            actor_id=OPERATOR,
        )
    engine.submit_task(
        gate.id,
        SubmitHumanTaskV5Request(
            submission_id="approve",
            expected_version=gate.version,
            decision_id="approval",
            selected_route="approve",
        ),
        actor_id=OPERATOR,
    )
    assert _active_task(engine, run.id).action_id == "default_action"
    assert "gate_approve_release" not in {
        action.action_id for action in engine.action_executions[run.id]
    }
    _complete(
        engine,
        run.id,
        {"publication_receipt": "published"},
        "submit-publish",
    )
    assert engine.require_run(run.id).status == "COMPLETED"


def test_debugger_is_snapshot_bound_and_complete() -> None:
    engine = V5RuntimeEngine(clock=lambda: NOW)
    run = _create(engine)
    debugger = engine.debugger(run.id)
    assert debugger.snapshot_ref == run.snapshot_ref
    assert debugger.run.status == "WAITING_FOR_HUMAN"
    assert len(debugger.action_executions) == 1
    assert len(debugger.human_tasks) == 1
    assert debugger.process_capture_events[0].event_name == "v5.human_task.created"
    assert debugger.next_event_sequence == len(debugger.events) + 1


def test_action_task_uses_snapshot_locked_human_template_and_sla() -> None:
    engine = V5RuntimeEngine(clock=lambda: NOW)
    run = _create(engine)
    task = _active_task(engine, run.id)
    assert task.deadline_at == NOW + timedelta(days=1)
    assert task.request["eligible_roles"] == ["reviewer", "workflow_operator"]
    assert task.request["assignment_policy"] == "SHARED_TASK_POOL"
    assert task.request["revision_policy"] == {"allowed": True, "max_rounds": 5}
    assert task.request["escalation_policy"] == {
        "after_seconds": 86400,
        "target_role": "workflow_owner",
    }
    assert task.request["standard_output_schema"] == {
        "additionalProperties": False,
        "properties": {"sources": {"type": "string"}},
        "required": ["sources"],
        "type": "object",
    }


def test_invalid_human_output_escalates_at_snapshot_revision_limit() -> None:
    engine = V5RuntimeEngine(clock=lambda: NOW)
    run = _create(engine)
    task = _active_task(engine, run.id)
    task = engine.claim_task(
        task.id,
        ClaimHumanTaskV5Request(
            expected_version=task.version,
            idempotency_key="claim-revision-limit",
        ),
        actor_id=OPERATOR,
    )
    for revision in range(1, 6):
        result = engine.submit_task(
            task.id,
            SubmitHumanTaskV5Request(
                submission_id=f"invalid-revision-{revision}",
                expected_version=task.version,
                output={"wrong": "shape"},
            ),
            actor_id=OPERATOR,
        )
        task = result.task
        assert task.status == ("ESCALATED" if revision == 5 else "NEEDS_REVISION")

    action = engine.action_executions[run.id][0]
    assert action.status == "ESCALATED"
    assert engine.require_run(run.id).status == "WAITING_FOR_HUMAN"
    assert any(event.event_name == "v5.human_task.escalated" for event in engine.events[run.id])
    capture = engine.process_capture_events[run.id][-1]
    assert capture.revision_count == 5
    assert capture.escalation == {
        "reason": "REVISION_LIMIT_REACHED",
        "policy": {"after_seconds": 86400, "target_role": "workflow_owner"},
    }
    history = task.request["revision_history"]
    assert isinstance(history, list)
    assert [item["round"] for item in history] == [1, 2, 3, 4, 5]
    assert history[-1]["escalated"] is True


def test_overdue_human_task_escalates_from_snapshot_sla() -> None:
    current_time = [NOW]
    engine = V5RuntimeEngine(clock=lambda: current_time[0])
    run = _create(engine)
    task = _active_task(engine, run.id)
    assert task.deadline_at is not None
    current_time[0] = task.deadline_at + timedelta(seconds=1)

    escalated = engine.claim_task(
        task.id,
        ClaimHumanTaskV5Request(
            expected_version=task.version,
            idempotency_key="claim-after-sla",
        ),
        actor_id=OPERATOR,
    )

    assert escalated.status == "ESCALATED"
    assert engine.action_executions[run.id][0].status == "ESCALATED"
    assert engine.process_capture_events[run.id][-1].escalation == {
        "reason": "SLA_EXPIRED",
        "policy": {"after_seconds": 86400, "target_role": "workflow_owner"},
    }


def test_overdue_task_reconciliation_is_idempotent() -> None:
    current_time = [NOW]
    engine = V5RuntimeEngine(clock=lambda: current_time[0])
    run = _create(engine)
    task = _active_task(engine, run.id)
    assert task.deadline_at is not None
    current_time[0] = task.deadline_at + timedelta(seconds=1)

    first = engine.reconcile_overdue_tasks(run.id)
    replay = engine.reconcile_overdue_tasks(run.id)

    assert [item.id for item in first] == [task.id]
    assert replay == []
    assert (
        len(
            [
                event
                for event in engine.events[run.id]
                if event.event_name == "v5.human_task.escalated"
            ]
        )
        == 1
    )


def test_assisted_action_stays_human_owned_and_captures_suggestion_diff() -> None:
    from control_api.v5_release_compiler import compile_execution_snapshot

    from backend.tests.unit.test_v5_automatic_snapshot import _automatic_proposal
    from backend.tests.unit.v5_p3_helpers import confirmed_candidate, workflow_revision

    _, release = _inputs()
    candidate = confirmed_candidate("multi-action-human-workflow.v5.json")
    proposal = _automatic_proposal(assisted=True)
    action_candidate = candidate.actions[0].model_copy(
        update={"proposal": proposal, "coverage": ResolutionOutcome.EXACT_MATCH}
    )
    candidate = candidate.model_copy(
        update={
            "actions": [action_candidate, *candidate.actions[1:]],
            "content_hash": "0" * 64,
        }
    )
    candidate = candidate.model_copy(update={"content_hash": resource_content_sha256(candidate)})
    snapshot = compile_execution_snapshot(
        workflow_revision("multi-action-human-workflow.v5.json"),
        candidate,
        compiler_version="5.0.0",
    )
    engine = V5RuntimeEngine(clock=lambda: NOW)
    run = engine.create_run(
        CreateWorkflowRunV5Request(
            workspace_id=WORKSPACE,
            release_ref=ResourceRefV5(
                id=str(release.id),
                version=release.version,
                content_sha256=release.manifest_hash,
            ),
            snapshot=snapshot,
            input={"query": "human workflow"},
            idempotency_key="run-assisted",
        ),
        actor_id=OPERATOR,
    )
    action, _, task = engine.pending_assisted_action(run.id)  # type: ignore[misc]
    original_action_version = action.version
    task = engine.apply_assisted_suggestion(
        run.id,
        task_id=task.id,
        assistance={
            "status": "READY",
            "responsible_party": "HUMAN",
            "suggestion": {"sources": "machine"},
        },
        decisions=(),
        invocations=(),
        requests=(),
    )
    assert task.request["assistance"]["responsible_party"] == "HUMAN"
    current_action = engine.action_executions[run.id][0]
    assert current_action.status == "WAITING_FOR_HUMAN"
    assert current_action.standard_output is None
    assert current_action.version == original_action_version

    task = engine.claim_task(
        task.id,
        ClaimHumanTaskV5Request(
            expected_version=task.version,
            idempotency_key="claim-assisted",
        ),
        actor_id=OPERATOR,
    )
    engine.submit_task(
        task.id,
        SubmitHumanTaskV5Request(
            submission_id="submit-assisted",
            expected_version=task.version,
            output={"sources": "human-edited"},
        ),
        actor_id=OPERATOR,
    )
    capture = next(
        item
        for item in reversed(engine.process_capture_events[run.id])
        if item.action_execution_id == action.id and item.dataset_eligible
    )
    assert capture.suggestion_summary is not None
    assert capture.human_edit_summary is not None
    assert capture.human_edit_summary["accepted_suggestion_without_edit"] is False
    assert capture.human_edit_summary["changed_fields"] == ["sources"]


def test_process_capture_cannot_change_business_projection() -> None:
    def complete(capture_enabled: bool):  # type: ignore[no-untyped-def]
        runtime = V5RuntimeEngine(clock=lambda: NOW, capture_enabled=capture_enabled)
        run = _create(runtime)
        _complete(runtime, run.id, {"sources": "source-1"}, "collect")
        _complete(runtime, run.id, {"draft": "draft-1"}, "draft")
        _complete(runtime, run.id, {"approved_report": "approved"}, "review")
        projection = {
            "run": runtime.require_run(run.id).model_dump(mode="json"),
            "actions": [item.model_dump(mode="json") for item in runtime.action_executions[run.id]],
            "tasks": [item.model_dump(mode="json") for item in runtime.list_tasks(run.id)],
            "checkpoints": [item.model_dump(mode="json") for item in runtime.checkpoints[run.id]],
        }
        return projection, runtime.process_capture_events[run.id]

    without_capture, no_events = complete(False)
    with_capture, observations = complete(True)
    assert with_capture == without_capture
    assert no_events == []
    assert observations
