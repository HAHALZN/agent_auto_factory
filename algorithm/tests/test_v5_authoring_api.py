from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import UUID

from agent_contracts import ConfirmWorkflowCandidateRequest
from algorithm_api.main import app
from algorithm_api.v5_authoring import AuthoringContext, authoring_context
from fastapi.testclient import TestClient
from workflow_core import V5CandidateService

from algorithm.tests.test_v5_patch_candidates import _base, _workflow_patch


class StubRepository:
    def __init__(self) -> None:
        self.base = _base()
        self.patch = _workflow_patch(self.base)
        self.candidate_view = V5CandidateService().propose_workflow(self.base, self.patch)

    async def propose(self, patch, *, actor_id: str):  # type: ignore[no-untyped-def]
        assert patch == self.patch
        assert actor_id == "designer-1"
        return self.candidate_view

    async def candidate(self, workflow_id: str):  # type: ignore[no-untyped-def]
        assert workflow_id == self.base.workflow_id
        return self.candidate_view

    async def revision(self, workflow_id: str, revision: int):  # type: ignore[no-untyped-def]
        assert (workflow_id, revision) == (self.base.workflow_id, 1)
        return self.base

    async def confirm(
        self,
        patch_id: UUID,
        request: ConfirmWorkflowCandidateRequest,
        *,
        actor_id: str,
    ):
        assert patch_id == UUID(self.patch.id)
        return V5CandidateService().confirm(
            self.base,
            self.candidate_view,
            request,
            actor_id=actor_id,
            confirmed_at=datetime(2026, 8, 12, tzinfo=UTC),
        )


def _client() -> tuple[TestClient, StubRepository]:
    repository = StubRepository()

    async def override() -> AsyncIterator[AuthoringContext]:
        yield AuthoringContext(repository=repository, actor_id="designer-1")  # type: ignore[arg-type]

    app.dependency_overrides[authoring_context] = override
    return TestClient(app), repository


def test_workflow_proposal_returns_validated_candidate() -> None:
    client, repository = _client()
    try:
        response = client.post(
            "/internal/v5/workflows/review/patches",
            json=repository.patch.model_dump(mode="json"),
        )
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 201
    assert response.json()["candidate_id"] == str(repository.candidate_view.candidate_id)
    assert response.json()["validation_report"]["semantic_valid"] is True


def test_confirm_endpoint_returns_append_only_revision_two() -> None:
    client, repository = _client()
    candidate = repository.candidate_view
    request = ConfirmWorkflowCandidateRequest(
        candidate_id=candidate.candidate_id,
        base_revision=1,
        base_content_sha256=repository.base.content_hash,
        patch_id=UUID(repository.patch.id),
        patch_content_sha256=repository.patch.content_sha256,
        candidate_content_sha256=candidate.content_hash,
    )
    try:
        response = client.post(
            f"/internal/v5/workflows/review/patches/{repository.patch.id}/confirm",
            json=request.model_dump(mode="json"),
        )
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 201
    assert response.json()["revision"] == 2
    assert response.json()["created_from_patch_id"] == repository.patch.id


def test_confirm_rejects_path_body_patch_id_mismatch_with_frozen_error() -> None:
    client, repository = _client()
    candidate = repository.candidate_view
    request = ConfirmWorkflowCandidateRequest(
        candidate_id=candidate.candidate_id,
        base_revision=1,
        base_content_sha256=repository.base.content_hash,
        patch_id=UUID(repository.patch.id),
        patch_content_sha256=repository.patch.content_sha256,
        candidate_content_sha256=candidate.content_hash,
    )
    try:
        response = client.post(
            f"/internal/v5/workflows/review/patches/{UUID(int=99)}/confirm",
            json=request.model_dump(mode="json"),
        )
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "HASH_MISMATCH"
