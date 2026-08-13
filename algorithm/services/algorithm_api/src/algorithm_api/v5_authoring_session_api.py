"""Authenticated internal API for V5 Authoring Sessions."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from agent_contracts import (
    AuthoringMessagePage,
    AuthoringSessionView,
    AuthoringTurnView,
    CloseAuthoringSessionRequest,
    CreateAuthoringSessionRequest,
    CreateAuthoringTurnRequest,
    V5ErrorCode,
)
from fastapi import APIRouter, Depends, Header, Query, Request, status

from algorithm_api.auth import ServiceAuthenticationError, decode_business_token
from algorithm_api.v5_authoring import AuthoringAPIError
from algorithm_api.v5_authoring_session_service import (
    AuthoringSessionService,
    make_session_service,
)

router = APIRouter(prefix="/internal/v5", tags=["v5-authoring-sessions"])


@dataclass(frozen=True)
class AuthoringSessionContext:
    service: AuthoringSessionService


async def authoring_session_context(
    request: Request,
    workspace_id: UUID,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> AsyncIterator[AuthoringSessionContext]:
    if not authorization or not authorization.startswith("Bearer "):
        raise AuthoringAPIError(401, V5ErrorCode.FORBIDDEN, "missing service bearer token")
    try:
        claims = decode_business_token(
            authorization.removeprefix("Bearer "), request.app.state.v5_settings
        )
    except ServiceAuthenticationError as exc:
        raise AuthoringAPIError(401, V5ErrorCode.FORBIDDEN, str(exc)) from exc
    if (
        claims.workspace_id != str(workspace_id)
        or claims.request_id != request_id
        or claims.business_task_id != "workflow-authoring"
    ):
        raise AuthoringAPIError(403, V5ErrorCode.FORBIDDEN, "service token scope mismatch")
    async with request.app.state.v5_database.session(workspace_id=workspace_id) as session:
        service = make_session_service(
            session=session,
            workspace_id=workspace_id,
            actor_id=claims.actor_subject or claims.sub,
            settings=request.app.state.v5_settings,
        )
        yield AuthoringSessionContext(service=service)


Context = Annotated[AuthoringSessionContext, Depends(authoring_session_context)]


def _translate(exc: Exception) -> AuthoringAPIError:
    if isinstance(exc, KeyError):
        return AuthoringAPIError(404, V5ErrorCode.NOT_FOUND, str(exc).strip("'"))
    if isinstance(exc, AuthoringAPIError):
        return exc
    from workflow_core import CandidateConflict

    if isinstance(exc, CandidateConflict):
        return AuthoringAPIError(409, V5ErrorCode.CONFLICT, str(exc))
    return AuthoringAPIError(409, V5ErrorCode.CONFLICT, str(exc))


@router.post(
    "/authoring-sessions",
    response_model=AuthoringSessionView,
    status_code=status.HTTP_201_CREATED,
)
async def create_authoring_session(
    body: CreateAuthoringSessionRequest, context: Context
) -> AuthoringSessionView:
    try:
        return await context.service.create_session(body)
    except (KeyError, AuthoringAPIError) as exc:
        raise _translate(exc) from exc


@router.get(
    "/authoring-sessions/{session_id}",
    response_model=AuthoringSessionView,
)
async def get_authoring_session(
    session_id: UUID, context: Context
) -> AuthoringSessionView:
    try:
        return await context.service.session_view(session_id)
    except KeyError as exc:
        raise _translate(exc) from exc


@router.get(
    "/authoring-sessions/{session_id}/messages",
    response_model=AuthoringMessagePage,
)
async def get_authoring_messages(
    session_id: UUID,
    context: Context,
    cursor: int | None = Query(default=None, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
) -> AuthoringMessagePage:
    try:
        return await context.service.message_page(
            session_id, cursor=cursor, limit=limit
        )
    except KeyError as exc:
        raise _translate(exc) from exc


@router.post(
    "/authoring-sessions/{session_id}/turns",
    response_model=AuthoringTurnView,
    status_code=status.HTTP_201_CREATED,
)
async def create_authoring_turn(
    session_id: UUID,
    body: CreateAuthoringTurnRequest,
    context: Context,
) -> AuthoringTurnView:
    from workflow_core import CandidateConflict

    try:
        return await context.service.create_turn(session_id, body)
    except (KeyError, CandidateConflict, AuthoringAPIError) as exc:
        raise _translate(exc) from exc


@router.post(
    "/authoring-sessions/{session_id}/close",
    response_model=AuthoringSessionView,
)
async def close_authoring_session(
    session_id: UUID,
    body: CloseAuthoringSessionRequest,
    context: Context,
) -> AuthoringSessionView:
    try:
        return await context.service.close_session(session_id)
    except (KeyError, AuthoringAPIError) as exc:
        raise _translate(exc) from exc
