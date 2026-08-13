from datetime import UTC, datetime
from uuid import NAMESPACE_URL, UUID, uuid5

from agent_contracts import (
    ClaimHumanTaskV5Request,
    ConfirmWorkflowBuildCandidateRequest,
    ConfirmWorkflowCandidateRequest,
    CreateHumanFirstBuildCandidateRequest,
    CreateWorkflowRunV5Request,
    HumanGateNodeV5,
    PublishWorkflowReleaseRequest,
    ResourceRefV5,
    SubmitHumanTaskV5Request,
    WorkflowControlV5,
    WorkflowEdgeV5,
    WorkflowPatch,
    WorkflowRevision,
    resource_content_sha256,
)
from control_api.v5_release_service import V5ReleaseEngine
from runtime_api.v5_runtime import V5RuntimeEngine
from workflow_core import V5CandidateService, validate_workflow_graph

from backend.tests.unit.v5_p3_helpers import ACTOR, workflow_revision

NOW = datetime(2026, 8, 12, tzinfo=UTC)
OPERATOR = UUID("00000000-0000-0000-0000-000000000077")


def _revision_with_gate() -> WorkflowRevision:
    original = workflow_revision("multi-action-human-workflow.v5.json")
    graph = original.graph
    gate = HumanGateNodeV5(
        id="gate_approve_review",
        title="Approve review handoff",
        instructions="Approve the draft before final review",
        decision_schema={"type": "string", "enum": ["approve", "reject"]},
        routes=["approve", "reject"],
    )
    nodes = [*graph.nodes[:-1], gate, graph.nodes[-1]]
    edges = [edge for edge in graph.edges if edge.id != "research_review"]
    edges.extend(
        [
            WorkflowEdgeV5(
                id="research_gate",
                source="stage_research",
                target=gate.id,
            ),
            WorkflowEdgeV5(
                id="gate_review",
                source=gate.id,
                target="stage_review",
                control=WorkflowControlV5(type="HUMAN_DECISION", route="approve"),
            ),
            WorkflowEdgeV5(
                id="gate_reject",
                source=gate.id,
                target="end",
                control=WorkflowControlV5(type="HUMAN_DECISION", route="reject"),
            ),
        ]
    )
    graph = graph.model_copy(update={"nodes": nodes, "edges": edges})
    assert validate_workflow_graph(graph).valid
    digest = resource_content_sha256(graph)
    return WorkflowRevision(
        id=uuid5(NAMESPACE_URL, f"v5:e2e:revision:{digest}"),
        workspace_id=original.workspace_id,
        workflow_id=graph.id,
        revision=1,
        graph=graph,
        content_hash=digest,
        created_by="designer",
        created_at=NOW,
    )


def _confirm_authoring_revision() -> WorkflowRevision:
    base = _revision_with_gate()
    patch = WorkflowPatch(
        id=str(UUID("00000000-0000-0000-0000-000000000040")),
        workflow_id=base.workflow_id,
        base_revision=base.revision,
        base_content_sha256=base.content_hash,
        operations=[
            {
                "op": "replace",
                "path": "/goal/outcome",
                "value": "Publish an approved evidence-backed report",
            }
        ],
        content_sha256="0" * 64,
        source_message_ids=["e2e-message"],
        created_by="designer",
        created_at=NOW,
    )
    patch = patch.model_copy(update={"content_sha256": resource_content_sha256(patch)})
    service = V5CandidateService()
    candidate = service.propose_workflow(base, patch)
    return service.confirm(
        base,
        candidate,
        ConfirmWorkflowCandidateRequest(
            candidate_id=candidate.candidate_id,
            base_revision=base.revision,
            base_content_sha256=base.content_hash,
            patch_id=UUID(patch.id),
            patch_content_sha256=patch.content_sha256,
            candidate_content_sha256=candidate.content_hash,
        ),
        actor_id="designer",
        confirmed_at=NOW,
    )


def _active_task(runtime: V5RuntimeEngine, run_id: UUID):  # type: ignore[no-untyped-def]
    return next(
        task
        for task in runtime.list_tasks(run_id)
        if task.status not in {"COMPLETED", "CANCELLED"}
    )


def _claim(runtime: V5RuntimeEngine, task_id: UUID):  # type: ignore[no-untyped-def]
    task = runtime.require_task(task_id)
    return runtime.claim_task(
        task_id,
        ClaimHumanTaskV5Request(
            expected_version=task.version,
            idempotency_key=f"claim:{task_id}:{task.version}",
        ),
        actor_id=OPERATOR,
    )


