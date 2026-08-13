from datetime import UTC, datetime
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

from agent_contracts import (
    ConfirmWorkflowBuildCandidateRequest,
    CreateHumanFirstBuildCandidateRequest,
    PublishWorkflowReleaseRequest,
    WorkflowGraphV5,
    WorkflowRevision,
    resource_content_sha256,
)
from control_api.v5_human_build import HumanFirstBuildService

ROOT = Path(__file__).resolve().parents[3]
P2 = ROOT / "tests/fixtures/top_down_v5/p2"
NOW = datetime(2026, 8, 12, tzinfo=UTC)
ACTOR = UUID("00000000-0000-0000-0000-000000000099")


def workflow_revision(filename: str) -> WorkflowRevision:
    graph = WorkflowGraphV5.model_validate_json((P2 / filename).read_text(encoding="utf-8"))
    digest = resource_content_sha256(graph)
    return WorkflowRevision(
        id=uuid5(NAMESPACE_URL, f"v5:workflow-revision:{graph.id}:{digest}"),
        workspace_id=UUID("00000000-0000-0000-0000-000000000001"),
        workflow_id=graph.id,
        revision=graph.revision,
        graph=graph,
        content_hash=digest,
        created_by="fixture",
        created_at=NOW,
    )


def build_request(revision: WorkflowRevision) -> CreateHumanFirstBuildCandidateRequest:
    return CreateHumanFirstBuildCandidateRequest(
        workflow_revision_id=revision.id,
        workflow_revision_hash=revision.content_hash,
        default_eligible_roles=["workflow_operator", "reviewer"],
    )


def confirmed_candidate(filename: str):  # type: ignore[no-untyped-def]
    revision = workflow_revision(filename)
    service = HumanFirstBuildService()
    candidate = service.create_candidate(revision, build_request(revision))
    return service.confirm(
        candidate,
        ConfirmWorkflowBuildCandidateRequest(
            candidate_id=candidate.id,
            candidate_content_hash=candidate.content_hash,
            workflow_revision_id=revision.id,
            workflow_revision_hash=revision.content_hash,
        ),
        actor_id=ACTOR,
        confirmed_at=NOW,
    )


def publish_request(filename: str, *, version: int = 1) -> PublishWorkflowReleaseRequest:
    revision = workflow_revision(filename)
    candidate = confirmed_candidate(filename)
    return PublishWorkflowReleaseRequest(
        workflow_revision_id=revision.id,
        workflow_revision_hash=revision.content_hash,
        build_candidate_id=candidate.id,
        build_candidate_hash=candidate.content_hash,
        requested_version=version,
        idempotency_key=f"publish:{revision.workflow_id}:{version}",
    )
