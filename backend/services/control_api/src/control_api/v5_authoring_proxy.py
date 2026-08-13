"""Public authenticated bridge to the tenant-scoped Algorithm authoring service."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID, uuid4

import httpx
from agent_contracts import (
    ConfirmWorkflowCandidateRequest,
    StageFlowCandidateView,
    StageFlowPatch,
    V5ErrorCode,
    WorkflowCandidateView,
    WorkflowPatch,
    WorkflowRevision,
)
from agent_sdk.auth import Principal, issue_service_token
from fastapi import APIRouter, Depends

from control_api.dependencies import authenticated_principal, settings
from control_api.v5_releases import V5ReleaseAPIError

router = APIRouter(prefix="/api/v5", tags=["v5-workflow-authoring"])
Identity = Annotated[Principal, Depends(authenticated_principal)]


async def _algorithm_call(
    principal: Principal,
    *,
    method: str,
    path: str,
    payload: dict[str, object] | None = None,
) -> object:
    request_id = str(uuid4())
    token = issue_service_token(
        subject=settings.business_service_name,
        audience=settings.algorithm_service_audience,
        request_id=request_id,
        business_task_id="workflow-authoring",
        workspace_id=str(principal.workspace_id),
        settings=settings,
        actor_subject=principal.subject,
        actor_user_id=principal.user_id,
        permissions=[],
    )
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=3.0)) as client:
            response = await client.request(
                method,
                f"{settings.algorithm_service_base_url.rstrip('/')}{path}",
                params={
                    "workspace_id": str(principal.workspace_id),
                    "request_id": request_id,
                },
                headers={"Authorization": f"Bearer {token}"},
                json=payload,
            )
    except httpx.HTTPError as exc:
        raise V5ReleaseAPIError(
            503, V5ErrorCode.CONFLICT, "Algorithm authoring service is unavailable"
        ) from exc
    try:
        body = response.json()
    except ValueError as exc:
        raise V5ReleaseAPIError(
            502, V5ErrorCode.CONFLICT, "Algorithm service returned invalid JSON"
        ) from exc
    if response.status_code >= 400:
        error = body.get("error", {}) if isinstance(body, dict) else {}
        try:
            code = V5ErrorCode(error.get("code", "CONFLICT"))
        except ValueError:
            code = V5ErrorCode.CONFLICT
        raise V5ReleaseAPIError(
            response.status_code,
            code,
            str(error.get("message", "Algorithm authoring request failed")),
        )
    return body


@router.get(
    "/workflows/{workflow_id}/revisions/{revision}", response_model=WorkflowRevision
)
async def get_revision(
    workflow_id: str, revision: int, identity: Identity
) -> WorkflowRevision:
    return WorkflowRevision.model_validate(
        await _algorithm_call(
            identity,
            method="GET",
            path=f"/internal/v5/workflows/{workflow_id}/revisions/{revision}",
        )
    )


@router.get("/workflows/{workflow_id}/candidate", response_model=WorkflowCandidateView)
async def get_candidate(
    workflow_id: str, identity: Identity
) -> WorkflowCandidateView:
    return WorkflowCandidateView.model_validate(
        await _algorithm_call(
            identity,
            method="GET",
            path=f"/internal/v5/workflows/{workflow_id}/candidate",
        )
    )


@router.post(
    "/workflows/{workflow_id}/patches",
    response_model=WorkflowCandidateView,
    status_code=201,
)
async def propose_patch(
    workflow_id: str, body: WorkflowPatch, identity: Identity
) -> WorkflowCandidateView:
    return WorkflowCandidateView.model_validate(
        await _algorithm_call(
            identity,
            method="POST",
            path=f"/internal/v5/workflows/{workflow_id}/patches",
            payload=body.model_dump(mode="json"),
        )
    )


@router.post(
    "/workflows/{workflow_id}/stages/{stage_id}/patches",
    response_model=StageFlowCandidateView,
    status_code=201,
)
async def propose_stage_patch(
    workflow_id: str,
    stage_id: str,
    body: StageFlowPatch,
    identity: Identity,
) -> StageFlowCandidateView:
    return StageFlowCandidateView.model_validate(
        await _algorithm_call(
            identity,
            method="POST",
            path=f"/internal/v5/workflows/{workflow_id}/stages/{stage_id}/patches",
            payload=body.model_dump(mode="json"),
        )
    )


@router.post(
    "/workflows/{workflow_id}/patches/{patch_id}/confirm",
    response_model=WorkflowRevision,
    status_code=201,
)
async def confirm_patch(
    workflow_id: str,
    patch_id: UUID,
    body: ConfirmWorkflowCandidateRequest,
    identity: Identity,
) -> WorkflowRevision:
    return WorkflowRevision.model_validate(
        await _algorithm_call(
            identity,
            method="POST",
            path=f"/internal/v5/workflows/{workflow_id}/patches/{patch_id}/confirm",
            payload=body.model_dump(mode="json"),
        )
    )
