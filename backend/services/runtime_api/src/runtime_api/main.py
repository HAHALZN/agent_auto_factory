from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import secrets
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import PurePath
from typing import Annotated
from urllib.parse import urlencode
from uuid import UUID, uuid4

import httpx
import jwt
from agent_contracts import (
    ApprovalResolution,
    ApprovalView,
    ArtifactDownload,
    ArtifactView,
    BusinessTaskType,
    CreateBusinessTaskRequest,
    LocalTokenRequest,
    LocalTokenResponse,
    Role,
    RunEvent,
    RunSolutionPayload,
    RunStatus,
    RunView,
    ThreadCreateRequest,
    ThreadPatchRequest,
    ThreadView,
)
from agent_contracts.enums import DataSensitivity
from agent_contracts.runtime import CreateRunRequest
from agent_sdk.artifacts import ArtifactObjectStore
from agent_sdk.auth import (
    AuthenticationError,
    AuthorizationError,
    Principal,
    decode_oidc_token,
    issue_internal_token,
    issue_local_token,
    oidc_metadata,
)
from agent_sdk.db.models import Membership, User
from agent_sdk.idempotency import RedisIdempotencyMiddleware
from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse
from sqlalchemy import select, text
from task_api.repository import BusinessTaskRepository

from runtime_api.dependencies import (
    authenticated_principal,
    database,
    redis,
    settings,
    task_database,
)
from runtime_api.errors import Conflict, InvalidRunRequest, ResourceNotFound
from runtime_api.queue import EventNotifier, RedisRunQueue
from runtime_api.repository import RuntimeRepository, approval_view
from runtime_api.service import RuntimeService, artifact_view, run_view, thread_view


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    await redis.aclose()
    await database.dispose()
    await task_database.dispose()


app = FastAPI(
    title="Agent Auto Factory Runtime API",
    version="1.0.0",
    lifespan=lifespan,
)
app.add_middleware(
    RedisIdempotencyMiddleware,
    redis=redis,
    service="runtime-api",
    excluded_paths={"/api/v1/auth/local-token", "/api/v1/auth/logout"},
)
run_queue = RedisRunQueue(redis)
event_notifier = EventNotifier(redis)


async def _mark_task_submission_failure(
    *,
    principal: Principal,
    run_id: UUID,
    exc: Exception,
) -> None:
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = RuntimeRepository(session, principal)
        run = await repository.require_run(run_id, for_update=True)
        if RunStatus(run.status) is RunStatus.QUEUED:
            run.status = RunStatus.FAILED
            run.error = {
                "code": "BUSINESS_TASK_CREATION_FAILED",
                "message": str(exc)[:2000] or type(exc).__name__,
                "retryable": True,
            }
            await repository.append_event(
                run=run,
                event_type="run.failed",
                status=RunStatus.FAILED,
                payload={"error": run.error},
            )
artifact_store = ArtifactObjectStore(settings)


@app.exception_handler(ResourceNotFound)
async def handle_not_found(_: Request, exc: ResourceNotFound) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(Conflict)
async def handle_conflict(_: Request, exc: Conflict) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(InvalidRunRequest)
async def handle_invalid_run(_: Request, exc: InvalidRunRequest) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "runtime-api"}


@app.get("/ready")
async def ready() -> dict[str, str]:
    try:
        async with database.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
        if not await redis.ping():
            raise RuntimeError("redis ping failed")
    except Exception as exc:
        raise HTTPException(status_code=503, detail="runtime dependencies are not ready") from exc
    return {"status": "ready", "service": "runtime-api"}


