"""Public V5 all-Human Build Candidate and release endpoints."""

from __future__ import annotations

import asyncio
import io
from contextlib import suppress
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID, uuid4

import httpx
from agent_contracts import (
    ActionExecution,
    CancelWorkflowRunV5Request,
    CancelWorkflowRunV5Response,
    ClaimHumanTaskV5Request,
    ConfirmWorkflowBuildCandidateRequest,
    CreateHumanFirstBuildCandidateRequest,
    CreateWorkflowRunV5Request,
    ExecutionPlanSnapshot,
    HumanTaskSubmissionV5,
    HumanTaskV5,
    ProcessCaptureEvent,
    PublishWorkflowReleaseRequest,
    ResumeWorkflowRunV5Request,
    RuntimeDebuggerV5View,
    RuntimeEventV5,
    StageCheckpoint,
    SubmitHumanTaskV5Request,
    V5ErrorCode,
    V5ErrorDetail,
    V5ErrorResponse,
    WorkflowBuildCandidate,
    WorkflowBuildReview,
    WorkflowCompileJobViewV5,
    WorkflowReleaseV5,
    WorkflowRevision,
    WorkflowRunV5View,
)
from agent_sdk.artifacts import ArtifactObjectStore
from agent_sdk.auth import Principal, issue_service_token
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from control_api.dependencies import authenticated_principal, database, settings
from control_api.v5_human_build import BuildConflict
from control_api.v5_release_compiler import CompileRejected
from control_api.v5_release_repository import V5ReleaseRepository
from control_api.v5_release_service import V5ReleaseEngine

ERRORS: dict[int | str, dict[str, Any]] = {
    400: {"model": V5ErrorResponse},
    401: {"model": V5ErrorResponse},
    403: {"model": V5ErrorResponse},
    404: {"model": V5ErrorResponse},
    409: {"model": V5ErrorResponse},
    422: {"model": V5ErrorResponse},
    503: {"model": V5ErrorResponse},
}
router = APIRouter(
    prefix="/api/v5", tags=["v5-workflow-releases"], responses=ERRORS
)
engine = V5ReleaseEngine()
persistence_enabled = True
release_artifact_store = ArtifactObjectStore(settings)
Identity = Annotated[Principal, Depends(authenticated_principal)]


class V5ReleaseAPIError(Exception):
    def __init__(self, status_code: int, code: V5ErrorCode, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def release_error_response(exc: V5ReleaseAPIError) -> JSONResponse:
    error = V5ErrorResponse(error=V5ErrorDetail(code=exc.code, message=exc.message))
    return JSONResponse(
        status_code=exc.status_code,
        content=error.model_dump(mode="json"),
    )


async def _load_revision(
    revision_id: UUID, *, principal: Principal
) -> WorkflowRevision:
    existing = engine.revisions.get(revision_id)
    if existing is not None:
        if existing.workspace_id != principal.workspace_id:
            raise V5ReleaseAPIError(404, V5ErrorCode.NOT_FOUND, "Workflow Revision not found")
        return existing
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
        permissions=sorted(item.value for item in principal.permissions),
    )
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=3.0)) as client:
            response = await client.get(
                (
                    f"{settings.algorithm_service_base_url.rstrip('/')}"
                    f"/internal/v5/workflow-revisions/{revision_id}"
                ),
                params={
                    "workspace_id": str(principal.workspace_id),
                    "request_id": request_id,
                },
                headers={"Authorization": f"Bearer {token}"},
            )
    except httpx.HTTPError as exc:
        raise V5ReleaseAPIError(
            503, V5ErrorCode.CONFLICT, "Algorithm authoring service is unavailable"
        ) from exc
    if response.status_code == 404:
        raise V5ReleaseAPIError(404, V5ErrorCode.NOT_FOUND, "Workflow Revision not found")
    if response.status_code >= 400:
        raise V5ReleaseAPIError(
            response.status_code,
            V5ErrorCode.CONFLICT,
            "Algorithm authoring service rejected the revision read",
        )
    revision = WorkflowRevision.model_validate(response.json())
    if revision.workspace_id != principal.workspace_id:
        raise V5ReleaseAPIError(404, V5ErrorCode.NOT_FOUND, "Workflow Revision not found")
    engine.register_revision(revision)
    return revision