def _submit_output(
    runtime: V5RuntimeEngine,
    run_id: UUID,
    submission_id: str,
    output: dict[str, object],
):  # type: ignore[no-untyped-def]
    task = _claim(runtime, _active_task(runtime, run_id).id)
    return runtime.submit_task(
        task.id,
        SubmitHumanTaskV5Request(
            submission_id=submission_id,
            expected_version=task.version,
            output=output,
        ),
        actor_id=OPERATOR,
    )


def test_goal_to_release_to_three_human_actions_revision_gate_and_final_output() -> None:
    revision = _confirm_authoring_revision()
    assert revision.revision == 2
    assert revision.graph.goal.outcome == "Publish an approved evidence-backed report"

    releases = V5ReleaseEngine()
    releases.register_revision(revision)
    candidate = releases.create_candidate(
        CreateHumanFirstBuildCandidateRequest(
            workflow_revision_id=revision.id,
            workflow_revision_hash=revision.content_hash,
            default_eligible_roles=["workflow_operator", "reviewer"],
        )
    )
    assert len(candidate.actions) == 3
    assert candidate.human_gate_ids == ["gate_approve_review"]
    candidate = releases.confirm(
        candidate.id,
        ConfirmWorkflowBuildCandidateRequest(
            candidate_id=candidate.id,
            candidate_content_hash=candidate.content_hash,
            workflow_revision_id=revision.id,
            workflow_revision_hash=revision.content_hash,
        ),
        actor_id=ACTOR,
        confirmed_at=NOW,
    )
    job = releases.compile(
        candidate.id,
        PublishWorkflowReleaseRequest(
            workflow_revision_id=revision.id,
            workflow_revision_hash=revision.content_hash,
            build_candidate_id=candidate.id,
            build_candidate_hash=candidate.content_hash,
            requested_version=1,
            idempotency_key="e2e-release-1",
        ),
        actor_id=ACTOR,
        published_at=NOW,
    )
    assert job.status == "SUCCEEDED"
    assert job.result_release_id is not None
    release = releases.release(job.result_release_id)
    snapshot = releases.snapshot(UUID(release.snapshot_ref.id))

    runtime = V5RuntimeEngine(clock=lambda: NOW)
    run = runtime.create_run(
        CreateWorkflowRunV5Request(
            workspace_id=revision.workspace_id,
            release_ref=ResourceRefV5(
                id=str(release.id),
                version=release.version,
                content_sha256=release.manifest_hash,
            ),
            snapshot=snapshot,
            input={"query": "human-first systems"},
            idempotency_key="e2e-run-1",
        ),
        actor_id=OPERATOR,
    )
    assert _active_task(runtime, run.id).action_id == "collect_sources"
    _submit_output(runtime, run.id, "submit-a", {"sources": "source-1"})
    assert _active_task(runtime, run.id).action_id == "synthesize_findings"

    task_b = _claim(runtime, _active_task(runtime, run.id).id)
    rejected = runtime.submit_task(
        task_b.id,
        SubmitHumanTaskV5Request(
            submission_id="submit-b-reject",
            expected_version=task_b.version,
            output={"wrong": "draft"},
        ),
        actor_id=OPERATOR,
    )
    assert rejected.task.status == "NEEDS_REVISION"
    accepted_b = runtime.submit_task(
        task_b.id,
        SubmitHumanTaskV5Request(
            submission_id="submit-b-revise",
            expected_version=rejected.task.version,
            output={"draft": "evidence-backed draft"},
        ),
        actor_id=OPERATOR,
    )
    assert accepted_b.task.status == "COMPLETED"
    assert runtime.checkpoints[run.id][0].stage_id == "stage_research"

    gate = _claim(runtime, _active_task(runtime, run.id).id)
    assert gate.kind == "GATE_DECISION"
    runtime.submit_task(
        gate.id,
        SubmitHumanTaskV5Request(
            submission_id="approve-gate",
            expected_version=gate.version,
            decision_id="approval",
            selected_route="approve",
        ),
        actor_id=OPERATOR,
    )
    assert _active_task(runtime, run.id).stage_id == "stage_review"
    _submit_output(
        runtime,
        run.id,
        "submit-c",
        {"approved_report": "final approved report"},
    )

    completed = runtime.require_run(run.id)
    assert completed.status == "COMPLETED"
    assert completed.output == {"approved_report": "final approved report"}
    assert [item.stage_id for item in runtime.checkpoints[run.id]] == [
        "stage_research",
        "stage_review",
    ]
    debugger = runtime.debugger(run.id)
    assert len(debugger.action_executions) == 3
    assert len(debugger.human_tasks) == 4
    assert all(item.snapshot_ref == completed.snapshot_ref for item in debugger.action_executions)