@app.post("/api/v1/auth/local-token", response_model=LocalTokenResponse)
async def local_token(request: LocalTokenRequest, response: Response) -> LocalTokenResponse:
    if settings.is_production or settings.auth_mode != "local":
        raise HTTPException(status_code=404, detail="local authentication is disabled")
    try:
        workspace_id = UUID(request.workspace_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="workspace_id must be a UUID") from exc
    async with database.session(workspace_id=workspace_id) as session:
        user = await session.scalar(
            select(User).where(
                User.issuer == settings.jwt_issuer,
                User.subject == request.subject,
            )
        )
        if user is None:
            raise HTTPException(status_code=403, detail="local user is not provisioned")
        membership = await session.scalar(
            select(Membership).where(
                Membership.workspace_id == workspace_id,
                Membership.user_id == user.id,
            )
        )
        if membership is None:
            raise HTTPException(status_code=403, detail="local user is not a workspace member")
    expires_in = 3600
    token = issue_local_token(
        subject=request.subject,
        workspace_id=workspace_id,
        settings=settings,
        ttl_seconds=expires_in,
    )
    response.set_cookie(
        key="agent_factory_session",
        value=token,
        max_age=expires_in,
        httponly=True,
        secure=settings.is_production,
        samesite="strict",
        path="/",
    )
    response.set_cookie(
        key="agent_factory_workspace",
        value=str(workspace_id),
        max_age=expires_in,
        httponly=True,
        secure=settings.is_production,
        samesite="strict",
        path="/",
    )
    return LocalTokenResponse(access_token=token, expires_in=expires_in)


@app.post("/api/v1/auth/logout", status_code=204)
async def logout(response: Response) -> None:
    response.delete_cookie(
        key="agent_factory_session",
        httponly=True,
        secure=settings.is_production,
        samesite="strict",
        path="/",
    )
    response.delete_cookie(
        key="agent_factory_workspace",
        httponly=True,
        secure=settings.is_production,
        samesite="strict",
        path="/",
    )


@app.get("/api/v1/auth/config")
async def auth_config() -> dict[str, object]:
    return {
        "mode": settings.auth_mode,
        "oidc_login_path": "/runtime/api/v1/auth/oidc/login",
        "local_enabled": settings.auth_mode == "local" and not settings.is_production,
    }


@app.get("/api/v1/auth/oidc/login")
async def oidc_login(workspace_id: UUID) -> RedirectResponse:
    if settings.auth_mode != "oidc":
        raise HTTPException(status_code=404, detail="OIDC login is disabled")
    try:
        metadata = await oidc_metadata(settings)
    except AuthenticationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    authorization_endpoint = str(metadata.get("authorization_endpoint") or "")
    if not authorization_endpoint:
        raise HTTPException(status_code=503, detail="OIDC discovery has no authorization endpoint")
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=")
    await redis.set(
        f"agent-factory:oidc-state:{state}",
        json.dumps(
            {
                "workspace_id": str(workspace_id),
                "nonce": nonce,
                "verifier": verifier,
            }
        ),
        ex=600,
        nx=True,
    )
    query = urlencode(
        {
            "response_type": "code",
            "client_id": settings.oidc_client_id,
            "redirect_uri": settings.oidc_redirect_uri,
            "scope": "openid profile email",
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge.decode(),
            "code_challenge_method": "S256",
        }
    )
    return RedirectResponse(f"{authorization_endpoint}?{query}", status_code=302)