async def _runtime_call(
    principal: Principal,
    *,
    method: str,
    path: str,
    payload: dict[str, object] | None = None,
) -> dict[str, object] | list[object]:
    request_id = str(uuid4())
    token = issue_service_token(
        subject=settings.business_service_name,
        audience=settings.runtime_service_audience,
        request_id=request_id,
        business_task_id="workflow-run",
        workspace_id=str(principal.workspace_id),
        settings=settings,
        actor_subject=principal.subject,
        actor_user_id=principal.user_id,
        permissions=sorted(item.value for item in principal.permissions),
    )
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=3.0)) as client:
            response = await client.request(
                method,
                f"{settings.runtime_service_base_url.rstrip('/')}{path}",
                headers={
                    "Authorization": f"Bearer {token}",
                    "X-Request-ID": request_id,
                },
                json=payload,
            )
    except httpx.HTTPError as exc:
        raise V5ReleaseAPIError(
            503, V5ErrorCode.CONFLICT, "Runtime service is unavailable"
        ) from exc
    try:
        body = response.json()
    except ValueError as exc:
        raise V5ReleaseAPIError(
            502, V5ErrorCode.CONFLICT, "Runtime service returned an invalid response"
        ) from exc
    if response.status_code >= 400:
        error = body.get("error", {}) if isinstance(body, dict) else {}
        raw_code = error.get("code", V5ErrorCode.CONFLICT)
        try:
            code = V5ErrorCode(raw_code)
        except ValueError:
            code = V5ErrorCode.CONFLICT
        message = str(error.get("message", "Runtime request failed"))
        raise V5ReleaseAPIError(response.status_code, code, message)
    if not isinstance(body, (dict, list)):
        raise V5ReleaseAPIError(
            502, V5ErrorCode.CONFLICT, "Runtime service returned an invalid response shape"
        )
    return body


def _translate(exc: Exception) -> V5ReleaseAPIError:
    if isinstance(exc, KeyError):
        return V5ReleaseAPIError(404, V5ErrorCode.NOT_FOUND, str(exc).strip("'"))
    message = str(exc)
    code = (
        V5ErrorCode.HASH_MISMATCH
        if "HASH_MISMATCH" in message
        else V5ErrorCode.IDEMPOTENCY_CONFLICT
        if "IDEMPOTENCY_CONFLICT" in message
        else V5ErrorCode.INVALID_STATE_TRANSITION
        if "STATE" in message or "CONFIRMED" in message
        else V5ErrorCode.VALIDATION_FAILED
    )
    return V5ReleaseAPIError(409, code, message)


@router.post(
    "/workflow-build-candidates",
    response_model=WorkflowBuildCandidate,
    status_code=201,
)
async def create_build_candidate(
    body: CreateHumanFirstBuildCandidateRequest, identity: Identity
) -> WorkflowBuildCandidate:
    revision = await _load_revision(body.workflow_revision_id, principal=identity)
    try:
        if persistence_enabled:
            async with database.session(workspace_id=identity.workspace_id) as session:
                return await V5ReleaseRepository(
                    session, workspace_id=identity.workspace_id
                ).create_candidate(revision, body, actor_id=identity.user_id)
        return engine.create_candidate(body)
    except (KeyError, BuildConflict, ValueError) as exc:
        raise _translate(exc) from exc


@router.get(
    "/workflow-build-candidates/{candidate_id}",
    response_model=WorkflowBuildCandidate,
)
async def get_build_candidate(
    candidate_id: UUID, identity: Identity
) -> WorkflowBuildCandidate:
    try:
        if persistence_enabled:
            async with database.session(workspace_id=identity.workspace_id) as session:
                return await V5ReleaseRepository(
                    session, workspace_id=identity.workspace_id
                ).candidate(candidate_id)
        try:
            return engine.candidates[candidate_id]
        except KeyError as exc:
            raise KeyError("Build Candidate not found") from exc
    except KeyError as exc:
        raise _translate(exc) from exc


