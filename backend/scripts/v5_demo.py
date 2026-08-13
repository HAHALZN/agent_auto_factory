"""Deterministic two-Stage, three-Action all-Human V5 demo definition."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from agent_contracts import (
    ConfirmWorkflowBuildCandidateRequest,
    CreateHumanFirstBuildCandidateRequest,
    HumanGateNodeV5,
    PublishWorkflowReleaseRequest,
    WorkflowBuildCandidate,
    WorkflowControlV5,
    WorkflowEdgeV5,
    WorkflowGraphV5,
    WorkflowRevision,
    resource_content_sha256,
)
from control_api.v5_human_build import HumanFirstBuildService
from control_api.v5_release_compiler import (
    WorkflowReleasePackageV5,
    build_v5_release_package,
)
from workflow_core import validate_workflow_graph

ORGANIZATION_ID = uuid5(NAMESPACE_URL, "agent-auto-factory:development:organization")
WORKSPACE_ID = uuid5(NAMESPACE_URL, "agent-auto-factory:development:workspace")
DESIGNER_ID = uuid5(NAMESPACE_URL, "agent-auto-factory:development:designer")
REVIEWER_ID = uuid5(NAMESPACE_URL, "agent-auto-factory:development:reviewer")
MAINTAINER_ID = uuid5(NAMESPACE_URL, "agent-auto-factory:development:maintainer")

DEMO_CREATED_AT = datetime(2026, 8, 12, tzinfo=UTC)
DEMO_WORKFLOW_ID = "v5_human_first_demo"
DEMO_GATE_ID = "gate_approve_review"
DEMO_RELEASE_VERSION = 1
DEMO_INPUT: dict[str, object] = {"query": "human-first workflow systems"}
DEMO_FINAL_OUTPUT: dict[str, object] = {
    "approved_report": "final approved human-first report"
}

_ROOT = Path(__file__).resolve().parents[2]
_GRAPH_FIXTURE = (
    _ROOT / "contracts/fixtures/v5/demo/multi-action-human-workflow.v5.json"
)


def demo_workflow_revision() -> WorkflowRevision:
    """Return the same immutable confirmed revision on every invocation."""

    source = WorkflowGraphV5.model_validate_json(
        _GRAPH_FIXTURE.read_text(encoding="utf-8")
    )
    gate = HumanGateNodeV5(
        id=DEMO_GATE_ID,
        title="Approve review handoff",
        instructions="Approve the evidence-backed draft before final review",
        decision_schema={"type": "string", "enum": ["approve", "reject"]},
        routes=["approve", "reject"],
    )
    nodes = [*source.nodes[:-1], gate, source.nodes[-1]]
    edges = [edge for edge in source.edges if edge.id != "research_review"]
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
    graph = source.model_copy(
        update={
            "id": DEMO_WORKFLOW_ID,
            "name": "V5 Human-first Demo",
            "goal": source.goal.model_copy(
                update={"outcome": "Publish an approved evidence-backed report"}
            ),
            "nodes": nodes,
            "edges": edges,
            "metadata": {
                **source.metadata,
                "fixture_plan": "P7",
                "deterministic_seed": True,
            },
        }
    )
    report = validate_workflow_graph(graph)
    if not report.valid:
        raise RuntimeError(f"invalid deterministic V5 demo graph: {report.issues}")
    digest = resource_content_sha256(graph)
    return WorkflowRevision(
        id=uuid5(NAMESPACE_URL, f"agent-auto-factory:v5:demo-revision:{digest}"),
        workspace_id=WORKSPACE_ID,
        workflow_id=graph.id,
        revision=graph.revision,
        graph=graph,
        content_hash=digest,
        created_by=str(DESIGNER_ID),
        created_at=DEMO_CREATED_AT,
    )


def demo_build_request(
    revision: WorkflowRevision,
) -> CreateHumanFirstBuildCandidateRequest:
    return CreateHumanFirstBuildCandidateRequest(
        workflow_revision_id=revision.id,
        workflow_revision_hash=revision.content_hash,
        default_eligible_roles=["workflow_operator"],
    )


def demo_confirmed_build_candidate(
    revision: WorkflowRevision,
) -> WorkflowBuildCandidate:
    service = HumanFirstBuildService()
    candidate = service.create_candidate(revision, demo_build_request(revision))
    return service.confirm(
        candidate,
        ConfirmWorkflowBuildCandidateRequest(
            candidate_id=candidate.id,
            candidate_content_hash=candidate.content_hash,
            workflow_revision_id=revision.id,
            workflow_revision_hash=revision.content_hash,
        ),
        actor_id=DESIGNER_ID,
        confirmed_at=DEMO_CREATED_AT,
    )


def demo_publish_request(
    revision: WorkflowRevision,
    candidate: WorkflowBuildCandidate,
) -> PublishWorkflowReleaseRequest:
    return PublishWorkflowReleaseRequest(
        workflow_revision_id=revision.id,
        workflow_revision_hash=revision.content_hash,
        build_candidate_id=candidate.id,
        build_candidate_hash=candidate.content_hash,
        requested_version=DEMO_RELEASE_VERSION,
        idempotency_key="seed:v5-human-first-demo:release:1",
    )


def demo_release_package() -> WorkflowReleasePackageV5:
    revision = demo_workflow_revision()
    candidate = demo_confirmed_build_candidate(revision)
    return build_v5_release_package(
        revision,
        candidate,
        demo_publish_request(revision, candidate),
        compiler_version="5.0.0",
        published_by=DESIGNER_ID,
        published_at=DEMO_CREATED_AT,
    )
