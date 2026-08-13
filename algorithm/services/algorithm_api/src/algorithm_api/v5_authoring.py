"""Authenticated internal API for V5 conversation authoring."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from agent_contracts import (
    ConfirmWorkflowCandidateRequest,
    StageFlowCandidateView,
    StageFlowPatch,
    V5ErrorCode,
    V5ErrorDetail,
    V5ErrorResponse,
    WorkflowCandidateView,
    WorkflowPatch,
    WorkflowRevision,
)
from fastapi import APIRouter, Depends, Header, Request, status
from fastapi.responses import JSONResponse
from workflow_core import CandidateConflict, PatchRejected

from algorithm_api.auth import ServiceAuthenticationError, decode_business_token
from algorithm_api.v5_authoring_repository import V5AuthoringRepository

router = APIRouter(prefix="/internal/v5", tags=["v5-authoring"])


class AuthoringAPIError(Exception):
    def __init__(self, status_code: int, code: V5ErrorCode, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def authoring_error_response(exc: AuthoringAPIError) -> JSONResponse:
    payload = V5ErrorResponse(
        error=V5ErrorDetail(code=exc.code, message=exc.message)
    )
    return JSONResponse(
        status_code=exc.status_code,
        content=payload.model_dump(mode="json"),
    )


@dataclass(frozen=True)
class AuthoringContext:
    repository: V5AuthoringRepository
    actor_id: str


async def authoring_context(
    request: Request,
    workspace_id: UUID,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> AsyncIterator[AuthoringContext]:
    if not authorization or not authorization.startswith("Bearer "):
        raise AuthoringAPIError(401, V5ErrorCode.FORBIDDEN, "missing service bearer token")
    try:
        claims = decode_business_token(
            authorization.removeprefix("Bearer "), request.app.state.v5_settings
        )
    except ServiceAuthenticationError as exc:
        raise AuthoringAPIError(401, V5ErrorCode.FORBIDDEN, str(exc)) from exc
    if claims.workspace_id != str(workspace_id) or claims.request_id != request_id:
        raise AuthoringAPIError(403, V5ErrorCode.FORBIDDEN, "service token scope mismatch")
    async with request.app.state.v5_database.session(workspace_id=workspace_id) as session:
        yield AuthoringContext(
            repository=V5AuthoringRepository(session, workspace_id=workspace_id),
            actor_id=claims.actor_subject or claims.sub,
        )


Context = Annotated[AuthoringContext, Depends(authoring_context)]


def _translate(exc: Exception) -> AuthoringAPIError:
    if isinstance(exc, KeyError):
        return AuthoringAPIError(404, V5ErrorCode.NOT_FOUND, str(exc).strip("'"))
    if isinstance(exc, PatchRejected):
        return AuthoringAPIError(422, V5ErrorCode.INVALID_PATCH, str(exc))
    message = str(exc)
    code = (
        V5ErrorCode.STALE_REVISION
        if "STALE" in message
        else V5ErrorCode.HASH_MISMATCH
        if "hash mismatch" in message.lower()
        else V5ErrorCode.INVALID_STATE_TRANSITION
        if "INVALID_STATE_TRANSITION" in message
        else V5ErrorCode.CONFLICT
    )
    return AuthoringAPIError(409, code, message)


@router.post(
    "/workflows/{workflow_id}/patches",
    response_model=WorkflowCandidateView,
    status_code=status.HTTP_201_CREATED,
)
async def propose_workflow_patch(
    workflow_id: str, body: WorkflowPatch, context: Context
) -> WorkflowCandidateView:
    if body.workflow_id != workflow_id:
        raise AuthoringAPIError(422, V5ErrorCode.INVALID_PATCH, "workflow_id mismatch")
    try:
        view = await context.repository.propose(body, actor_id=context.actor_id)
    except (KeyError, CandidateConflict, PatchRejected) as exc:
        raise _translate(exc) from exc
    assert isinstance(view, WorkflowCandidateView)
    return view


@router.post(
    "/workflows/{workflow_id}/stages/{stage_id}/patches",
    response_model=StageFlowCandidateView,
    status_code=status.HTTP_201_CREATED,
)
async def propose_stage_flow_patch(
    workflow_id: str,
    stage_id: str,
    body: StageFlowPatch,
    context: Context,
) -> StageFlowCandidateView:
    if body.workflow_id != workflow_id or body.stage_id != stage_id:
        raise AuthoringAPIError(422, V5ErrorCode.INVALID_PATCH, "Workflow or Stage id mismatch")
    try:
        view = await context.repository.propose(body, actor_id=context.actor_id)
    except (KeyError, CandidateConflict, PatchRejected) as exc:
        raise _translate(exc) from exc
    assert isinstance(view, StageFlowCandidateView)
    return view


@router.get(
    "/workflow-revisions/{revision_id}",
    response_model=WorkflowRevision,
)
async def get_workflow_revision_by_id(
    revision_id: UUID, context: Context
) -> WorkflowRevision:
    try:
        return await context.repository.revision_by_id(revision_id)
    except KeyError as exc:
        raise _translate(exc) from exc


@router.get(
    "/workflows/{workflow_id}/revisions/{revision}",
    response_model=WorkflowRevision,
)
async def get_workflow_revision(
    workflow_id: str, revision: int, context: Context
) -> WorkflowRevision:
    try:
        return await context.repository.revision(workflow_id, revision)
    except KeyError as exc:
        raise _translate(exc) from exc


@router.get(
    "/workflows/{workflow_id}/candidate",
    response_model=WorkflowCandidateView,
)
async def get_workflow_candidate(
    workflow_id: str, context: Context
) -> WorkflowCandidateView:
    try:
        view = await context.repository.candidate(workflow_id)
    except KeyError as exc:
        raise _translate(exc) from exc
    assert isinstance(view, WorkflowCandidateView)
    return view


@router.post(
    "/workflows/{workflow_id}/patches/{patch_id}/confirm",
    response_model=WorkflowRevision,
    status_code=status.HTTP_201_CREATED,
)
async def confirm_workflow_patch(
    workflow_id: str,
    patch_id: UUID,
    body: ConfirmWorkflowCandidateRequest,
    context: Context,
) -> WorkflowRevision:
    if body.patch_id != patch_id:
        raise AuthoringAPIError(409, V5ErrorCode.HASH_MISMATCH, "patch_id mismatch")
    try:
        revision = await context.repository.confirm(
            patch_id, body, actor_id=context.actor_id
        )
    except (KeyError, CandidateConflict) as exc:
        raise _translate(exc) from exc
    if revision.workflow_id != workflow_id:
        raise AuthoringAPIError(404, V5ErrorCode.NOT_FOUND, "Workflow Patch not found")
    return revision


@router.post(
    "/workflows/{workflow_id}/candidates/{candidate_id}/confirm",
    response_model=WorkflowRevision,
    status_code=status.HTTP_201_CREATED,
    include_in_schema=False,
)
async def confirm_workflow_candidate_alias(
    workflow_id: str,
    candidate_id: UUID,
    body: ConfirmWorkflowCandidateRequest,
    context: Context,
) -> WorkflowRevision:
    if body.candidate_id != candidate_id:
        raise AuthoringAPIError(409, V5ErrorCode.HASH_MISMATCH, "candidate_id mismatch")
    return await confirm_workflow_patch(workflow_id, body.patch_id, body, context)