@app.get("/api/v1/auth/oidc/callback")
async def oidc_callback(code: str, state: str) -> RedirectResponse:
    if settings.auth_mode != "oidc":
        raise HTTPException(status_code=404, detail="OIDC login is disabled")
    state_raw = await redis.getdel(f"agent-factory:oidc-state:{state}")
    if not state_raw:
        raise HTTPException(status_code=400, detail="OIDC state is invalid or expired")
    state_data = json.loads(state_raw)
    metadata = await oidc_metadata(settings)
    token_endpoint = str(metadata.get("token_endpoint") or "")
    if not token_endpoint:
        raise HTTPException(status_code=503, detail="OIDC discovery has no token endpoint")
    async with httpx.AsyncClient(timeout=15) as client:
        token_response = await client.post(
            token_endpoint,
            data={
                "grant_type": "authorization_code",
                "client_id": settings.oidc_client_id,
                "redirect_uri": settings.oidc_redirect_uri,
                "code": code,
                "code_verifier": state_data["verifier"],
            },
        )
    if token_response.status_code >= 400:
        raise HTTPException(status_code=401, detail="OIDC code exchange failed")
    token_payload = token_response.json()
    session_token = str(token_payload.get("id_token") or token_payload.get("access_token") or "")
    if not session_token:
        raise HTTPException(status_code=401, detail="OIDC provider returned no usable token")
    try:
        claims = await decode_oidc_token(session_token, settings)
        unverified = jwt.decode(session_token, options={"verify_signature": False})
    except (AuthenticationError, jwt.PyJWTError) as exc:
        raise HTTPException(status_code=401, detail="OIDC token validation failed") from exc
    if unverified.get("nonce") != state_data["nonce"]:
        raise HTTPException(status_code=401, detail="OIDC nonce validation failed")
    workspace_id = UUID(state_data["workspace_id"])
    async with database.session(workspace_id=workspace_id) as session:
        user = await session.scalar(
            select(User).where(User.issuer == claims.iss, User.subject == claims.sub)
        )
        if user is None:
            raise HTTPException(status_code=403, detail="OIDC user is not provisioned")
        membership = await session.scalar(
            select(Membership).where(
                Membership.workspace_id == workspace_id,
                Membership.user_id == user.id,
            )
        )
        if membership is None:
            raise HTTPException(status_code=403, detail="OIDC user is not a workspace member")
    response = RedirectResponse(settings.console_url, status_code=302)
    max_age = max(claims.exp - int(datetime.now(UTC).timestamp()), 1)
    response.set_cookie(
        key="agent_factory_session",
        value=session_token,
        max_age=max_age,
        httponly=True,
        secure=settings.is_production,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        key="agent_factory_workspace",
        value=str(workspace_id),
        max_age=max_age,
        httponly=True,
        secure=settings.is_production,
        samesite="lax",
        path="/",
    )
    return response


