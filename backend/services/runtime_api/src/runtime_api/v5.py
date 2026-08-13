"""Internal V5 Runtime API backed exclusively by frozen execution snapshots."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from agent_contracts import (
    ActionExecution,
    CancelWorkflowRunV5Request,
    CancelWorkflowRunV5Response,
    ClaimHumanTaskV5Request,
    CreateWorkflowRunV5Request,
    HumanTaskSubmissionV5,
    HumanTaskV5,
    ProcessCaptureEvent,
    ResumeWorkflowRunV5Request,
    RuntimeDebuggerV5View,
    RuntimeEventV5,
    StageCheckpoint,
    SubmitHumanTaskV5Request,
    V5ErrorCode,
    V5ErrorDetail,
    V5ErrorResponse,
    WorkflowRunV5View,
)
from agent_sdk.auth import AuthenticationError, decode_service_token
from fastapi import APIRouter, Query, Request, status
from fastapi.responses import JSONResponse

from runtime_api.dependencies import database, settings
from runtime_api.v5_runtime import (
    RuntimeConflict,
    SnapshotIntegrityError,
    V5RuntimeEngine,
)
from runtime_api.v5_runtime.automatic_service import PersistentAutomaticRuntime
from runtime_api.v5_runtime.persistence import V5RuntimeRepository

router = APIRouter(tags=["v5"])
ERRORS: dict[int | str, dict[str, Any]] = {
    401: {"model": V5ErrorResponse},
    403: {"model": V5ErrorResponse},
    404: {"model": V5ErrorResponse},
    409: {"model": V5ErrorResponse},
    422: {"model": V5ErrorResponse},
}
engine = V5RuntimeEngine()
persistence_enabled = True


class V5RuntimeAPIError(Exception):
    def __init__(self, status_code: int, code: V5ErrorCode, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def runtime_error_response(exc: V5RuntimeAPIError) -> JSONResponse:
    error = V5ErrorResponse(error=V5ErrorDetail(code=exc.code, message=exc.message))
    return JSONResponse(
        status_code=exc.status_code,
        content=error.model_dump(mode="json"),
    )


@dataclass(frozen=True)
class RuntimeIdentity:
    actor_id: UUID
    workspace_id: UUID | None
    permissions: frozenset[str]


def _identity(request: Request) -> RuntimeIdentity:
    authorization = request.headers.get("Authorization")
    if authorization and authorization.startswith("Bearer "):
        try:
            claims = decode_service_token(
                authorization.removeprefix("Bearer "),
                audience=settings.runtime_service_audience,
                public_key=settings.service_jwt_public_key,
                settings=settings,
            )
        except AuthenticationError as exc:
            raise V5RuntimeAPIError(401, V5ErrorCode.FORBIDDEN, str(exc)) from exc
        request_id = request.headers.get("X-Request-ID")
        if request_id is not None and request_id != claims.request_id:
            raise V5RuntimeAPIError(403, V5ErrorCode.FORBIDDEN, "service token scope mismatch")
        if claims.actor_user_id is None:
            raise V5RuntimeAPIError(
                403, V5ErrorCode.FORBIDDEN, "service token has no actor user id"
            )
        return RuntimeIdentity(
            actor_id=claims.actor_user_id,
            workspace_id=UUID(claims.workspace_id),
            permissions=frozenset(claims.permissions),
        )
    if not settings.is_production:
        actor = request.headers.get("X-Actor-ID")
        workspace = request.headers.get("X-Workspace-ID")
        try:
            return RuntimeIdentity(
                actor_id=UUID(actor) if actor else UUID(int=0),
                workspace_id=UUID(workspace) if workspace else None,
                permissions=frozenset(
                    {
                        "provider.invoke",
                        "human_task.view",
                        "human_task.submit",
                        "human_task.claim",
                    }
                ),
            )
        except ValueError as exc:
            raise V5RuntimeAPIError(
                422, V5ErrorCode.INVALID_CONTRACT, "invalid local identity header"
            ) from exc
    raise V5RuntimeAPIError(401, V5ErrorCode.FORBIDDEN, "missing service bearer token")


def _require_permission(identity: RuntimeIdentity, permission: str) -> None:
    if permission not in identity.permissions:
        raise V5RuntimeAPIError(
            403,
            V5ErrorCode.FORBIDDEN,
            f"missing required permission: {permission}",
        )


def _workspace(identity: RuntimeIdentity, requested: UUID | None = None) -> UUID:
    workspace_id = requested or identity.workspace_id
    if workspace_id is None:
        raise V5RuntimeAPIError(403, V5ErrorCode.FORBIDDEN, "workspace identity is required")
    if identity.workspace_id is not None and identity.workspace_id != workspace_id:
        raise V5RuntimeAPIError(403, V5ErrorCode.FORBIDDEN, "workspace scope mismatch")
    return workspace_id


def _translate(exc: Exception) -> V5RuntimeAPIError:
    if isinstance(exc, KeyError):
        return V5RuntimeAPIError(404, V5ErrorCode.NOT_FOUND, str(exc).strip("'"))
    if isinstance(exc, SnapshotIntegrityError):
        return V5RuntimeAPIError(409, V5ErrorCode.SNAPSHOT_MISMATCH, str(exc))
    message = str(exc)
    code = (
        V5ErrorCode.STALE_REVISION
        if "STALE_REVISION" in message
        else V5ErrorCode.IDEMPOTENCY_CONFLICT
        if "IDEMPOTENCY_CONFLICT" in message
        else V5ErrorCode.FORBIDDEN
        if "FORBIDDEN" in message
        else V5ErrorCode.VALIDATION_FAILED
        if "VALIDATION_FAILED" in message
        else V5ErrorCode.INVALID_STATE_TRANSITION
    )
    status_code = 403 if code is V5ErrorCode.FORBIDDEN else 409
    return V5RuntimeAPIError(status_code, code, message)


@router.post(
    "/internal/v5/workflow-releases/{release_id}/runs",
    response_model=WorkflowRunV5View,
    status_code=status.HTTP_202_ACCEPTED,
    responses=ERRORS,
)
async def create_workflow_run(
    release_id: UUID, body: CreateWorkflowRunV5Request, request: Request
) -> WorkflowRunV5View:
    identity = _identity(request)
    if str(release_id) != body.release_ref.id:
        raise V5RuntimeAPIError(409, V5ErrorCode.HASH_MISMATCH, "release_id mismatch")
    if identity.workspace_id is not None and identity.workspace_id != body.workspace_id:
        raise V5RuntimeAPIError(403, V5ErrorCode.FORBIDDEN, "workspace scope mismatch")
    try:
        if persistence_enabled:
            async with database.session(
                workspace_id=_workspace(identity, body.workspace_id)
            ) as session:
                result = await V5RuntimeRepository(
                    session, workspace_id=body.workspace_id
                ).create_run(body, actor_id=identity.actor_id)
            await PersistentAutomaticRuntime(database, settings).drive(
                workspace_id=body.workspace_id,
                run_id=result.id,
                actor_permissions=identity.permissions,
            )
            async with database.session(workspace_id=body.workspace_id) as session:
                loaded = await V5RuntimeRepository(session, workspace_id=body.workspace_id).load(
                    result.id
                )
                return loaded.require_run(result.id)
        return engine.create_run(body, actor_id=identity.actor_id)
    except (RuntimeConflict, SnapshotIntegrityError) as exc:
        raise _translate(exc) from exc


@router.get("/internal/v5/runs/{run_id}", response_model=WorkflowRunV5View, responses=ERRORS)
async def get_workflow_run(run_id: UUID, request: Request) -> WorkflowRunV5View:
    identity = _identity(request)
    try:
        if persistence_enabled:
            workspace_id = _workspace(identity)
            async with database.session(workspace_id=workspace_id) as session:
                loaded = await V5RuntimeRepository(session, workspace_id=workspace_id).load(run_id)
                return loaded.require_run(run_id)
        return engine.require_run(run_id)
    except KeyError as exc:
        raise _translate(exc) from exc


@router.get(
    "/internal/v5/runs/{run_id}/action-executions",
    response_model=list[ActionExecution],
    responses=ERRORS,
)
async def list_action_executions(run_id: UUID, request: Request) -> list[ActionExecution]:
    identity = _identity(request)
    try:
        if persistence_enabled:
            workspace_id = _workspace(identity)
            async with database.session(workspace_id=workspace_id) as session:
                loaded = await V5RuntimeRepository(session, workspace_id=workspace_id).load(run_id)
                return loaded.action_executions[run_id]
        engine.require_run(run_id)
        return engine.action_executions[run_id]
    except KeyError as exc:
        raise _translate(exc) from exc


@router.get(
    "/internal/v5/runs/{run_id}/checkpoints",
    response_model=list[StageCheckpoint],
    responses=ERRORS,
)
async def list_stage_checkpoints(run_id: UUID, request: Request) -> list[StageCheckpoint]:
    identity = _identity(request)
    try:
        if persistence_enabled:
            workspace_id = _workspace(identity)
            async with database.session(workspace_id=workspace_id) as session:
                loaded = await V5RuntimeRepository(session, workspace_id=workspace_id).load(run_id)
                return loaded.checkpoints[run_id]
        engine.require_run(run_id)
        return engine.checkpoints[run_id]
    except KeyError as exc:
        raise _translate(exc) from exc


@router.get(
    "/internal/v5/runs/{run_id}/process-captures",
    response_model=list[ProcessCaptureEvent],
    responses=ERRORS,
)
async def list_process_captures(run_id: UUID, request: Request) -> list[ProcessCaptureEvent]:
    identity = _identity(request)
    try:
        if persistence_enabled:
            workspace_id = _workspace(identity)
            async with database.session(workspace_id=workspace_id) as session:
                loaded = await V5RuntimeRepository(session, workspace_id=workspace_id).load(run_id)
                return loaded.process_capture_events[run_id]
        engine.require_run(run_id)
        return engine.process_capture_events[run_id]
    except KeyError as exc:
        raise _translate(exc) from exc


@router.get(
    "/internal/v5/human-tasks",
    response_model=list[HumanTaskV5],
    responses=ERRORS,
)
async def list_human_tasks(
    request: Request,
    scope: str = Query(default="available", pattern="^(available|mine|all)$"),
) -> list[HumanTaskV5]:
    identity = _identity(request)
    _require_permission(identity, "human_task.view")
    try:
        if persistence_enabled:
            workspace_id = _workspace(identity)
            async with database.session(workspace_id=workspace_id) as session:
                return await V5RuntimeRepository(session, workspace_id=workspace_id).list_tasks(
                    actor_id=identity.actor_id, scope=scope
                )
        engine.reconcile_overdue_tasks()
        tasks = list(engine.human_tasks.values())
        if scope == "available":
            return [item for item in tasks if item.status == "AVAILABLE"]
        if scope == "mine":
            return [item for item in tasks if item.claimed_by == identity.actor_id]
        return tasks
    except ValueError as exc:
        raise _translate(exc) from exc


@router.get(
    "/internal/v5/human-tasks/{task_id}",
    response_model=HumanTaskV5,
    responses=ERRORS,
)
async def get_human_task(task_id: UUID, request: Request) -> HumanTaskV5:
    identity = _identity(request)
    _require_permission(identity, "human_task.view")
    try:
        if persistence_enabled:
            workspace_id = _workspace(identity)
            async with database.session(workspace_id=workspace_id) as session:
                repository = V5RuntimeRepository(session, workspace_id=workspace_id)
                await repository.reconcile_overdue_tasks()
                run_id = await repository.run_id_for_task(task_id)
                loaded = await repository.load(run_id)
                return loaded.require_task(task_id)
        engine.reconcile_overdue_tasks()
        return engine.require_task(task_id)
    except KeyError as exc:
        raise _translate(exc) from exc


@router.post(
    "/internal/v5/human-tasks/{task_id}/claim",
    response_model=HumanTaskV5,
    responses=ERRORS,
)
async def claim_human_task(
    task_id: UUID, body: ClaimHumanTaskV5Request, request: Request
) -> HumanTaskV5:
    identity = _identity(request)
    _require_permission(identity, "human_task.claim")
    try:
        if persistence_enabled:
            workspace_id = _workspace(identity)
            async with database.session(workspace_id=workspace_id) as session:
                repository = V5RuntimeRepository(session, workspace_id=workspace_id)
                run_id = await repository.run_id_for_task(task_id)
                loaded = await repository.load(run_id, for_update=True)
                result = loaded.claim_task(task_id, body, actor_id=identity.actor_id)
                await repository.persist(loaded, run_id, actor_id=identity.actor_id)
                return result
        return engine.claim_task(task_id, body, actor_id=identity.actor_id)
    except (KeyError, RuntimeConflict) as exc:
        raise _translate(exc) from exc


@router.post(
    "/internal/v5/human-tasks/{task_id}/submissions",
    response_model=HumanTaskSubmissionV5,
    responses=ERRORS,
)
async def submit_human_task(
    task_id: UUID, body: SubmitHumanTaskV5Request, request: Request
) -> HumanTaskSubmissionV5:
    identity = _identity(request)
    _require_permission(identity, "human_task.submit")
    try:
        if persistence_enabled:
            workspace_id = _workspace(identity)
            async with database.session(workspace_id=workspace_id) as session:
                repository = V5RuntimeRepository(session, workspace_id=workspace_id)
                run_id = await repository.run_id_for_task(task_id)
                loaded = await repository.load(run_id, for_update=True)
                result = loaded.submit_task(task_id, body, actor_id=identity.actor_id)
                await repository.persist(
                    loaded,
                    run_id,
                    actor_id=identity.actor_id,
                    submission_requests={(task_id, body.submission_id): body},
                )
            await PersistentAutomaticRuntime(database, settings).drive(
                workspace_id=workspace_id,
                run_id=run_id,
                actor_permissions=identity.permissions,
            )
            return result
        return engine.submit_task(task_id, body, actor_id=identity.actor_id)
    except (KeyError, RuntimeConflict, SnapshotIntegrityError) as exc:
        raise _translate(exc) from exc


@router.post(
    "/internal/v5/runs/{run_id}/resume",
    response_model=WorkflowRunV5View,
    responses=ERRORS,
)
async def resume_workflow_run(
    run_id: UUID, body: ResumeWorkflowRunV5Request, request: Request
) -> WorkflowRunV5View:
    identity = _identity(request)
    try:
        if persistence_enabled:
            workspace_id = _workspace(identity)
            async with database.session(workspace_id=workspace_id) as session:
                repository = V5RuntimeRepository(session, workspace_id=workspace_id)
                loaded = await repository.load(run_id, for_update=True)
                loaded.resume(run_id, body)
                await repository.persist(loaded, run_id)
            await PersistentAutomaticRuntime(database, settings).drive(
                workspace_id=workspace_id,
                run_id=run_id,
                actor_permissions=identity.permissions,
            )
            async with database.session(workspace_id=workspace_id) as session:
                loaded = await V5RuntimeRepository(session, workspace_id=workspace_id).load(run_id)
                return loaded.require_run(run_id)
        return engine.resume(run_id, body)
    except (KeyError, RuntimeConflict, SnapshotIntegrityError) as exc:
        raise _translate(exc) from exc


@router.post(
    "/internal/v5/runs/{run_id}/cancel",
    response_model=CancelWorkflowRunV5Response,
    responses=ERRORS,
)
async def cancel_workflow_run(
    run_id: UUID, body: CancelWorkflowRunV5Request, request: Request
) -> CancelWorkflowRunV5Response:
    identity = _identity(request)
    try:
        if persistence_enabled:
            workspace_id = _workspace(identity)
            async with database.session(workspace_id=workspace_id) as session:
                repository = V5RuntimeRepository(session, workspace_id=workspace_id)
                loaded = await repository.load(run_id, for_update=True)
                result = loaded.cancel(run_id, body)
                await repository.persist(loaded, run_id, actor_id=identity.actor_id)
                return result
        return engine.cancel(run_id, body)
    except (KeyError, RuntimeConflict) as exc:
        raise _translate(exc) from exc


@router.get(
    "/internal/v5/runs/{run_id}/debugger",
    response_model=RuntimeDebuggerV5View,
    responses=ERRORS,
)
async def get_runtime_debugger(run_id: UUID, request: Request) -> RuntimeDebuggerV5View:
    identity = _identity(request)
    try:
        if persistence_enabled:
            workspace_id = _workspace(identity)
            async with database.session(workspace_id=workspace_id) as session:
                loaded = await V5RuntimeRepository(session, workspace_id=workspace_id).load(run_id)
                return loaded.debugger(run_id)
        return engine.debugger(run_id)
    except (KeyError, SnapshotIntegrityError) as exc:
        raise _translate(exc) from exc


@router.get(
    "/internal/v5/runs/{run_id}/events",
    response_model=list[RuntimeEventV5],
    responses=ERRORS,
)
async def list_runtime_events(
    run_id: UUID,
    request: Request,
    after_sequence: int = Query(default=0, ge=0),
) -> list[RuntimeEventV5]:
    identity = _identity(request)
    try:
        if persistence_enabled:
            workspace_id = _workspace(identity)
            async with database.session(workspace_id=workspace_id) as session:
                loaded = await V5RuntimeRepository(session, workspace_id=workspace_id).load(run_id)
                return [item for item in loaded.events[run_id] if item.sequence > after_sequence]
        engine.require_run(run_id)
        return [item for item in engine.events[run_id] if item.sequence > after_sequence]
    except KeyError as exc:
        raise _translate(exc) from exc