@router.get(
    "/workflow-build-candidates/{candidate_id}/review",
    response_model=WorkflowBuildReview,
)
async def review_build_candidate(
    candidate_id: UUID, identity: Identity
) -> WorkflowBuildReview:
    try:
        if persistence_enabled:
            async with database.session(workspace_id=identity.workspace_id) as session:
                return await V5ReleaseRepository(
                    session, workspace_id=identity.workspace_id
                ).review(candidate_id)
        return engine.review(candidate_id)
    except KeyError as exc:
        raise _translate(exc) from exc


@router.post(
    "/workflow-build-candidates/{candidate_id}/confirm",
    response_model=WorkflowBuildCandidate,
)
async def confirm_build_candidate(
    candidate_id: UUID,
    body: ConfirmWorkflowBuildCandidateRequest,
    identity: Identity,
) -> WorkflowBuildCandidate:
    if body.candidate_id != candidate_id:
        raise V5ReleaseAPIError(409, V5ErrorCode.HASH_MISMATCH, "candidate_id mismatch")
    try:
        if persistence_enabled:
            async with database.session(workspace_id=identity.workspace_id) as session:
                return await V5ReleaseRepository(
                    session, workspace_id=identity.workspace_id
                ).confirm(
                    candidate_id,
                    body,
                    actor_id=identity.user_id,
                    confirmed_at=datetime.now(UTC),
                )
        return engine.confirm(
            candidate_id,
            body,
            actor_id=identity.user_id,
            confirmed_at=datetime.now(UTC),
        )
    except (KeyError, BuildConflict, ValueError) as exc:
        raise _translate(exc) from exc


@router.post(
    "/workflow-build-candidates/{candidate_id}/compile",
    response_model=WorkflowCompileJobViewV5,
    status_code=202,
)
async def compile_build_candidate(
    candidate_id: UUID,
    body: PublishWorkflowReleaseRequest,
    identity: Identity,
) -> WorkflowCompileJobViewV5:
    if body.build_candidate_id != candidate_id:
        raise V5ReleaseAPIError(409, V5ErrorCode.HASH_MISMATCH, "candidate_id mismatch")
    revision = await _load_revision(body.workflow_revision_id, principal=identity)
    uploaded_key: str | None = None
    try:
        if persistence_enabled:
            async with database.session(workspace_id=identity.workspace_id) as session:
                result = await V5ReleaseRepository(
                    session, workspace_id=identity.workspace_id
                ).compile(revision, candidate_id, body, actor_id=identity.user_id)
                if result.package is not None:
                    uploaded_key = result.package.release.object_key
                    await asyncio.to_thread(
                        release_artifact_store.upload,
                        uploaded_key,
                        io.BytesIO(result.package.content),
                        content_type="application/zip",
                    )
                return result.job
        return engine.compile(candidate_id, body, actor_id=identity.user_id)
    except (KeyError, CompileRejected, ValueError) as exc:
        if uploaded_key is not None:
            with suppress(Exception):
                await asyncio.to_thread(release_artifact_store.delete, uploaded_key)
        raise _translate(exc) from exc
    except Exception as exc:
        if uploaded_key is not None:
            with suppress(Exception):
                await asyncio.to_thread(release_artifact_store.delete, uploaded_key)
        raise V5ReleaseAPIError(
            503, V5ErrorCode.CONFLICT, "V5 release artifact could not be published"
        ) from exc


@router.get(
    "/workflow-compile-jobs/{job_id}",
    response_model=WorkflowCompileJobViewV5,
)
async def get_compile_job(job_id: UUID, identity: Identity) -> WorkflowCompileJobViewV5:
    try:
        if persistence_enabled:
            async with database.session(workspace_id=identity.workspace_id) as session:
                return await V5ReleaseRepository(
                    session, workspace_id=identity.workspace_id
                ).compile_job(job_id)
        return engine.compile_job(job_id)
    except KeyError as exc:
        raise _translate(exc) from exc


