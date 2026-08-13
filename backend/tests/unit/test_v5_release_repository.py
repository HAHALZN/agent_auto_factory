from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from agent_contracts import ConfirmWorkflowBuildCandidateRequest
from agent_sdk.db.v5_models import (
    ExecutionBindingRecordV5,
    ExecutionPlanSnapshotRecord,
    HumanProviderTemplateRecord,
    WorkflowBuildCandidateRecordV5,
    WorkflowCompileJobRecordV5,
    WorkflowReleaseRecordV5,
)
from control_api.v5_release_repository import V5ReleaseRepository

from backend.tests.unit.v5_p3_helpers import (
    ACTOR,
    build_request,
    publish_request,
    workflow_revision,
)

WORKFLOW = "multi-action-human-workflow.v5.json"


class MemorySession:
    def __init__(self) -> None:
        self.rows: dict[type[object], list[object]] = {}

    def add(self, row: object) -> None:
        self.rows.setdefault(type(row), []).append(row)

    async def get(self, model: type[object], row_id: UUID) -> Any:
        return next(
            (row for row in self.rows.get(model, []) if row.__dict__["id"] == row_id),
            None,
        )

    async def scalar(self, statement: Any) -> Any:
        entity = statement.column_descriptions[0]["entity"]
        rows = self.rows.get(entity, [])
        return rows[-1] if rows else None

    async def flush(self) -> None:
        return None


def _repository() -> tuple[V5ReleaseRepository, MemorySession]:
    session = MemorySession()
    revision = workflow_revision(WORKFLOW)
    return (
        V5ReleaseRepository(  # type: ignore[arg-type]
            session,
            workspace_id=revision.workspace_id,
        ),
        session,
    )


@pytest.mark.asyncio
async def test_repository_persists_confirmed_human_bindings_and_release_package() -> None:
    repository, session = _repository()
    revision = workflow_revision(WORKFLOW)
    candidate = await repository.create_candidate(
        revision,
        build_request(revision),
        actor_id=ACTOR,
    )
    assert len(session.rows[HumanProviderTemplateRecord]) == 3

    confirmed = await repository.confirm(
        candidate.id,
        ConfirmWorkflowBuildCandidateRequest(
            candidate_id=candidate.id,
            candidate_content_hash=candidate.content_hash,
            workflow_revision_id=revision.id,
            workflow_revision_hash=revision.content_hash,
        ),
        actor_id=ACTOR,
        confirmed_at=datetime(2026, 8, 12, tzinfo=UTC),
    )
    assert confirmed.status == "CONFIRMED"
    assert len(session.rows[ExecutionBindingRecordV5]) == 3

    result = await repository.compile(
        revision,
        confirmed.id,
        publish_request(WORKFLOW),
        actor_id=ACTOR,
    )
    assert result.job.status == "SUCCEEDED"
    assert result.package is not None
    assert result.package.content
    release_row = session.rows[WorkflowReleaseRecordV5][0]
    snapshot_row = session.rows[ExecutionPlanSnapshotRecord][0]
    assert release_row.workflow_revision_version == revision.revision
    assert release_row.snapshot_version == result.package.snapshot.version
    assert release_row.package_sha256 == result.package.package_sha256
    assert snapshot_row.content_hash == result.package.snapshot.content_sha256


@pytest.mark.asyncio
async def test_repository_replays_candidate_confirmation_and_compile_without_duplicates() -> None:
    repository, session = _repository()
    revision = workflow_revision(WORKFLOW)
    request = build_request(revision)
    candidate = await repository.create_candidate(revision, request, actor_id=ACTOR)
    assert await repository.create_candidate(revision, request, actor_id=ACTOR) == candidate
    confirm_request = ConfirmWorkflowBuildCandidateRequest(
        candidate_id=candidate.id,
        candidate_content_hash=candidate.content_hash,
        workflow_revision_id=revision.id,
        workflow_revision_hash=revision.content_hash,
    )
    first = await repository.confirm(
        candidate.id,
        confirm_request,
        actor_id=ACTOR,
        confirmed_at=datetime(2026, 8, 12, tzinfo=UTC),
    )
    second = await repository.confirm(
        candidate.id,
        confirm_request,
        actor_id=ACTOR,
        confirmed_at=datetime(2026, 8, 13, tzinfo=UTC),
    )
    assert first == second
    assert len(session.rows[ExecutionBindingRecordV5]) == 3
    compile_request = publish_request(WORKFLOW)
    created = await repository.compile(
        revision, candidate.id, compile_request, actor_id=ACTOR
    )
    replayed = await repository.compile(
        revision, candidate.id, compile_request, actor_id=ACTOR
    )
    assert created.job == replayed.job
    assert replayed.package is None
    assert len(session.rows[WorkflowBuildCandidateRecordV5]) == 1
    assert len(session.rows[WorkflowCompileJobRecordV5]) == 1
    assert len(session.rows[WorkflowReleaseRecordV5]) == 1
