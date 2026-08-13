"""Public authenticated bridge for V5 Authoring Sessions."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID, uuid4

import httpx
from agent_contracts import (
    AuthoringMessagePage,
    AuthoringSessionView,
    AuthoringTurnView,
    CloseAuthoringSessionRequest,
    CreateAuthoringSessionRequest,
    CreateAuthoringTurnRequest,
    V5ErrorCode,
)
from agent_sdk.auth import Principal, issue_service_token
from fastapi import APIRouter, Depends, Header

from control_api.dependencies import authenticated_principal, settings
from control_api.v5_releases import V5ReleaseAPIError

router = APIRouter(prefix="/api/v5", tags=["v5-authoring-sessions"])
Identity = Annotated[Principal, Depends(authenticated_principal)]


async def _algorithm_call(
    principal: Principal,
    *,
    method: str,
    path: str,
    payload: dict[str, object] | None = None,
    headers: dict[str, str] | None = None,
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
    request_headers = {"Authorization": f"Bearer {token}"}
    if headers:
        request_headers.update(headers)
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(300.0, connect=3.0)
        ) as client:
            response = await client.request(
                method,
                f"{settings.algorithm_service_base_url.rstrip('/')}{path}",
                params={
                    "workspace_id": str(principal.workspace_id),
                    "request_id": request_id,
                },
                headers=request_headers,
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


@router.post(
    "/authoring-sessions",
    response_model=AuthoringSessionView,
    status_code=201,
)
async def create_session(
    body: CreateAuthoringSessionRequest,
    identity: Identity,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> AuthoringSessionView:
    return AuthoringSessionView.model_validate(
        await _algorithm_call(
            identity,
            method="POST",
            path="/internal/v5/authoring-sessions",
            payload=body.model_dump(mode="json"),
            headers={"Idempotency-Key": idempotency_key} if idempotency_key else None,
        )
    )


@router.get(
    "/authoring-sessions/{session_id}", response_model=AuthoringSessionView
)
async def get_session(
    session_id: UUID, identity: Identity
) -> AuthoringSessionView:
    return AuthoringSessionView.model_validate(
        await _algorithm_call(
            identity,
            method="GET",
            path=f"/internal/v5/authoring-sessions/{session_id}",
        )
    )


@router.get(
    "/authoring-sessions/{session_id}/messages",
    response_model=AuthoringMessagePage,
)
async def get_messages(
    session_id: UUID,
    identity: Identity,
    cursor: int | None = None,
    limit: int = 50,
) -> AuthoringMessagePage:
    return AuthoringMessagePage.model_validate(
        await _algorithm_call(
            identity,
            method="GET",
            path=(
                f"/internal/v5/authoring-sessions/{session_id}/messages"
                f"?cursor={cursor}&limit={limit}"
            ),
        )
    )


@router.post(
    "/authoring-sessions/{session_id}/turns",
    response_model=AuthoringTurnView,
    status_code=201,
)
async def create_turn(
    session_id: UUID,
    body: CreateAuthoringTurnRequest,
    identity: Identity,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> AuthoringTurnView:
    return AuthoringTurnView.model_validate(
        await _algorithm_call(
            identity,
            method="POST",
            path=f"/internal/v5/authoring-sessions/{session_id}/turns",
            payload=body.model_dump(mode="json"),
            headers={"Idempotency-Key": idempotency_key} if idempotency_key else None,
        )
    )


@router.post(
    "/authoring-sessions/{session_id}/close",
    response_model=AuthoringSessionView,
)
async def close_session(
    session_id: UUID,
    body: CloseAuthoringSessionRequest,
    identity: Identity,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> AuthoringSessionView:
    return AuthoringSessionView.model_validate(
        await _algorithm_call(
            identity,
            method="POST",
            path=f"/internal/v5/authoring-sessions/{session_id}/close",
            payload=body.model_dump(mode="json"),
            headers={"Idempotency-Key": idempotency_key} if idempotency_key else None,
        )
    )