@router.get("/workflow-releases/{release_id}", response_model=WorkflowReleaseV5)
async def get_release(release_id: UUID, identity: Identity) -> WorkflowReleaseV5:
    try:
        if persistence_enabled:
            async with database.session(workspace_id=identity.workspace_id) as session:
                return await V5ReleaseRepository(
                    session, workspace_id=identity.workspace_id
                ).release(release_id)
        return engine.release(release_id)
    except KeyError as exc:
        raise _translate(exc) from exc


@router.get(
    "/execution-plan-snapshots/{snapshot_id}", response_model=ExecutionPlanSnapshot
)
async def get_snapshot(snapshot_id: UUID, identity: Identity) -> ExecutionPlanSnapshot:
    try:
        if persistence_enabled:
            async with database.session(workspace_id=identity.workspace_id) as session:
                return await V5ReleaseRepository(
                    session, workspace_id=identity.workspace_id
                ).snapshot(snapshot_id)
        return engine.snapshot(snapshot_id)
    except KeyError as exc:
        raise _translate(exc) from exc


@router.post(
    "/workflow-releases/{release_id}/runs",
    response_model=WorkflowRunV5View,
    status_code=202,
)
async def create_workflow_run(
    release_id: UUID,
    body: CreateWorkflowRunV5Request,
    identity: Identity,
) -> WorkflowRunV5View:
    try:
        if persistence_enabled:
            async with database.session(workspace_id=identity.workspace_id) as session:
                repository = V5ReleaseRepository(
                    session, workspace_id=identity.workspace_id
                )
                release = await repository.release(release_id)
                snapshot = await repository.snapshot(UUID(release.snapshot_ref.id))
        else:
            release = engine.release(release_id)
            snapshot = engine.snapshot(UUID(release.snapshot_ref.id))
    except KeyError as exc:
        raise _translate(exc) from exc
    if (
        body.workspace_id != identity.workspace_id
        or body.release_ref.id != str(release.id)
        or body.release_ref.content_sha256 != release.manifest_hash
        or body.snapshot != snapshot
    ):
        raise V5ReleaseAPIError(409, V5ErrorCode.SNAPSHOT_MISMATCH, "release lock mismatch")
    response = await _runtime_call(
        identity,
        method="POST",
        path=f"/internal/v5/workflow-releases/{release_id}/runs",
        payload=body.model_dump(mode="json"),
    )
    return WorkflowRunV5View.model_validate(response)


@router.get("/runs/{run_id}", response_model=WorkflowRunV5View)
async def get_workflow_run(run_id: UUID, identity: Identity) -> WorkflowRunV5View:
    return WorkflowRunV5View.model_validate(
        await _runtime_call(
            identity, method="GET", path=f"/internal/v5/runs/{run_id}"
        )
    )


@router.get(
    "/runs/{run_id}/action-executions", response_model=list[ActionExecution]
)
async def list_run_action_executions(
    run_id: UUID, identity: Identity
) -> list[ActionExecution]:
    body = await _runtime_call(
        identity, method="GET", path=f"/internal/v5/runs/{run_id}/action-executions"
    )
    if not isinstance(body, list):
        raise V5ReleaseAPIError(502, V5ErrorCode.CONFLICT, "Runtime list expected")
    return [ActionExecution.model_validate(item) for item in body]


@router.get("/runs/{run_id}/checkpoints", response_model=list[StageCheckpoint])
async def list_run_checkpoints(
    run_id: UUID, identity: Identity
) -> list[StageCheckpoint]:
    body = await _runtime_call(
        identity, method="GET", path=f"/internal/v5/runs/{run_id}/checkpoints"
    )
    if not isinstance(body, list):
        raise V5ReleaseAPIError(502, V5ErrorCode.CONFLICT, "Runtime list expected")
    return [StageCheckpoint.model_validate(item) for item in body]


