from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from agent_contracts import ConfirmWorkflowCandidateRequest, RejectPatchV5Request
from algorithm_api.v5_authoring_repository import V5AuthoringRepository
from algorithm_api.v5_models import (
    StageFlowPatchV5Record,
    WorkflowPatchV5Record,
    WorkflowRevisionRecordV5,
)

from algorithm.tests.test_v5_patch_candidates import _base, _workflow_patch


class MemorySession:
    def __init__(self) -> None:
        self.revisions: list[WorkflowRevisionRecordV5] = []
        self.workflow_patches: list[WorkflowPatchV5Record] = []
        self.stage_flow_patches: list[StageFlowPatchV5Record] = []

    def add(self, row: object) -> None:
        if isinstance(row, WorkflowRevisionRecordV5):
            self.revisions.append(row)
        elif isinstance(row, WorkflowPatchV5Record):
            self.workflow_patches.append(row)
        elif isinstance(row, StageFlowPatchV5Record):
            self.stage_flow_patches.append(row)
        else:
            raise AssertionError(f"unexpected row: {type(row)}")

    async def flush(self) -> None:
        return None

    async def scalar(self, statement: Any) -> Any:
        entity = statement.column_descriptions[0]["entity"]
        if entity is WorkflowRevisionRecordV5:
            return max(self.revisions, key=lambda row: row.revision, default=None)
        rows: list[WorkflowPatchV5Record] | list[StageFlowPatchV5Record]
        rows = (
            self.workflow_patches
            if entity is WorkflowPatchV5Record
            else self.stage_flow_patches
        )
        return rows[-1] if rows else None


def _repository() -> tuple[V5AuthoringRepository, MemorySession]:
    session = MemorySession()
    return (
        V5AuthoringRepository(session, workspace_id=UUID(int=2)),  # type: ignore[arg-type]
        session,
    )


@pytest.mark.asyncio
async def test_confirm_appends_revision_without_mutating_revision_one() -> None:
    repository, session = _repository()
    original = await repository.create_initial_revision(_base())
    patch = _workflow_patch(original)
    candidate = await repository.propose(patch, actor_id="designer")
    request = ConfirmWorkflowCandidateRequest(
        candidate_id=candidate.candidate_id,  # type: ignore[union-attr]
        base_revision=original.revision,
        base_content_sha256=original.content_hash,
        patch_id=UUID(patch.id),
        patch_content_sha256=patch.content_sha256,
        candidate_content_sha256=candidate.content_hash,  # type: ignore[union-attr]
    )
    confirmed = await repository.confirm(
        UUID(patch.id), request, actor_id="designer-1"
    )
    assert [row.revision for row in session.revisions] == [1, 2]
    assert session.revisions[0].content_hash == original.content_hash
    assert confirmed.revision == 2
    assert session.workflow_patches[0].status == "CONFIRMED"


@pytest.mark.asyncio
async def test_same_hash_proposal_is_idempotent() -> None:
    repository, session = _repository()
    original = await repository.create_initial_revision(_base())
    patch = _workflow_patch(original)
    first = await repository.propose(patch, actor_id="designer")
    second = await repository.propose(patch, actor_id="designer")
    assert first == second
    assert len(session.workflow_patches) == 1


@pytest.mark.asyncio
async def test_reject_preserves_candidate_audit_payload() -> None:
    repository, session = _repository()
    original = await repository.create_initial_revision(_base())
    patch = _workflow_patch(original)
    await repository.propose(patch, actor_id="designer")
    candidate_before = dict(session.workflow_patches[0].candidate)
    rejected = await repository.reject(
        UUID(patch.id),
        RejectPatchV5Request(reason="Needs a clearer objective"),
        actor_id="reviewer",
    )
    assert rejected.status == "REJECTED"
    assert session.workflow_patches[0].candidate == candidate_before
    assert session.workflow_patches[0].rejected_at <= datetime.now(UTC)
