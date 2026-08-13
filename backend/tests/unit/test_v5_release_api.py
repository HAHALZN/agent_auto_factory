from uuid import UUID

import control_api.v5_releases as release_api
from agent_contracts import (
    ConfirmWorkflowBuildCandidateRequest,
    PublishWorkflowReleaseRequest,
    Role,
)
from agent_sdk.auth import Principal
from control_api.dependencies import authenticated_principal
from control_api.v5_release_service import V5ReleaseEngine
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from backend.tests.unit.v5_p3_helpers import build_request, workflow_revision

WORKFLOW = "multi-action-human-workflow.v5.json"
WORKSPACE = UUID("00000000-0000-0000-0000-000000000001")
ACTOR = UUID("00000000-0000-0000-0000-000000000099")
PRINCIPAL = Principal(
    subject="designer-1",
    user_id=ACTOR,
    workspace_id=WORKSPACE,
    roles=frozenset({Role.BUSINESS_DESIGNER, Role.OPERATOR}),
)


def _client() -> tuple[TestClient, V5ReleaseEngine]:
    engine = V5ReleaseEngine()
    engine.register_revision(workflow_revision(WORKFLOW))
    release_api.engine = engine
    release_api.persistence_enabled = False
    test_app = FastAPI()
    test_app.include_router(release_api.router)
    test_app.dependency_overrides[authenticated_principal] = lambda: PRINCIPAL

    @test_app.exception_handler(release_api.V5ReleaseAPIError)
    async def handle_error(
        _: Request, exc: release_api.V5ReleaseAPIError
    ) -> JSONResponse:
        return release_api.release_error_response(exc)

    return TestClient(test_app), engine


def test_build_confirm_compile_and_read_release_lifecycle() -> None:
    client, engine = _client()
    revision = next(iter(engine.revisions.values()))
    try:
        created = client.post(
            "/api/v5/workflow-build-candidates",
            json=build_request(revision).model_dump(mode="json"),
        )
        assert created.status_code == 201
        candidate = created.json()
        review = client.get(
            f"/api/v5/workflow-build-candidates/{candidate['id']}/review"
        )
        assert review.status_code == 200
        assert review.json()["execution_coverage"] == "HUMAN_ONLY"
        confirm_request = ConfirmWorkflowBuildCandidateRequest(
            candidate_id=UUID(candidate["id"]),
            candidate_content_hash=candidate["content_hash"],
            workflow_revision_id=revision.id,
            workflow_revision_hash=revision.content_hash,
        )
        confirmed = client.post(
            f"/api/v5/workflow-build-candidates/{candidate['id']}/confirm",
            json=confirm_request.model_dump(mode="json"),
        )
        assert confirmed.status_code == 200
        assert confirmed.json()["status"] == "CONFIRMED"
        compile_request = PublishWorkflowReleaseRequest(
            workflow_revision_id=revision.id,
            workflow_revision_hash=revision.content_hash,
            build_candidate_id=UUID(candidate["id"]),
            build_candidate_hash=candidate["content_hash"],
            requested_version=1,
            idempotency_key="publish-api-1",
        )
        compiled = client.post(
            f"/api/v5/workflow-build-candidates/{candidate['id']}/compile",
            json=compile_request.model_dump(mode="json"),
        )
        assert compiled.status_code == 202
        assert compiled.json()["status"] == "SUCCEEDED"
        release_id = compiled.json()["result_release_id"]
        release = client.get(f"/api/v5/workflow-releases/{release_id}")
        assert release.status_code == 200
        assert release.json()["workflow_revision_ref"]["content_sha256"] == (
            revision.content_hash
        )
        snapshot_id = release.json()["snapshot_ref"]["id"]
        snapshot = client.get(f"/api/v5/execution-plan-snapshots/{snapshot_id}")
        assert snapshot.status_code == 200
        assert len(snapshot.json()["action_plans"]) == 3
    finally:
        client.app.dependency_overrides.clear()


def test_build_candidate_rejects_wrong_source_hash_with_frozen_error() -> None:
    client, engine = _client()
    revision = next(iter(engine.revisions.values()))
    request = build_request(revision).model_copy(update={"workflow_revision_hash": "f" * 64})
    try:
        response = client.post(
            "/api/v5/workflow-build-candidates",
            json=request.model_dump(mode="json"),
        )
    finally:
        client.app.dependency_overrides.clear()
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "HASH_MISMATCH"