@router.get(
    "/runs/{run_id}/process-captures", response_model=list[ProcessCaptureEvent]
)
async def list_run_process_captures(
    run_id: UUID, identity: Identity
) -> list[ProcessCaptureEvent]:
    body = await _runtime_call(
        identity,
        method="GET",
        path=f"/internal/v5/runs/{run_id}/process-captures",
    )
    if not isinstance(body, list):
        raise V5ReleaseAPIError(502, V5ErrorCode.CONFLICT, "Runtime list expected")
    return [ProcessCaptureEvent.model_validate(item) for item in body]


@router.get("/runs/{run_id}/events", response_model=list[RuntimeEventV5])
async def list_run_events(
    run_id: UUID, identity: Identity, after_sequence: int = 0
) -> list[RuntimeEventV5]:
    body = await _runtime_call(
        identity,
        method="GET",
        path=f"/internal/v5/runs/{run_id}/events?after_sequence={after_sequence}",
    )
    if not isinstance(body, list):
        raise V5ReleaseAPIError(502, V5ErrorCode.CONFLICT, "Runtime list expected")
    return [RuntimeEventV5.model_validate(item) for item in body]


@router.get("/runs/{run_id}/debugger", response_model=RuntimeDebuggerV5View)
async def get_run_debugger(run_id: UUID, identity: Identity) -> RuntimeDebuggerV5View:
    return RuntimeDebuggerV5View.model_validate(
        await _runtime_call(
            identity, method="GET", path=f"/internal/v5/runs/{run_id}/debugger"
        )
    )


@router.post("/runs/{run_id}/resume", response_model=WorkflowRunV5View)
async def resume_run(
    run_id: UUID, body: ResumeWorkflowRunV5Request, identity: Identity
) -> WorkflowRunV5View:
    return WorkflowRunV5View.model_validate(
        await _runtime_call(
            identity,
            method="POST",
            path=f"/internal/v5/runs/{run_id}/resume",
            payload=body.model_dump(mode="json"),
        )
    )


@router.post("/runs/{run_id}/cancel", response_model=CancelWorkflowRunV5Response)
async def cancel_run(
    run_id: UUID, body: CancelWorkflowRunV5Request, identity: Identity
) -> CancelWorkflowRunV5Response:
    return CancelWorkflowRunV5Response.model_validate(
        await _runtime_call(
            identity,
            method="POST",
            path=f"/internal/v5/runs/{run_id}/cancel",
            payload=body.model_dump(mode="json"),
        )
    )


@router.get("/human-tasks", response_model=list[HumanTaskV5])
async def list_human_tasks(
    identity: Identity, scope: str = "available"
) -> list[HumanTaskV5]:
    body = await _runtime_call(
        identity, method="GET", path=f"/internal/v5/human-tasks?scope={scope}"
    )
    if not isinstance(body, list):
        raise V5ReleaseAPIError(502, V5ErrorCode.CONFLICT, "Runtime list expected")
    return [HumanTaskV5.model_validate(item) for item in body]


@router.get("/human-tasks/{task_id}", response_model=HumanTaskV5)
async def get_human_task(task_id: UUID, identity: Identity) -> HumanTaskV5:
    return HumanTaskV5.model_validate(
        await _runtime_call(
            identity, method="GET", path=f"/internal/v5/human-tasks/{task_id}"
        )
    )


@router.post("/human-tasks/{task_id}/claim", response_model=HumanTaskV5)
async def claim_human_task(
    task_id: UUID, body: ClaimHumanTaskV5Request, identity: Identity
) -> HumanTaskV5:
    return HumanTaskV5.model_validate(
        await _runtime_call(
            identity,
            method="POST",
            path=f"/internal/v5/human-tasks/{task_id}/claim",
            payload=body.model_dump(mode="json"),
        )
    )


@router.post(
    "/human-tasks/{task_id}/submissions", response_model=HumanTaskSubmissionV5
)
async def submit_human_task(
    task_id: UUID, body: SubmitHumanTaskV5Request, identity: Identity
) -> HumanTaskSubmissionV5:
    return HumanTaskSubmissionV5.model_validate(
        await _runtime_call(
            identity,
            method="POST",
            path=f"/internal/v5/human-tasks/{task_id}/submissions",
            payload=body.model_dump(mode="json"),
        )
    )