@app.post("/api/v1/threads", response_model=ThreadView, status_code=201)
async def create_thread(
    request: ThreadCreateRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> ThreadView:
    _require_role(principal, Role.OPERATOR, Role.BUSINESS_DESIGNER)
    async with database.session(workspace_id=principal.workspace_id) as session:
        thread = await RuntimeRepository(session, principal).create_thread(title=request.title)
        return thread_view(thread)


@app.get("/api/v1/threads", response_model=list[ThreadView])
async def list_threads(
    principal: Annotated[Principal, Depends(authenticated_principal)],
    include_archived: bool = False,
) -> list[ThreadView]:
    async with database.session(workspace_id=principal.workspace_id) as session:
        threads = await RuntimeRepository(session, principal).list_threads(
            include_archived=include_archived
        )
        return [thread_view(thread) for thread in threads]


@app.get("/api/v1/threads/{thread_id}", response_model=ThreadView)
async def get_thread(
    thread_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> ThreadView:
    async with database.session(workspace_id=principal.workspace_id) as session:
        thread = await RuntimeRepository(session, principal).require_thread(thread_id)
        return thread_view(thread)


@app.patch("/api/v1/threads/{thread_id}", response_model=ThreadView)
async def patch_thread(
    thread_id: UUID,
    request: ThreadPatchRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> ThreadView:
    _require_role(principal, Role.OPERATOR, Role.BUSINESS_DESIGNER)
    async with database.session(workspace_id=principal.workspace_id) as session:
        thread = await RuntimeRepository(session, principal).update_thread(
            thread_id,
            title=request.title,
            archived=request.archived,
        )
        return thread_view(thread)


@app.post("/api/v1/artifacts", response_model=ArtifactView, status_code=201)
async def upload_artifact(
    principal: Annotated[Principal, Depends(authenticated_principal)],
    file: Annotated[UploadFile, File()],
    sensitivity: Annotated[DataSensitivity, Form()] = DataSensitivity.RESTRICTED,
) -> ArtifactView:
    _require_role(principal, Role.OPERATOR, Role.BUSINESS_DESIGNER)
    filename = _safe_filename(file.filename)
    content_type = file.content_type or "application/octet-stream"
    digest = hashlib.sha256()
    size_bytes = 0
    with tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024, mode="w+b") as source:
        while chunk := await file.read(1024 * 1024):
            size_bytes += len(chunk)
            if size_bytes > settings.max_upload_bytes:
                raise HTTPException(status_code=413, detail="artifact exceeds upload limit")
            digest.update(chunk)
            source.write(chunk)
        artifact_id = uuid4()
        object_key = f"workspaces/{principal.workspace_id}/artifacts/{artifact_id}"
        await asyncio.to_thread(
            artifact_store.upload,
            object_key,
            source,
            content_type=content_type,
        )
    try:
        async with database.session(workspace_id=principal.workspace_id) as session:
            artifact = await RuntimeRepository(session, principal).create_artifact(
                artifact_id=artifact_id,
                object_key=object_key,
                filename=filename,
                content_type=content_type,
                size_bytes=size_bytes,
                sha256=digest.hexdigest(),
                sensitivity=sensitivity,
            )
            return artifact_view(artifact)
    except BaseException:
        await asyncio.to_thread(artifact_store.delete, object_key)
        raise


@app.get("/api/v1/artifacts/{artifact_id}", response_model=ArtifactView)
async def get_artifact(
    artifact_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> ArtifactView:
    async with database.session(workspace_id=principal.workspace_id) as session:
        artifact = await RuntimeRepository(session, principal).require_artifact(artifact_id)
        return artifact_view(artifact)


@app.get(
    "/api/v1/artifacts/{artifact_id}/download",
    response_model=ArtifactDownload,
)
async def download_artifact(
    artifact_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> ArtifactDownload:
    async with database.session(workspace_id=principal.workspace_id) as session:
        artifact = await RuntimeRepository(session, principal).require_artifact(artifact_id)
        object_key = artifact.object_key
    expires_seconds = 300
    download_url = await asyncio.to_thread(
        artifact_store.presigned_download,
        object_key,
        expires_seconds=expires_seconds,
    )
    return ArtifactDownload(
        download_url=download_url,
        expires_in_seconds=expires_seconds,
    )


@app.post("/api/v1/runs", response_model=RunView, status_code=202)
async def create_run(
    request: CreateRunRequest,
    response: Response,
    principal: Annotated[Principal, Depends(authenticated_principal)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> RunView:
    _require_role(principal, Role.OPERATOR, Role.BUSINESS_DESIGNER)
    if not idempotency_key or len(idempotency_key) > 255:
        raise HTTPException(status_code=400, detail="a valid Idempotency-Key header is required")
    use_algorithm_service = settings.algorithm_task_runtime_enabled
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = RuntimeRepository(session, principal)
        run, event, created = await RuntimeService(
            repository,
            require_clinical_approval=settings.is_production,
            run_timeout_seconds=settings.default_run_timeout_seconds,
        ).create_run(request, idempotency_key=idempotency_key)
        manifest = None
        if created and use_algorithm_service:
            _, manifest, _ = await repository.require_release(
                solution_id=run.solution_id,
                solution_version=run.solution_version,
            )
        view = run_view(run)
        run_id = run.id
    if created:
        if use_algorithm_service:
            if manifest is None:
                raise HTTPException(status_code=500, detail="run manifest is unavailable")
            try:
                async with task_database.session(
                    workspace_id=principal.workspace_id
                ) as session:
                    await BusinessTaskRepository(
                        session,
                        workspace_id=principal.workspace_id,
                        actor_user_id=principal.user_id,
                    ).create(
                        CreateBusinessTaskRequest(
                            task_type=BusinessTaskType.RUN_SOLUTION,
                            domain_type="run",
                            domain_id=str(run_id),
                            payload=RunSolutionPayload(
                                manifest=manifest,
                                entrypoint=run.entrypoint,
                                input=run.input,
                                artifact_refs=run.artifact_refs,
                            ),
                            deadline_at=run.deadline_at,
                        ),
                        client_idempotency_key=f"run:{run_id}:execute",
                        default_timeout_seconds=(
                            settings.default_business_task_timeout_seconds
                        ),
                    )
                    await session.flush()
            except Exception as exc:
                await _mark_task_submission_failure(
                    principal=principal,
                    run_id=run_id,
                    exc=exc,
                )
                raise HTTPException(
                    status_code=503,
                    detail="business task control plane is unavailable",
                ) from exc
            async with database.session(workspace_id=principal.workspace_id) as session:
                view = run_view(
                    await RuntimeRepository(session, principal).require_run(run_id)
                )
        else:
            await run_queue.enqueue(workspace_id=principal.workspace_id, run_id=run.id)
        if event is not None:
            await event_notifier.notify(run.id, event.seq)
    else:
        response.status_code = status.HTTP_200_OK
    return view


@app.post(
    "/api/v1/runs/{run_id}/approvals/{approval_id}",
    response_model=ApprovalView,
)
async def resolve_run_approval(
    run_id: UUID,
    approval_id: UUID,
    request: ApprovalResolution,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> ApprovalView:
    try:
        async with database.session(workspace_id=principal.workspace_id) as session:
            approval, run, events, changed = await RuntimeRepository(
                session,
                principal,
            ).resolve_approval(
                run_id=run_id,
                approval_id=approval_id,
                resolution=request,
            )
            view = approval_view(approval)
    except AuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    for event in events:
        await event_notifier.notify(run.id, event.seq)
    if changed and request.decision == "approve":
        if settings.algorithm_task_runtime_enabled and run.business_task_id is not None:
            async with task_database.session(workspace_id=principal.workspace_id) as session:
                repository = BusinessTaskRepository(
                    session,
                    workspace_id=principal.workspace_id,
                    actor_user_id=principal.user_id,
                )
                task = await repository.require(run.business_task_id, for_update=True)
                await repository.signal_approval(
                    task,
                    decision=request.decision,
                    comment=request.comment,
                )
        else:
            await run_queue.enqueue(workspace_id=principal.workspace_id, run_id=run.id)
    elif changed and settings.algorithm_task_runtime_enabled and run.business_task_id is not None:
        async with task_database.session(workspace_id=principal.workspace_id) as session:
            repository = BusinessTaskRepository(
                session,
                workspace_id=principal.workspace_id,
                actor_user_id=principal.user_id,
            )
            task = await repository.require(run.business_task_id, for_update=True)
            await repository.signal_approval(
                task,
                decision=request.decision,
                comment=request.comment,
            )
    return view


@app.get("/api/v1/runs/{run_id}", response_model=RunView)
async def get_run(
    run_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> RunView:
    async with database.session(workspace_id=principal.workspace_id) as session:
        run = await RuntimeRepository(session, principal).require_run(run_id)
        return run_view(run)


@app.post("/api/v1/runs/{run_id}/cancel", response_model=RunView, status_code=202)
async def cancel_run(
    run_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> RunView:
    _require_role(principal, Role.OPERATOR)
    async with database.session(workspace_id=principal.workspace_id) as session:
        run, event = await RuntimeService(RuntimeRepository(session, principal)).cancel_run(run_id)
        invocation_ids = await RuntimeRepository(session, principal).active_invocation_ids(run_id)
        view = run_view(run)
    if settings.algorithm_task_runtime_enabled and run.business_task_id is not None:
        async with task_database.session(workspace_id=principal.workspace_id) as session:
            repository = BusinessTaskRepository(
                session,
                workspace_id=principal.workspace_id,
                actor_user_id=principal.user_id,
            )
            task = await repository.require(run.business_task_id, for_update=True)
            await repository.cancel(task, reason="run cancelled by user")
    else:
        await _cancel_worker_invocations(principal.workspace_id, invocation_ids)
        await run_queue.enqueue_cancel(workspace_id=principal.workspace_id, run_id=run.id)
    await event_notifier.notify(run.id, event.seq)
    return view


@app.get("/api/v1/runs/{run_id}/events", response_class=StreamingResponse)
async def stream_events(
    run_id: UUID,
    request: Request,
    principal: Annotated[Principal, Depends(authenticated_principal)],
    after_seq: Annotated[int, Query(ge=0)] = 0,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
) -> StreamingResponse:
    cursor = _event_cursor(after_seq, last_event_id)
    async with database.session(workspace_id=principal.workspace_id) as session:
        await RuntimeRepository(session, principal).require_run(run_id)
    return StreamingResponse(
        _event_stream(request, principal, run_id, cursor),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/v1/runtime/catalog")
async def runtime_catalog(
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> dict[str, object]:
    async with database.session(workspace_id=principal.workspace_id) as session:
        releases = await RuntimeRepository(session, principal).list_releases()
        return {
            "solutions": [
                {
                    "solution_id": release.solution_id,
                    "version": release.version,
                    "entrypoints": [item["name"] for item in release.manifest["entrypoints"]],
                    "clinical_approved": release.clinical_approved,
                }
                for release in releases
            ]
        }


@app.get("/api/v1/runtime/contracts")
async def runtime_contracts() -> dict[str, object]:
    return {
        "CreateRunRequest": CreateRunRequest.model_json_schema(),
        "RunEvent": RunEvent.model_json_schema(),
        "RunView": RunView.model_json_schema(),
        "ThreadCreateRequest": ThreadCreateRequest.model_json_schema(),
        "ThreadView": ThreadView.model_json_schema(),
    }


async def _event_stream(
    request: Request,
    principal: Principal,
    run_id: UUID,
    cursor: int,
) -> AsyncIterator[str]:
    async with event_notifier.subscription(run_id) as subscription:
        while not await request.is_disconnected():
            async with database.session(workspace_id=principal.workspace_id) as session:
                events = await RuntimeRepository(session, principal).list_events(
                    run_id,
                    after_seq=cursor,
                )
            for event in events:
                cursor = event.seq
                yield (
                    f"id: {event.seq}\n"
                    f"event: {event.event_type}\n"
                    f"data: {event.model_dump_json()}\n\n"
                )
            if not events:
                await subscription.wait(timeout_seconds=1.0)
                yield ": keep-alive\n\n"
            await asyncio.sleep(0)


def _event_cursor(after_seq: int, last_event_id: str | None) -> int:
    if last_event_id is None:
        return after_seq
    try:
        return max(after_seq, int(last_event_id))
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="Last-Event-ID must be an event sequence",
        ) from exc


def _require_role(principal: Principal, *roles: Role) -> None:
    try:
        principal.require_any_role(*roles)
    except AuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


def _safe_filename(filename: str | None) -> str:
    if not filename or "\x00" in filename:
        raise HTTPException(status_code=400, detail="artifact filename is invalid")
    if PurePath(filename).name != filename or "\\" in filename:
        raise HTTPException(status_code=400, detail="artifact filename must not contain a path")
    if len(filename) > 500:
        raise HTTPException(status_code=400, detail="artifact filename is too long")
    return filename


async def _cancel_worker_invocations(
    workspace_id: UUID,
    invocation_ids: list[UUID],
) -> None:
    if not invocation_ids:
        return
    async with httpx.AsyncClient(
        base_url=settings.capability_worker_base_url,
        timeout=5,
    ) as client:
        for invocation_id in invocation_ids:
            token = issue_internal_token(
                subject="runtime-api",
                workspace_id=workspace_id,
                settings=settings,
                invocation_id=invocation_id,
            )
            try:
                response = await client.post(
                    f"/internal/v1/invocations/{invocation_id}/cancel",
                    headers={"Authorization": f"Bearer {token}"},
                )
                response.raise_for_status()
            except httpx.HTTPError:
                # The durable CANCELLING state is authoritative. The runner will
                # finish cancellation even when the worker is temporarily absent.
                continue
