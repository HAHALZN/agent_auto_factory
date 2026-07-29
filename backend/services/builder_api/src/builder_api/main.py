from __future__ import annotations

import asyncio
import hashlib
import io
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID, uuid4

import httpx
from agent_contracts import (
    ApproveResourceDraftRequest,
    BlockSubgraphDraft,
    BlueprintBlockStatus,
    BuildStatus,
    BuildView,
    BusinessTaskType,
    ConstructionPhase,
    ConstructionState,
    ConversationRouteRequest,
    ConversationRouteResponse,
    ConversationStreamDisplay,
    ConversationStreamEvent,
    CreateBuildRequest,
    CreateBusinessTaskRequest,
    CreateDeploymentRequest,
    CreateDesignSessionRequest,
    CreateDesignTurnRequest,
    CreateEditProposalRequest,
    CreateRequirementRequest,
    CreateRequirementVersionRequest,
    CustomerCustomizationRequest,
    CustomizationDecision,
    CustomizationRequestView,
    DeploymentStatus,
    DeploymentView,
    DesignMessageContext,
    DesignMessageView,
    DesignSessionView,
    DesignSolutionPayload,
    DesignTurnAccepted,
    EditProposalView,
    EvaluateSolutionPayload,
    ExecutionPlan,
    GraphEditProposal,
    GraphLayout,
    ModelRuntimeStatus,
    PlanSolutionPayload,
    RequirementReadinessReport,
    RequirementSpec,
    RequirementStatus,
    RequirementView,
    ResourceDraft,
    ResourceDraftView,
    ReviewDecisionRequest,
    ReviewView,
    ReviseSolutionPayload,
    Role,
    RunSolutionPayload,
    SandboxRunRequest,
    SolutionBlueprint,
    SolutionManifest,
    content_sha256,
)
from agent_contracts.state_machine import BUILD_STATE_MACHINE, InvalidTransition
from agent_sdk.artifacts import ArtifactObjectStore
from agent_sdk.auth import AuthorizationError, Principal, issue_service_token
from agent_sdk.db.models import (
    BusinessTask,
    CapabilityRecord,
    CustomizationRequestRecord,
    DesignMessage,
    EditProposalRecord,
    PublishedSolution,
    ResourceDraftRecord,
    ResourceVersionRecord,
)
from agent_sdk.idempotency import RedisIdempotencyMiddleware
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from task_api.repository import BusinessTaskRepository, business_task_view

from builder_api.conversation import route_conversation
from builder_api.dependencies import (
    authenticated_principal,
    database,
    redis,
    settings,
    task_database,
)
from builder_api.deployments import DeploymentError, DockerDeploymentEngine
from builder_api.errors import Conflict, InvalidRequest, ResourceNotFound
from builder_api.flows import schedule_build_evaluation, schedule_build_plan
from builder_api.repository import BuilderRepository
from builder_api.requirement_context import requirement_from_conversation
from builder_api.service import (
    BuilderService,
    build_view,
    proposal_view,
    requirement_view,
    review_view,
)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    await redis.aclose()
    await database.dispose()
    await task_database.dispose()


app = FastAPI(
    title="Agent Auto Factory Builder API",
    version="1.0.0",
    lifespan=lifespan,
)
app.add_middleware(
    RedisIdempotencyMiddleware,
    redis=redis,
    service="builder-api",
    # The stream only reads and classifies a conversation turn. Buffering it for idempotency
    # would delay every SSE frame until completion, so it deliberately stays outside mutations.
    excluded_paths={
        "/api/v1/capabilities/search",
        "/api/v1/conversation/route/stream",
    },
)
artifact_store = ArtifactObjectStore(settings)


def deployment_view(deployment: object) -> DeploymentView:
    from agent_sdk.db.models import Deployment

    record = deployment
    if not isinstance(record, Deployment):
        raise TypeError("deployment view requires a Deployment")
    return DeploymentView(
        id=str(record.id),
        build_id=str(record.build_id),
        solution_id=record.solution_id,
        solution_version=record.solution_version,
        release_artifact_sha256=record.release_artifact_sha256,
        name=record.name,
        exposure=record.exposure,
        endpoint=record.endpoint,
        chat_endpoint=f"{record.endpoint.rstrip('/')}/v1/chat",
        status=DeploymentStatus(record.status),
        image_ref=record.image_ref,
        image_digest=record.image_digest,
        container_name=record.container_name,
        replicas=record.replicas,
        max_concurrency=record.max_concurrency,
        auth_policy=record.auth_policy,
        health_detail=record.health_detail,
        failure_detail=record.failure_detail,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


async def _execute_deployment(*, principal: Principal, deployment_id: UUID) -> DeploymentView:
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        deployment = await repository.require_deployment(deployment_id, for_update=True)
        if deployment.status not in {DeploymentStatus.QUEUED, DeploymentStatus.FAILED}:
            return deployment_view(deployment)
        await repository.set_deployment_state(deployment, status=DeploymentStatus.BUILDING)
    try:
        async with database.session(workspace_id=principal.workspace_id) as session:
            repository = BuilderRepository(session, principal)
            deployment = await repository.require_deployment(deployment_id, for_update=True)
            artifact = await repository.release_artifact(deployment.release_artifact_id)
            await repository.set_deployment_state(deployment, status=DeploymentStatus.STARTING)
            result = await DockerDeploymentEngine(settings, artifact_store).deploy(
                deployment,
                artifact,
            )
        async with database.session(workspace_id=principal.workspace_id) as session:
            repository = BuilderRepository(session, principal)
            deployment = await repository.require_deployment(deployment_id, for_update=True)
            await repository.set_deployment_state(
                deployment,
                status=DeploymentStatus.READY,
                image_ref=result.image_ref,
                image_digest=result.image_digest,
                container_name=result.container_name,
                health_detail=result.health_detail,
                endpoint=result.endpoint,
            )
            return deployment_view(deployment)
    except DeploymentError as exc:
        async with database.session(workspace_id=principal.workspace_id) as session:
            repository = BuilderRepository(session, principal)
            deployment = await repository.require_deployment(deployment_id, for_update=True)
            await repository.set_deployment_state(
                deployment,
                status=DeploymentStatus.FAILED,
                failure_detail=str(exc)[:2000],
            )
            return deployment_view(deployment)


@app.post("/api/v1/conversation/route", response_model=ConversationRouteResponse)
async def route_conversation_turn(
    request: ConversationRouteRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> ConversationRouteResponse:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    return await _requirement_agent_turn(
        principal=principal,
        request=request,
    )


@app.post("/api/v1/conversation/route/stream", response_class=StreamingResponse)
async def route_conversation_turn_stream(
    request: ConversationRouteRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> StreamingResponse:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    return StreamingResponse(
        _requirement_agent_turn_stream(principal=principal, request=request),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


async def _requirement_agent_turn(
    *,
    principal: Principal,
    request: ConversationRouteRequest,
) -> ConversationRouteResponse:
    request_id = str(uuid4())
    token = issue_service_token(
        subject=settings.business_service_name,
        audience=settings.algorithm_service_audience,
        request_id=request_id,
        business_task_id="requirement-agent",
        workspace_id=str(principal.workspace_id),
        settings=settings,
    )
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(45.0, connect=3.0)) as client:
            response = await client.post(
                f"{settings.algorithm_service_base_url.rstrip('/')}/internal/v1/requirement-agent/turn",
                params={
                    "workspace_id": str(principal.workspace_id),
                    "request_id": request_id,
                },
                headers={"Authorization": f"Bearer {token}"},
                json=request.model_dump(mode="json"),
            )
        response.raise_for_status()
        return ConversationRouteResponse.model_validate(response.json())
    except (httpx.HTTPError, ValueError) as exc:
        detail = "需求理解 Agent 不可用，请检查模型服务配置。"
        if isinstance(exc, httpx.HTTPStatusError):
            payload = exc.response.json() if exc.response.content else {}
            if isinstance(payload, dict) and isinstance(payload.get("detail"), str):
                detail = payload["detail"]
        raise HTTPException(status_code=503, detail=detail) from exc


async def _requirement_agent_turn_stream(
    *,
    principal: Principal,
    request: ConversationRouteRequest,
) -> AsyncIterator[bytes]:
    request_id = str(uuid4())
    token = issue_service_token(
        subject=settings.business_service_name,
        audience=settings.algorithm_service_audience,
        request_id=request_id,
        business_task_id="requirement-agent",
        workspace_id=str(principal.workspace_id),
        settings=settings,
    )
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(180.0, connect=3.0)) as client:
            async with client.stream(
                "POST",
                f"{settings.algorithm_service_base_url.rstrip('/')}/internal/v1/requirement-agent/turn/stream",
                params={
                    "workspace_id": str(principal.workspace_id),
                    "request_id": request_id,
                },
                headers={"Authorization": f"Bearer {token}"},
                json=request.model_dump(mode="json"),
            ) as response:
                if response.is_error:
                    detail = "需求理解 Agent 不可用，请检查模型服务配置。"
                    yield _stream_fallback_event(request_id, request, detail)
                    return
                async for chunk in response.aiter_bytes():
                    yield chunk
    except httpx.HTTPError:
        yield _stream_fallback_event(
            request_id,
            request,
            "需求理解 Agent 不可用，请检查模型服务配置。",
        )


def _stream_fallback_event(
    correlation_id: str,
    request: ConversationRouteRequest,
    detail: str,
) -> bytes:
    response = route_conversation(
        request.message,
        has_active_design=request.has_active_design,
        has_pending_proposal=request.has_pending_proposal,
        selected_node_ids=request.selected_node_ids,
    )
    event = ConversationStreamEvent(
        event_id=str(uuid4()),
        seq=1,
        event_type="assistant.completed",
        occurred_at=datetime.now(UTC),
        correlation_id=correlation_id,
        display=ConversationStreamDisplay(title="平台助手", summary=detail),
        payload={"response": response.model_dump(mode="json")},
    )
    return (
        f"id: {event.seq}\nevent: conversation.event\ndata: {event.model_dump_json()}\n\n"
    ).encode()


async def _algorithm_capabilities(
    *,
    principal: Principal,
    query: str,
) -> list[dict[str, object]]:
    request_id = str(uuid4())
    token = issue_service_token(
        subject=settings.business_service_name,
        audience=settings.algorithm_service_audience,
        request_id=request_id,
        business_task_id="capability-catalog",
        workspace_id=str(principal.workspace_id),
        settings=settings,
    )
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=3.0)) as client:
            response = await client.get(
                f"{settings.algorithm_service_base_url.rstrip('/')}/internal/v1/capabilities",
                params={"workspace_id": str(principal.workspace_id), "query": query},
                headers={"Authorization": f"Bearer {token}"},
            )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=503,
            detail="algorithm capability catalog is unavailable",
        ) from exc
    payload = response.json()
    capabilities = payload.get("capabilities", [])
    if not isinstance(capabilities, list):
        raise HTTPException(status_code=502, detail="invalid algorithm capability response")
    return [item for item in capabilities if isinstance(item, dict)]


async def _algorithm_model_status(
    *,
    principal: Principal,
) -> ModelRuntimeStatus:
    request_id = str(uuid4())
    token = issue_service_token(
        subject=settings.business_service_name,
        audience=settings.algorithm_service_audience,
        request_id=request_id,
        business_task_id="model-status",
        workspace_id=str(principal.workspace_id),
        settings=settings,
    )
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=3.0)) as client:
            response = await client.get(
                f"{settings.algorithm_service_base_url.rstrip('/')}/internal/v1/model-status",
                params={"workspace_id": str(principal.workspace_id)},
                headers={"Authorization": f"Bearer {token}"},
            )
        response.raise_for_status()
        return ModelRuntimeStatus.model_validate(response.json())
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(
            status_code=503,
            detail="algorithm model status is unavailable",
        ) from exc


async def _record_prefect_run(
    *, principal: Principal, build_id: UUID, action: str, flow_run_id: str
) -> None:
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        await repository.require_build(build_id)
        await repository.audit(
            action=action,
            resource_type="build",
            resource_id=str(build_id),
            detail={"flow_run_id": flow_run_id},
        )


async def _mark_orchestration_failure(
    *,
    principal: Principal,
    build_id: UUID,
    expected: BuildStatus,
    target: BuildStatus,
    action: str,
    exc: Exception,
) -> None:
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        build = await repository.require_build(build_id, for_update=True)
        if BuildStatus(build.status) is expected:
            build.status = target
            await repository.audit(
                action=action,
                resource_type="build",
                resource_id=str(build_id),
                detail={"error_type": type(exc).__name__, "message": str(exc)[:1000]},
            )


@app.exception_handler(ResourceNotFound)
async def handle_not_found(_: Request, exc: ResourceNotFound) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(Conflict)
async def handle_conflict(_: Request, exc: Conflict) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(InvalidTransition)
async def handle_transition(_: Request, exc: InvalidTransition) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(InvalidRequest)
async def handle_invalid(_: Request, exc: InvalidRequest) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "builder-api"}


@app.get("/ready")
async def ready() -> dict[str, str]:
    try:
        async with database.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
        await asyncio.to_thread(artifact_store.ensure_bucket)
        if settings.prefect_orchestration_enabled:
            await _ensure_prefect_ready()
    except Exception as exc:
        raise HTTPException(status_code=503, detail="builder dependencies are not ready") from exc
    return {"status": "ready", "service": "builder-api"}


async def _ensure_prefect_ready() -> None:
    async with httpx.AsyncClient(
        base_url=f"{settings.prefect_api_url.rstrip('/')}/",
        timeout=3,
    ) as client:
        for deployment in (
            "agent-factory-build-plan/default",
            "agent-factory-build-evaluation/default",
        ):
            response = await client.get(f"deployments/name/{deployment}")
            response.raise_for_status()
        pool = await client.get("work_pools/agent-factory")
        pool.raise_for_status()
        if pool.json().get("status") != "READY":
            raise RuntimeError("Prefect worker pool is not ready")


@app.post(
    "/api/v1/workspaces/{workspace_id}/requirements",
    response_model=RequirementView,
    status_code=201,
)
async def create_requirement(
    workspace_id: UUID,
    request: CreateRequirementRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> RequirementView:
    _require_workspace(principal, workspace_id)
    _require_role(principal, Role.BUSINESS_DESIGNER)
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        requirement = await repository.create_requirement(request.spec)
        return requirement_view(requirement, request.spec)


@app.get("/api/v1/requirements/{requirement_id}", response_model=RequirementView)
async def get_requirement(
    requirement_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> RequirementView:
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        requirement = await repository.require_requirement(requirement_id)
        version = await repository.current_requirement_version(requirement)
        return requirement_view(requirement, RequirementSpec.model_validate(version.spec))


@app.post("/api/v1/requirements/{requirement_id}/analyze", response_model=RequirementView)
async def analyze_requirement(
    requirement_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> RequirementView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        requirement = await repository.require_requirement(requirement_id)
        await BuilderService(repository).analyze_requirement(requirement)
        spec = RequirementSpec.model_validate(
            (await repository.current_requirement_version(requirement)).spec
        )
        return requirement_view(requirement, spec)


@app.post(
    "/api/v1/requirements/{requirement_id}/versions",
    response_model=RequirementView,
    status_code=201,
)
async def create_requirement_version(
    requirement_id: UUID,
    request: CreateRequirementVersionRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> RequirementView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        requirement = await repository.require_requirement(requirement_id)
        if RequirementStatus(requirement.status) is RequirementStatus.CONFIRMED:
            raise Conflict("a confirmed requirement is immutable; create a new requirement")
        await repository.add_requirement_version(
            requirement,
            base_version=request.base_version,
            spec=request.spec,
            change_summary=request.change_summary,
        )
        return requirement_view(requirement, request.spec)


@app.post("/api/v1/requirements/{requirement_id}/confirm", response_model=RequirementView)
async def confirm_requirement(
    requirement_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> RequirementView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        requirement = await repository.require_requirement(requirement_id)
        await BuilderService(repository).confirm_requirement(requirement)
        spec = RequirementSpec.model_validate(
            (await repository.current_requirement_version(requirement)).spec
        )
        return requirement_view(requirement, spec)


@app.post(
    "/api/v1/workspaces/{workspace_id}/design-sessions",
    response_model=DesignTurnAccepted,
    status_code=202,
)
async def create_design_session(
    workspace_id: UUID,
    request: CreateDesignSessionRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> DesignTurnAccepted:
    _require_workspace(principal, workspace_id)
    _require_role(principal, Role.BUSINESS_DESIGNER)
    if not settings.algorithm_task_design_enabled:
        raise HTTPException(status_code=503, detail="conversational design is disabled")
    initial_spec, planning_context = requirement_from_conversation(
        message=request.message,
        confirmed_facts=request.confirmed_facts,
    )
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        requirement = await repository.create_requirement(initial_spec)
        build = await repository.create_build(
            requirement=requirement,
            requirement_version=1,
        )
        message = await repository.add_design_message(
            build=build,
            role="user",
            content=request.message,
            requirement_version=1,
            manifest_revision=0,
        )
        build_id = build.id
        requirement_id = requirement.id
        message_id = message.id
        historical_manifests, historical_reliability = await repository.published_planning_context()
    payload = DesignSolutionPayload(
        requirement=initial_spec,
        requirement_version=1,
        manifest_revision=0,
        user_message=planning_context,
        recent_messages=[DesignMessageContext(role="user", content=planning_context)],
        solution_version=request.solution_version,
        historical_manifests=historical_manifests,
        historical_reliability=historical_reliability,
    )
    try:
        task = await _submit_design_task(
            principal=principal,
            build_id=build_id,
            payload=payload,
        )
    except Exception as exc:
        await _mark_design_task_creation_failure(
            principal=principal,
            build_id=build_id,
            exc=exc,
        )
        raise HTTPException(
            status_code=503,
            detail="business task control plane is unavailable",
        ) from exc
    await _bind_design_message_task(
        principal=principal,
        message_id=message_id,
        task_id=task.id,
    )
    return DesignTurnAccepted(
        build_id=str(build_id),
        requirement_id=str(requirement_id),
        business_task_id=str(task.id),
        requirement_version=1,
        manifest_revision=0,
        status=task.status,
    )


@app.get(
    "/api/v1/design-sessions/{build_id}",
    response_model=DesignSessionView,
)
async def get_design_session(
    build_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> DesignSessionView:
    latest_readiness = None
    latest_execution_plan = None
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        build = await repository.require_build(build_id)
        requirement = await repository.require_requirement(build.requirement_id)
        version = await repository.current_requirement_version(requirement)
        spec = RequirementSpec.model_validate(version.spec)
        manifest = (
            SolutionManifest.model_validate((await repository.current_manifest(build)).manifest)
            if build.current_manifest_revision is not None
            else None
        )
        current_task_id = build.current_business_task_id
        session_data = {
            "build_id": str(build.id),
            "requirement_id": str(requirement.id),
            "requirement_version": requirement.current_version,
            "manifest_revision": build.current_manifest_revision or 0,
            "build_status": build.status,
            "requirement_status": requirement.status,
            "business_task_id": str(current_task_id) if current_task_id else None,
            "requirement": spec,
            "manifest": manifest,
            "blueprint_revision": build.current_blueprint_revision or 0,
            "blueprint": (
                SolutionBlueprint.model_validate(
                    (await repository.current_blueprint(build)).blueprint
                )
                if build.current_blueprint_revision is not None
                else None
            ),
            "block_subgraphs": [
                BlockSubgraphDraft.model_validate(record.subgraph)
                for record in await repository.current_block_subgraphs(build)
            ],
            "construction_state": ConstructionState.model_validate(build.construction_state),
        }
    if current_task_id is not None:
        async with task_database.session(workspace_id=principal.workspace_id) as session:
            task = await session.scalar(
                select(BusinessTask).where(BusinessTask.id == current_task_id)
            )
            result = task.result if task is not None else None
            if isinstance(result, dict):
                readiness_data = result.get("readiness")
                plan_data = result.get("execution_plan")
                if isinstance(readiness_data, dict):
                    latest_readiness = RequirementReadinessReport.model_validate(readiness_data)
                if isinstance(plan_data, dict):
                    latest_execution_plan = ExecutionPlan.model_validate(plan_data)
    return DesignSessionView(
        **session_data,
        latest_readiness=latest_readiness,
        latest_execution_plan=latest_execution_plan,
    )


@app.get(
    "/api/v1/design-sessions/{build_id}/messages",
    response_model=list[DesignMessageView],
)
async def get_design_messages(
    build_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> list[DesignMessageView]:
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        messages = await repository.design_messages(build_id)
        return [_design_message_view(message) for message in messages]


@app.post(
    "/api/v1/design-sessions/{build_id}/turns",
    response_model=DesignTurnAccepted,
    status_code=202,
)
async def create_design_turn(
    build_id: UUID,
    request: CreateDesignTurnRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> DesignTurnAccepted:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    if not settings.algorithm_task_design_enabled:
        raise HTTPException(status_code=503, detail="conversational design is disabled")
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        build = await repository.require_build(build_id, for_update=True)
        requirement = await repository.require_requirement(build.requirement_id)
        if requirement.current_version != request.requirement_base_version:
            raise Conflict("requirement_base_version is stale")
        current_revision = build.current_manifest_revision or 0
        if current_revision != request.manifest_base_revision:
            raise Conflict("manifest_base_revision is stale")
        current_blueprint_revision = build.current_blueprint_revision or 0
        if current_blueprint_revision != request.blueprint_base_revision:
            raise Conflict("blueprint_base_revision is stale")
        if (
            request.construction_action is not None
            and request.construction_action.action == "confirm_blueprint"
        ):
            try:
                confirmation_id = UUID(request.construction_action.proposal_id)
            except ValueError as exc:
                raise InvalidRequest("blueprint proposal_id must be a UUID") from exc
            confirmation = await repository.require_edit_proposal(build.id, confirmation_id)
            await _apply_construction_proposal(repository, build, confirmation)
            current_blueprint_revision = build.current_blueprint_revision or 0
        if request.construction_action is not None and request.construction_action.action == "undo":
            await _undo_construction(repository, build)
            current_blueprint_revision = build.current_blueprint_revision or 0
        version = await repository.current_requirement_version(requirement)
        spec = RequirementSpec.model_validate(version.spec)
        manifest = (
            SolutionManifest.model_validate((await repository.current_manifest(build)).manifest)
            if build.current_manifest_revision is not None
            else None
        )
        blueprint = (
            SolutionBlueprint.model_validate((await repository.current_blueprint(build)).blueprint)
            if build.current_blueprint_revision is not None
            else None
        )
        block_subgraphs = [
            BlockSubgraphDraft.model_validate(record.subgraph)
            for record in await repository.current_block_subgraphs(build)
        ]
        if request.proposal_id is not None:
            try:
                proposal_id = UUID(request.proposal_id)
            except ValueError as exc:
                raise InvalidRequest("proposal_id must be a UUID") from exc
            source_proposal = await repository.require_edit_proposal(build_id, proposal_id)
            if source_proposal.base_revision != current_revision:
                raise Conflict("proposal_id references a stale candidate manifest")
            candidate_manifest = source_proposal.validation.get("candidate_manifest")
            if not isinstance(candidate_manifest, dict):
                raise InvalidRequest("proposal_id does not contain a candidate manifest")
            manifest = SolutionManifest.model_validate(candidate_manifest)
        if request.selected_node_ids:
            if manifest is None:
                raise InvalidRequest(
                    "选中的节点尚未写入当前流程版本，请先点击“应用为新版本”，"
                    "再进行智能删除或关联流程分析。"
                )
            known_node_ids = {node.id for node in manifest.nodes}
            unknown_node_ids = set(request.selected_node_ids) - known_node_ids
            if unknown_node_ids:
                raise InvalidRequest(
                    f"selected nodes are not in the current design: {sorted(unknown_node_ids)}"
                )
        prior_messages = await repository.design_messages(build_id)
        message = await repository.add_design_message(
            build=build,
            role="user",
            content=request.message,
            requirement_version=requirement.current_version,
            manifest_revision=current_revision,
            blueprint_revision=current_blueprint_revision,
            block_id=(
                getattr(request.construction_action, "block_id", None)
                if request.construction_action is not None
                and request.construction_action.action in {"focus_block", "finish_block"}
                else ConstructionState.model_validate(build.construction_state).focused_block_id
            ),
        )
        message_id = message.id
        requirement_id = requirement.id
        recent_messages = [
            DesignMessageContext(role=item.role, content=item.content)
            for item in [*prior_messages, message][-20:]
        ]
        historical_manifests, historical_reliability = await repository.published_planning_context()
    payload = DesignSolutionPayload(
        requirement=spec,
        requirement_version=request.requirement_base_version,
        manifest=manifest,
        manifest_revision=request.manifest_base_revision,
        user_message=request.message,
        selected_node_ids=request.selected_node_ids,
        agent_advisor_focus=request.agent_advisor_focus,
        recent_messages=recent_messages,
        solution_version=manifest.version if manifest else "1.0.0",
        historical_manifests=historical_manifests,
        historical_reliability=historical_reliability,
        blueprint=blueprint,
        blueprint_revision=current_blueprint_revision,
        block_subgraphs=block_subgraphs,
        construction_state=ConstructionState.model_validate(build.construction_state),
        construction_action=request.construction_action,
    )
    try:
        task = await _submit_design_task(
            principal=principal,
            build_id=build_id,
            payload=payload,
        )
    except Exception as exc:
        await _mark_design_task_creation_failure(
            principal=principal,
            build_id=build_id,
            exc=exc,
        )
        raise HTTPException(
            status_code=503,
            detail="business task control plane is unavailable",
        ) from exc
    await _bind_design_message_task(
        principal=principal,
        message_id=message_id,
        task_id=task.id,
    )
    return DesignTurnAccepted(
        build_id=str(build_id),
        requirement_id=str(requirement_id),
        business_task_id=str(task.id),
        requirement_version=request.requirement_base_version,
        manifest_revision=request.manifest_base_revision,
        status=task.status,
    )


@app.post(
    "/api/v1/design-sessions/{build_id}/construction-proposals/{proposal_id}/apply",
)
async def apply_construction_proposal(
    build_id: UUID,
    proposal_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> dict[str, object]:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        build = await repository.require_build(build_id, for_update=True)
        proposal = await repository.require_edit_proposal(build_id, proposal_id)
        await _apply_construction_proposal(repository, build, proposal)
        return {
            "build_id": str(build.id),
            "scope_type": proposal.scope_type,
            "applied_revision": proposal.applied_revision,
            "blueprint_revision": build.current_blueprint_revision or 0,
            "construction_state": build.construction_state,
        }


@app.post("/api/v1/builds", response_model=BuildView, status_code=201)
async def create_build(
    request: CreateBuildRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> BuildView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    try:
        requirement_id = UUID(request.requirement_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="requirement_id must be a UUID") from exc
    use_algorithm_service = settings.algorithm_task_plan_enabled
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        requirement = await repository.require_requirement(requirement_id)
        requirement_spec = RequirementSpec.model_validate(
            (
                await repository.requirement_version(
                    requirement.id,
                    request.requirement_version,
                )
            ).spec
        )
        build = await BuilderService(repository).create_build(
            requirement=requirement,
            requirement_version=request.requirement_version,
            solution_version=request.solution_version,
            defer_execution=(use_algorithm_service or settings.prefect_orchestration_enabled),
        )
        response = await build_view(repository, build)
        build_id = build.id
    if use_algorithm_service:
        try:
            async with task_database.session(workspace_id=principal.workspace_id) as session:
                await BusinessTaskRepository(
                    session,
                    workspace_id=principal.workspace_id,
                    actor_user_id=principal.user_id,
                ).create(
                    CreateBusinessTaskRequest(
                        task_type=BusinessTaskType.PLAN_SOLUTION,
                        domain_type="build",
                        domain_id=str(build_id),
                        payload=PlanSolutionPayload(
                            requirement=requirement_spec,
                            solution_version=request.solution_version,
                        ),
                    ),
                    client_idempotency_key=f"build:{build_id}:plan",
                    default_timeout_seconds=(settings.default_business_task_timeout_seconds),
                )
                await session.flush()
        except Exception as exc:
            await _mark_orchestration_failure(
                principal=principal,
                build_id=build_id,
                expected=BuildStatus.PLANNING,
                target=BuildStatus.CANCELLED,
                action="build.business_task_creation_failed",
                exc=exc,
            )
            raise HTTPException(
                status_code=503,
                detail="business task control plane is unavailable",
            ) from exc
        async with database.session(workspace_id=principal.workspace_id) as session:
            repository = BuilderRepository(session, principal)
            response = await build_view(repository, await repository.require_build(build_id))
        return response
    if settings.prefect_orchestration_enabled:
        try:
            flow_run_id = await schedule_build_plan(
                workspace_id=principal.workspace_id,
                user_id=principal.user_id,
                build_id=build_id,
                solution_version=request.solution_version,
            )
        except Exception as exc:
            await _mark_orchestration_failure(
                principal=principal,
                build_id=build_id,
                expected=BuildStatus.PLANNING,
                target=BuildStatus.CANCELLED,
                action="build.planning_schedule_failed",
                exc=exc,
            )
            raise HTTPException(status_code=503, detail="Prefect planning is unavailable") from exc
        await _record_prefect_run(
            principal=principal,
            build_id=build_id,
            action="build.planning_scheduled",
            flow_run_id=flow_run_id,
        )
    return response


@app.get("/api/v1/builds/{build_id}", response_model=BuildView)
async def get_build(
    build_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> BuildView:
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        return await build_view(repository, await repository.require_build(build_id))


@app.get("/api/v1/builds/{build_id}/events")
async def build_events(
    build_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> dict[str, object]:
    async with database.session(workspace_id=principal.workspace_id) as session:
        events = await BuilderRepository(session, principal).build_events(build_id)
        return {
            "events": [
                {
                    "event_id": str(event.id),
                    "event_type": event.action,
                    "occurred_at": event.occurred_at,
                    "detail": event.detail,
                    "before_sha256": event.before_sha256,
                    "after_sha256": event.after_sha256,
                }
                for event in events
            ]
        }


@app.get("/api/v1/builds/{build_id}/manifest-revisions")
async def manifest_revisions(
    build_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> dict[str, object]:
    async with database.session(workspace_id=principal.workspace_id) as session:
        records = await BuilderRepository(session, principal).manifest_revisions(build_id)
        return {
            "revisions": [
                {
                    "revision": record.revision,
                    "content_sha256": record.content_sha256,
                    "manifest": record.manifest,
                    "created_at": record.created_at,
                    "created_by": str(record.created_by),
                }
                for record in records
            ]
        }


@app.post(
    "/api/v1/builds/{build_id}/edit-proposals",
    status_code=201,
)
async def create_edit_proposal(
    build_id: UUID,
    request: CreateEditProposalRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> object:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    use_algorithm = request.kind == "graph_commands" or (
        request.kind == "natural_language" and settings.algorithm_task_edit_enabled
    )
    if use_algorithm:
        async with database.session(workspace_id=principal.workspace_id) as session:
            repository = BuilderRepository(session, principal)
            build = await repository.require_build(build_id)
            if build.current_manifest_revision != request.base_revision:
                raise Conflict("base_revision is stale")
            manifest = SolutionManifest.model_validate(
                (await repository.current_manifest(build)).manifest
            )
        payload = ReviseSolutionPayload(
            base_revision=request.base_revision,
            manifest=manifest,
            instruction=request.instruction,
            selected_node_ids=request.selected_node_ids,
            commands=request.commands,
        )
        async with task_database.session(workspace_id=principal.workspace_id) as session:
            task = await BusinessTaskRepository(
                session,
                workspace_id=principal.workspace_id,
                actor_user_id=principal.user_id,
            ).create(
                CreateBusinessTaskRequest(
                    task_type=BusinessTaskType.REVISE_SOLUTION,
                    domain_type="build",
                    domain_id=str(build_id),
                    payload=payload,
                ),
                client_idempotency_key=(
                    f"build:{build_id}:revise:{request.base_revision}:"
                    f"{content_sha256(payload.model_dump(mode='json'))}"
                ),
                default_timeout_seconds=settings.default_business_task_timeout_seconds,
            )
            await session.flush()
            return JSONResponse(
                status_code=202,
                content=business_task_view(task).model_dump(mode="json"),
            )
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        build = await repository.require_build(build_id)
        proposal = await BuilderService(repository).propose_edit(
            build=build,
            kind=request.kind,
            base_revision=request.base_revision,
            instruction=request.instruction,
            requested_patch=request.patch,
        )
        return proposal_view(proposal)


@app.post(
    "/api/v1/builds/{build_id}/customization-requests",
    response_model=CustomizationRequestView,
    status_code=202,
)
async def create_customization_request(
    build_id: UUID,
    request: CustomerCustomizationRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> CustomizationRequestView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        build = await repository.require_build(build_id, for_update=True)
        if build.current_manifest_revision != request.base_revision:
            raise Conflict("customization base_revision is stale")
        manifest_record = await repository.current_manifest(build)
        manifest = SolutionManifest.model_validate(manifest_record.manifest)
        requirement_record = await repository.requirement_version(
            build.requirement_id,
            build.requirement_version,
        )
        requirement = RequirementSpec.model_validate(requirement_record.spec)
        record = await repository.create_customization_request(
            build=build,
            request=request,
        )
        request_id = record.id
    payload = DesignSolutionPayload(
        requirement=requirement,
        requirement_version=build.requirement_version,
        manifest=manifest,
        manifest_revision=request.base_revision,
        user_message=request.instruction,
        selected_node_ids=request.selected_node_ids,
        solution_version=manifest.version,
        customization_request_id=str(request_id),
        customization_request=request,
    )
    try:
        task = await _submit_customization_task(
            principal=principal,
            build_id=build_id,
            request_id=request_id,
            retry_count=0,
            payload=payload,
        )
    except Exception as exc:
        async with database.session(workspace_id=principal.workspace_id) as session:
            repository = BuilderRepository(session, principal)
            record = await repository.require_customization_request(
                build_id,
                request_id,
                for_update=True,
            )
            record.status = "REJECTED"
            record.error = {
                "code": "TASK_CREATION_FAILED",
                "message": str(exc)[:1000],
            }
        raise HTTPException(
            status_code=503,
            detail="customization task control plane is unavailable",
        ) from exc
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        record = await repository.require_customization_request(
            build_id,
            request_id,
            for_update=True,
        )
        await repository.bind_customization_task(record, task.id)
        return await _customization_view(repository, record)


@app.get(
    "/api/v1/builds/{build_id}/customization-requests/{request_id}",
    response_model=CustomizationRequestView,
)
async def get_customization_request(
    build_id: UUID,
    request_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> CustomizationRequestView:
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        record = await repository.require_customization_request(build_id, request_id)
        return await _customization_view(repository, record)


@app.post(
    "/api/v1/builds/{build_id}/customization-requests/{request_id}/retry",
    response_model=CustomizationRequestView,
    status_code=202,
)
async def retry_customization_request(
    build_id: UUID,
    request_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> CustomizationRequestView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        build = await repository.require_build(build_id, for_update=True)
        record = await repository.require_customization_request(
            build_id,
            request_id,
            for_update=True,
        )
        request = CustomerCustomizationRequest.model_validate(record.request)
        if build.current_manifest_revision != request.base_revision:
            raise Conflict("customization base_revision is stale")
        if record.status not in {
            "REJECTED",
            "NEEDS_CAPABILITY",
            "NEEDS_RESOURCE",
        }:
            raise Conflict("customization request is not retryable in its current state")
        manifest = SolutionManifest.model_validate(
            (await repository.current_manifest(build)).manifest
        )
        requirement_record = await repository.requirement_version(
            build.requirement_id,
            build.requirement_version,
        )
        requirement = RequirementSpec.model_validate(requirement_record.spec)
        record.retry_count += 1
        retry_count = record.retry_count
    payload = DesignSolutionPayload(
        requirement=requirement,
        requirement_version=build.requirement_version,
        manifest=manifest,
        manifest_revision=request.base_revision,
        user_message=request.instruction,
        selected_node_ids=request.selected_node_ids,
        solution_version=manifest.version,
        customization_request_id=str(request_id),
        customization_request=request,
    )
    task = await _submit_customization_task(
        principal=principal,
        build_id=build_id,
        request_id=request_id,
        retry_count=retry_count,
        payload=payload,
    )
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        record = await repository.require_customization_request(
            build_id,
            request_id,
            for_update=True,
        )
        record.decision = None
        record.proposal_id = None
        await repository.bind_customization_task(record, task.id)
        return await _customization_view(repository, record)


@app.post(
    "/api/v1/builds/{build_id}/resource-drafts/{draft_id}/approve",
    response_model=ResourceDraftView,
)
async def approve_resource_draft(
    build_id: UUID,
    draft_id: UUID,
    request: ApproveResourceDraftRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> ResourceDraftView:
    _require_role(principal, Role.CAPABILITY_MAINTAINER, Role.PLATFORM_ADMIN)
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        draft = await repository.require_resource_draft(
            build_id,
            draft_id,
            for_update=True,
        )
        await repository.approve_resource_draft(
            draft,
            approve=request.action == "approve",
            comment=request.comment,
        )
        customization = await repository.require_customization_request(
            build_id,
            draft.customization_request_id,
            for_update=True,
        )
        drafts = await repository.resource_drafts(customization.id)
        if request.action == "reject":
            customization.status = "REJECTED"
        elif all(item.status == "APPROVED" for item in drafts):
            customization.status = "PROPOSAL_READY"
        return _resource_draft_view(draft)


@app.put("/api/v1/builds/{build_id}/layout", response_model=BuildView)
async def update_build_layout(
    build_id: UUID,
    layout: GraphLayout,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> BuildView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        build = await repository.require_build(build_id, for_update=True)
        if build.current_manifest_revision is None:
            raise Conflict("build has no manifest layout")
        manifest = SolutionManifest.model_validate(
            (await repository.current_manifest(build)).manifest
        )
        unknown = {item.node_id for item in layout.nodes} - {node.id for node in manifest.nodes}
        if unknown:
            raise InvalidRequest(f"layout references unknown nodes: {sorted(unknown)}")
        await repository.update_current_layout(build, layout.model_dump(mode="json"))
        return await build_view(repository, build)


@app.post("/api/v1/builds/{build_id}/sandbox-runs", status_code=202)
async def sandbox_run(
    build_id: UUID,
    request: SandboxRunRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> object:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        build = await repository.require_build(build_id)
        manifest = SolutionManifest.model_validate(
            (await repository.current_manifest(build)).manifest
        )
        if request.entrypoint not in {item.name for item in manifest.entrypoints}:
            raise InvalidRequest(f"unknown entrypoint: {request.entrypoint}")
        resolved_resources = await _resolved_workspace_resources(session, manifest)
    payload = RunSolutionPayload(
        manifest=manifest,
        entrypoint=request.entrypoint,
        input=request.input,
        artifact_refs=request.artifact_refs,
        resolved_resources=resolved_resources,
    )
    async with task_database.session(workspace_id=principal.workspace_id) as session:
        task = await BusinessTaskRepository(
            session,
            workspace_id=principal.workspace_id,
            actor_user_id=principal.user_id,
        ).create(
            CreateBusinessTaskRequest(
                task_type=BusinessTaskType.RUN_SOLUTION,
                domain_type="build_sandbox",
                domain_id=str(build_id),
                payload=payload,
            ),
            client_idempotency_key=f"sandbox:{build_id}:{uuid4()}",
            default_timeout_seconds=settings.default_business_task_timeout_seconds,
        )
        await session.flush()
        return business_task_view(task)


@app.post(
    "/api/v1/builds/{build_id}/edit-proposals/{proposal_id}/apply",
    response_model=BuildView,
)
async def apply_edit_proposal(
    build_id: UUID,
    proposal_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> BuildView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        build = await repository.require_build(build_id, for_update=True)
        proposal = await repository.require_edit_proposal(build_id, proposal_id)
        await BuilderService(repository).apply_edit(build=build, proposal=proposal)
        return await build_view(repository, build)


@app.post(
    "/api/v1/builds/{build_id}/edit-proposals/{proposal_id}/reject",
    response_model=EditProposalView,
)
async def reject_edit_proposal(
    build_id: UUID,
    proposal_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> EditProposalView:
    """Record an explicit candidate rejection without mutating an immutable graph version."""
    _require_role(principal, Role.BUSINESS_DESIGNER)
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        build = await repository.require_build(build_id, for_update=True)
        proposal = await repository.require_edit_proposal(build_id, proposal_id)
        await BuilderService(repository).reject_edit(build=build, proposal=proposal)
        return proposal_view(proposal)


@app.post("/api/v1/builds/{build_id}/evaluate")
async def evaluate_build(
    build_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> dict[str, object]:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    if settings.algorithm_task_evaluation_enabled:
        async with database.session(workspace_id=principal.workspace_id) as session:
            repository = BuilderRepository(session, principal)
            build = await repository.require_build(build_id, for_update=True)
            await BuilderService(repository).start_evaluation(build)
            manifest = SolutionManifest.model_validate(
                (await repository.current_manifest(build)).manifest
            )
        try:
            async with task_database.session(workspace_id=principal.workspace_id) as session:
                task = await BusinessTaskRepository(
                    session,
                    workspace_id=principal.workspace_id,
                    actor_user_id=principal.user_id,
                ).create(
                    CreateBusinessTaskRequest(
                        task_type=BusinessTaskType.EVALUATE_SOLUTION,
                        domain_type="build",
                        domain_id=str(build_id),
                        payload=EvaluateSolutionPayload(manifest=manifest),
                    ),
                    client_idempotency_key=(
                        f"build:{build_id}:evaluate:{build.current_manifest_revision}"
                    ),
                    default_timeout_seconds=(settings.default_business_task_timeout_seconds),
                )
                await session.flush()
                return {
                    "build_id": str(build_id),
                    "business_task_id": str(task.id),
                    "status": BuildStatus.EVALUATING,
                }
        except Exception as exc:
            await _mark_orchestration_failure(
                principal=principal,
                build_id=build_id,
                expected=BuildStatus.EVALUATING,
                target=BuildStatus.EVALUATION_FAILED,
                action="build.evaluation_task_creation_failed",
                exc=exc,
            )
            raise HTTPException(
                status_code=503,
                detail="business task control plane is unavailable",
            ) from exc
    if settings.prefect_orchestration_enabled:
        async with database.session(workspace_id=principal.workspace_id) as session:
            repository = BuilderRepository(session, principal)
            build = await repository.require_build(build_id, for_update=True)
            await BuilderService(repository).start_evaluation(build)
        try:
            flow_run_id = await schedule_build_evaluation(
                workspace_id=principal.workspace_id,
                user_id=principal.user_id,
                build_id=build_id,
            )
        except Exception as exc:
            await _mark_orchestration_failure(
                principal=principal,
                build_id=build_id,
                expected=BuildStatus.EVALUATING,
                target=BuildStatus.EVALUATION_FAILED,
                action="build.evaluation_schedule_failed",
                exc=exc,
            )
            raise HTTPException(
                status_code=503,
                detail="Prefect evaluation is unavailable",
            ) from exc
        await _record_prefect_run(
            principal=principal,
            build_id=build_id,
            action="build.evaluation_scheduled",
            flow_run_id=flow_run_id,
        )
        return {
            "build_id": str(build_id),
            "status": BuildStatus.EVALUATING,
            "flow_run_id": flow_run_id,
        }
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        build = await repository.require_build(build_id, for_update=True)
        report = await BuilderService(repository).evaluate(build)
        revision = build.current_manifest_revision
    content = report.model_dump_json(indent=2).encode("utf-8")
    artifact_id = uuid4()
    object_key = f"workspaces/{principal.workspace_id}/evaluations/{build_id}/{artifact_id}.json"
    await asyncio.to_thread(
        artifact_store.upload,
        object_key,
        io.BytesIO(content),
        content_type="application/json",
    )
    try:
        async with database.session(workspace_id=principal.workspace_id) as session:
            repository = BuilderRepository(session, principal)
            build = await repository.require_build(build_id)
            if build.current_manifest_revision != revision:
                raise Conflict("manifest changed while the evaluation report was stored")
            artifact = await repository.create_release_artifact(
                artifact_id=artifact_id,
                object_key=object_key,
                filename=f"evaluation-{build_id}-r{revision}.json",
                size_bytes=len(content),
                sha256=hashlib.sha256(content).hexdigest(),
            )
            await repository.attach_evaluation_artifact(build=build, artifact_id=artifact.id)
    except BaseException:
        await asyncio.to_thread(artifact_store.delete, object_key)
        raise
    return report.model_dump(mode="json")


@app.get("/api/v1/builds/{build_id}/evaluation")
async def get_build_evaluation(
    build_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> dict[str, object]:
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        build = await repository.require_build(build_id)
        evaluation = await repository.latest_evaluation(build)
        return dict(evaluation.report)


@app.post(
    "/api/v1/builds/{build_id}/submit-review",
    response_model=ReviewView,
    status_code=201,
)
async def submit_review(
    build_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> ReviewView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        build = await repository.require_build(build_id, for_update=True)
        review = await BuilderService(repository).submit_review(build)
        return review_view(review)


@app.post("/api/v1/reviews/{review_id}/decision", response_model=ReviewView)
async def decide_review(
    review_id: UUID,
    request: ReviewDecisionRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> ReviewView:
    _require_role(principal, Role.REVIEWER)
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        review = await repository.require_review(review_id, for_update=True)
        await BuilderService(repository).decide_review(
            review=review,
            decision=request.decision,
            comment=request.comment,
            clinical_signoff=request.clinical_signoff,
            allow_self_approval=settings.allow_self_approval,
        )
        return review_view(review)


@app.post("/api/v1/builds/{build_id}/publish", status_code=201)
async def publish_build(
    build_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> dict[str, object]:
    _require_role(principal, Role.REVIEWER)
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        build = await repository.require_build(build_id)
        release_package = await BuilderService(repository).prepare_release(build)
    if settings.is_production and not release_package.clinical_approved:
        raise Conflict("clinical signoff is required for a production clinical release")
    if settings.is_production and any(
        capability.image_digest is None for capability in release_package.solution_lock.capabilities
    ):
        raise Conflict("production release requires immutable capability image digests")
    artifact_id = uuid4()
    object_key = (
        f"workspaces/{principal.workspace_id}/solutions/"
        f"{release_package.manifest.id}/{release_package.manifest.version}/{artifact_id}.zip"
    )
    digest = hashlib.sha256(release_package.content).hexdigest()
    await asyncio.to_thread(
        artifact_store.upload,
        object_key,
        io.BytesIO(release_package.content),
        content_type="application/zip",
    )
    try:
        async with database.session(workspace_id=principal.workspace_id) as session:
            repository = BuilderRepository(session, principal)
            build = await repository.require_build(build_id, for_update=True)
            current = SolutionManifest.model_validate(
                (await repository.current_manifest(build)).manifest
            )
            if current != release_package.manifest:
                raise Conflict("manifest changed while the release package was stored")
            artifact = await repository.create_release_artifact(
                artifact_id=artifact_id,
                object_key=object_key,
                filename=(f"{release_package.manifest.id}-{release_package.manifest.version}.zip"),
                size_bytes=len(release_package.content),
                sha256=digest,
            )
            release = await repository.publish(
                build=build,
                manifest=release_package.manifest,
                solution_lock=release_package.solution_lock,
                artifact=artifact,
                clinical_approved=release_package.clinical_approved,
            )
            BUILD_STATE_MACHINE.require_transition(
                BuildStatus(build.status),
                BuildStatus.PUBLISHED,
            )
            build.status = BuildStatus.PUBLISHED
            result = {
                "solution_id": release.solution_id,
                "version": release.version,
                "artifact_id": str(release.artifact_id),
                "artifact_sha256": release.artifact_sha256,
                "clinical_approved": release.clinical_approved,
            }
    except BaseException:
        await asyncio.to_thread(artifact_store.delete, object_key)
        raise
    return result


@app.post(
    "/api/v1/builds/{build_id}/deployments",
    response_model=DeploymentView,
    status_code=201,
)
async def create_deployment(
    build_id: UUID,
    request: CreateDeploymentRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> DeploymentView:
    _require_role(principal, Role.OPERATOR, Role.BUSINESS_DESIGNER)
    if not settings.deployment_enabled:
        raise HTTPException(status_code=409, detail="Agent deployment is not enabled")
    alias = request.domain_alias or request.name
    endpoint = f"{settings.deployment_endpoint_base_url.rstrip('/')}/{alias}"
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        build = await repository.require_build(build_id, for_update=True)
        if BuildStatus(build.status) is not BuildStatus.PUBLISHED:
            raise Conflict("only a published build can be deployed")
        release = await repository.published_solution_for_build(build)
        deployment = await repository.create_deployment(
            build=build,
            release=release,
            name=request.name,
            exposure=request.exposure,
            endpoint=endpoint,
            replicas=request.replicas,
            max_concurrency=request.max_concurrency,
            auth_policy=request.auth_policy,
        )
        deployment_id = deployment.id
    return await _execute_deployment(principal=principal, deployment_id=deployment_id)


@app.get("/api/v1/deployments", response_model=list[DeploymentView])
async def list_deployments(
    principal: Annotated[Principal, Depends(authenticated_principal)],
    build_id: UUID | None = None,
) -> list[DeploymentView]:
    async with database.session(workspace_id=principal.workspace_id) as session:
        records = await BuilderRepository(session, principal).list_deployments(build_id=build_id)
        return [deployment_view(record) for record in records]


@app.get("/api/v1/deployments/{deployment_id}", response_model=DeploymentView)
async def get_deployment(
    deployment_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> DeploymentView:
    async with database.session(workspace_id=principal.workspace_id) as session:
        record = await BuilderRepository(session, principal).require_deployment(deployment_id)
        return deployment_view(record)


@app.post("/api/v1/deployments/{deployment_id}/stop", response_model=DeploymentView)
async def stop_deployment(
    deployment_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> DeploymentView:
    _require_role(principal, Role.OPERATOR)
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        deployment = await repository.require_deployment(deployment_id, for_update=True)
        if deployment.status in {DeploymentStatus.STOPPED, DeploymentStatus.SUPERSEDED}:
            return deployment_view(deployment)
        container_name = deployment.container_name
    if container_name:
        try:
            await DockerDeploymentEngine(settings, artifact_store).stop(container_name)
        except DeploymentError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        deployment = await repository.require_deployment(deployment_id, for_update=True)
        await repository.set_deployment_state(deployment, status=DeploymentStatus.STOPPED)
        return deployment_view(deployment)


@app.get("/api/v1/legacy/capabilities")
async def list_legacy_capabilities(
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> dict[str, object]:
    async with database.session(workspace_id=principal.workspace_id) as session:
        records = await session.scalars(
            select(CapabilityRecord).order_by(
                CapabilityRecord.capability_id,
                CapabilityRecord.version,
            )
        )
        return {"capabilities": [record.manifest for record in records]}


@app.get("/api/v1/legacy/capabilities/{capability_id}/versions")
async def legacy_capability_versions(
    capability_id: str,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> dict[str, object]:
    async with database.session(workspace_id=principal.workspace_id) as session:
        records = await session.scalars(
            select(CapabilityRecord)
            .where(CapabilityRecord.capability_id == capability_id)
            .order_by(CapabilityRecord.version)
        )
        return {"versions": [record.manifest for record in records]}


@app.post("/api/v1/capabilities/search")
async def search_capabilities(
    query: dict[str, object],
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> dict[str, object]:
    return {
        "capabilities": await _algorithm_capabilities(
            principal=principal,
            query=str(query.get("query") or ""),
        )
    }


@app.get("/api/v1/capabilities")
async def list_algorithm_capabilities(
    principal: Annotated[Principal, Depends(authenticated_principal)],
    query: str = "",
) -> dict[str, object]:
    return {
        "capabilities": await _algorithm_capabilities(
            principal=principal,
            query=query,
        )
    }


@app.get("/api/v1/model-status", response_model=ModelRuntimeStatus)
async def get_algorithm_model_status(
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> ModelRuntimeStatus:
    return await _algorithm_model_status(principal=principal)


@app.get("/api/v1/solutions")
async def list_solutions(
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> dict[str, object]:
    async with database.session(workspace_id=principal.workspace_id) as session:
        releases = await session.scalars(
            select(PublishedSolution).order_by(
                PublishedSolution.solution_id,
                PublishedSolution.version,
            )
        )
        return {
            "solutions": [
                {
                    "solution_id": release.solution_id,
                    "version": release.version,
                    "artifact_sha256": release.artifact_sha256,
                    "clinical_approved": release.clinical_approved,
                }
                for release in releases
            ]
        }


@app.get("/api/v1/solutions/{solution_id}/versions")
async def solution_versions(
    solution_id: str,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> dict[str, object]:
    async with database.session(workspace_id=principal.workspace_id) as session:
        releases = await session.scalars(
            select(PublishedSolution)
            .where(PublishedSolution.solution_id == solution_id)
            .order_by(PublishedSolution.version)
        )
        return {
            "versions": [
                {
                    "version": release.version,
                    "manifest": release.manifest,
                    "solution_lock": release.solution_lock,
                    "artifact_sha256": release.artifact_sha256,
                    "clinical_approved": release.clinical_approved,
                }
                for release in releases
            ]
        }


async def _submit_design_task(
    *,
    principal: Principal,
    build_id: UUID,
    payload: DesignSolutionPayload,
) -> BusinessTask:
    async with task_database.session(workspace_id=principal.workspace_id) as session:
        task = await BusinessTaskRepository(
            session,
            workspace_id=principal.workspace_id,
            actor_user_id=principal.user_id,
        ).create(
            CreateBusinessTaskRequest(
                task_type=BusinessTaskType.DESIGN_SOLUTION,
                domain_type="build",
                domain_id=str(build_id),
                payload=payload,
            ),
            client_idempotency_key=(
                f"design:{build_id}:{payload.requirement_version}:"
                f"{payload.manifest_revision}:{content_sha256(payload)}"
            ),
            default_timeout_seconds=settings.default_business_task_timeout_seconds,
        )
        await session.flush()
        return task


async def _submit_customization_task(
    *,
    principal: Principal,
    build_id: UUID,
    request_id: UUID,
    retry_count: int,
    payload: DesignSolutionPayload,
) -> BusinessTask:
    async with task_database.session(workspace_id=principal.workspace_id) as session:
        task = await BusinessTaskRepository(
            session,
            workspace_id=principal.workspace_id,
            actor_user_id=principal.user_id,
        ).create(
            CreateBusinessTaskRequest(
                task_type=BusinessTaskType.DESIGN_SOLUTION,
                domain_type="build",
                domain_id=str(build_id),
                payload=payload,
            ),
            client_idempotency_key=(f"customization:{request_id}:attempt:{retry_count}"),
            default_timeout_seconds=settings.default_business_task_timeout_seconds,
        )
        await session.flush()
        return task


async def _bind_design_message_task(
    *,
    principal: Principal,
    message_id: UUID,
    task_id: UUID,
) -> None:
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        message = await repository.require_design_message(message_id)
        if message.business_task_id not in {None, task_id}:
            raise Conflict("design message is already bound to another task")
        message.business_task_id = task_id


async def _mark_design_task_creation_failure(
    *,
    principal: Principal,
    build_id: UUID,
    exc: Exception,
) -> None:
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        build = await repository.require_build(build_id, for_update=True)
        build.status = BuildStatus.NEEDS_INPUT
        await repository.audit(
            action="design.business_task_creation_failed",
            resource_type="build",
            resource_id=str(build.id),
            detail={"error_type": type(exc).__name__, "message": str(exc)[:1000]},
        )


def _design_message_view(message: DesignMessage) -> DesignMessageView:
    return DesignMessageView(
        id=str(message.id),
        workspace_id=str(message.workspace_id),
        build_id=str(message.build_id),
        sequence=message.sequence,
        role=message.role,
        content=message.content,
        business_task_id=(str(message.business_task_id) if message.business_task_id else None),
        requirement_version=message.requirement_version,
        manifest_revision=message.manifest_revision,
        blueprint_revision=message.blueprint_revision,
        block_id=message.block_id,
        block_revision=message.block_revision,
        created_by=str(message.created_by),
        created_at=message.created_at,
    )


async def _apply_construction_proposal(
    repository: BuilderRepository,
    build: object,
    proposal: EditProposalRecord,
) -> None:
    from agent_sdk.db.models import Build

    if not isinstance(build, Build):
        raise TypeError("construction proposal requires a Build")
    if proposal.applied_revision is not None:
        raise Conflict("construction proposal was already applied")
    if not proposal.validation.get("valid"):
        raise InvalidRequest("invalid construction proposal cannot be applied")
    if not isinstance(proposal.candidate_artifact, dict):
        raise InvalidRequest("construction proposal has no candidate artifact")
    if proposal.scope_type == "blueprint":
        current_blueprint_revision = build.current_blueprint_revision or 0
        if current_blueprint_revision != proposal.base_revision:
            raise Conflict("blueprint proposal base revision is stale")
        blueprint = SolutionBlueprint.model_validate(proposal.candidate_artifact)
        revision = await repository.add_blueprint_revision(build, blueprint)
        proposal.applied_revision = revision.revision
        build.construction_state = ConstructionState(
            phase=ConstructionPhase.SELECT_BLOCK,
            blueprint_revision=revision.revision,
        ).model_dump(mode="json")
        build.status = BuildStatus.NEEDS_INPUT
        return
    if proposal.scope_type == "block_subgraph":
        if not proposal.scope_id:
            raise InvalidRequest("block proposal has no block scope")
        current_block = await repository.current_block_subgraph(build, proposal.scope_id)
        current_revision = current_block.revision if current_block else 0
        if current_revision != proposal.base_revision:
            raise Conflict("block proposal base revision is stale")
        draft = BlockSubgraphDraft.model_validate(proposal.candidate_artifact)
        if draft.block_id != proposal.scope_id:
            raise InvalidRequest("block proposal candidate does not match its scope")
        block_record = await repository.add_block_subgraph_revision(build, draft)
        current_blueprint = SolutionBlueprint.model_validate(
            (await repository.current_blueprint(build)).blueprint
        )
        if proposal.scope_id not in {block.id for block in current_blueprint.blocks}:
            raise InvalidRequest("block proposal references an unknown blueprint block")
        affected_descendants = _blueprint_descendants(
            current_blueprint,
            proposal.scope_id,
        )
        blocks = [
            block.model_copy(
                update={
                    "status": BlueprintBlockStatus.DRAFT,
                    "child_graph_revision": block_record.revision,
                }
            )
            if block.id == proposal.scope_id
            else block.model_copy(update={"status": BlueprintBlockStatus.AFFECTED})
            if (block.id in affected_descendants and block.child_graph_revision is not None)
            else block
            for block in current_blueprint.blocks
        ]
        blueprint_record = await repository.add_blueprint_revision(
            build,
            current_blueprint.model_copy(update={"blocks": blocks}),
        )
        proposal.applied_revision = block_record.revision
        build.construction_state = ConstructionState(
            phase=ConstructionPhase.RECOMMEND_NODE,
            blueprint_revision=blueprint_record.revision,
            focused_block_id=proposal.scope_id,
            focused_node_ids=[node.id for node in draft.nodes[-1:]],
        ).model_dump(mode="json")
        build.status = BuildStatus.NEEDS_INPUT
        return
    raise InvalidRequest("proposal is not a blueprint or block construction proposal")


def _blueprint_descendants(
    blueprint: SolutionBlueprint,
    source_block_id: str,
) -> set[str]:
    adjacency: dict[str, set[str]] = {block.id: set() for block in blueprint.blocks}
    for edge in blueprint.edges:
        adjacency[edge.source].add(edge.target)
    for join in blueprint.and_joins:
        for source_id in join.source_ids:
            adjacency[source_id].add(join.target_id)
    descendants: set[str] = set()
    pending = list(adjacency[source_block_id])
    while pending:
        block_id = pending.pop()
        if block_id in descendants:
            continue
        descendants.add(block_id)
        pending.extend(adjacency[block_id])
    return descendants


async def _undo_construction(repository: BuilderRepository, build: object) -> None:
    from agent_sdk.db.models import Build

    if not isinstance(build, Build):
        raise TypeError("construction undo requires a Build")
    state = ConstructionState.model_validate(build.construction_state)
    if state.pending_proposal_id is not None:
        build.construction_state = state.model_copy(
            update={
                "phase": ConstructionPhase.RECOMMEND_NODE,
                "pending_proposal_id": None,
            }
        ).model_dump(mode="json")
        return
    if state.focused_block_id is None:
        raise InvalidRequest("there is no focused block to undo")
    current = await repository.current_block_subgraph(build, state.focused_block_id)
    if current is None:
        raise InvalidRequest("the focused block has no applied change to undo")
    previous = (
        await repository.block_subgraph_revision(
            build,
            state.focused_block_id,
            current.revision - 1,
        )
        if current.revision > 1
        else None
    )
    reverted = (
        BlockSubgraphDraft.model_validate(previous.subgraph)
        if previous is not None
        else BlockSubgraphDraft(block_id=state.focused_block_id)
    )
    reverted_record = await repository.add_block_subgraph_revision(build, reverted)
    current_blueprint = SolutionBlueprint.model_validate(
        (await repository.current_blueprint(build)).blueprint
    )
    blocks = [
        block.model_copy(
            update={
                "status": BlueprintBlockStatus.DRAFT,
                "child_graph_revision": reverted_record.revision,
            }
        )
        if block.id == state.focused_block_id
        else block
        for block in current_blueprint.blocks
    ]
    blueprint_record = await repository.add_blueprint_revision(
        build,
        current_blueprint.model_copy(update={"blocks": blocks}),
    )
    build.construction_state = state.model_copy(
        update={
            "phase": ConstructionPhase.RECOMMEND_NODE,
            "blueprint_revision": blueprint_record.revision,
            "focused_node_ids": [node.id for node in reverted.nodes[-1:]],
            "pending_proposal_id": None,
        }
    ).model_dump(mode="json")


async def _customization_view(
    repository: BuilderRepository,
    record: CustomizationRequestRecord,
) -> CustomizationRequestView:
    draft_records = await repository.resource_drafts(record.id)
    current_drafts = [
        ResourceDraft.model_validate(_resource_draft_payload(draft)) for draft in draft_records
    ]
    decision = (
        CustomizationDecision.model_validate(record.decision)
        if isinstance(record.decision, dict)
        else None
    )
    if decision is not None and current_drafts:
        decision = decision.model_copy(update={"resource_drafts": current_drafts})
    proposal = None
    if record.proposal_id is not None:
        proposal_record = await repository.require_edit_proposal(
            record.build_id,
            record.proposal_id,
        )
        validation = proposal_record.validation
        candidate = validation.get("candidate_manifest")
        if isinstance(candidate, dict):
            proposal = GraphEditProposal.model_validate(
                {
                    "request_id": str(record.id),
                    "mode": validation.get("customization_mode"),
                    "base_revision": proposal_record.base_revision,
                    "commands": validation.get("commands", []),
                    "patch": proposal_record.patch,
                    "manifest": candidate,
                    "affected_nodes": validation.get("affected_nodes", []),
                    "affected_block_ids": validation.get("affected_block_ids", []),
                    "change_summary": validation.get("impact_summary", []),
                    "validation": {
                        "valid": bool(validation.get("valid")),
                        "errors": validation.get("validation_errors", []),
                        "warnings": validation.get("validation_warnings", []),
                    },
                    "scope_expansion": validation.get("scope_expansion"),
                    "resource_drafts": (
                        [draft.model_dump(mode="json") for draft in current_drafts]
                        or validation.get("resource_drafts", [])
                    ),
                    "capability_gap": validation.get("capability_gap"),
                }
            )
    return CustomizationRequestView(
        id=str(record.id),
        build_id=str(record.build_id),
        workspace_id=str(record.workspace_id),
        status=record.status,
        request=CustomerCustomizationRequest.model_validate(record.request),
        decision=decision,
        proposal=proposal,
        proposal_id=str(record.proposal_id) if record.proposal_id else None,
        business_task_id=(str(record.business_task_id) if record.business_task_id else None),
        retry_count=record.retry_count,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def _resource_draft_view(draft: ResourceDraftRecord) -> ResourceDraftView:
    return ResourceDraftView(
        **_resource_draft_payload(draft),
        build_id=str(draft.build_id),
        approved_by=str(draft.approved_by) if draft.approved_by else None,
        approval_comment=draft.approval_comment,
        created_at=draft.created_at,
        updated_at=draft.updated_at,
    )


def _resource_draft_payload(draft: ResourceDraftRecord) -> dict[str, object]:
    return {
        "id": str(draft.id),
        "workspace_id": str(draft.workspace_id),
        "resource_id": draft.resource_id,
        "resource_type": draft.resource_type,
        "proposed_version": draft.proposed_version,
        "content": draft.content,
        "content_sha256": draft.content_sha256,
        "status": draft.status,
        "target_node_id": draft.target_node_id,
        "target_slot": draft.target_slot,
    }


async def _resolved_workspace_resources(
    session: AsyncSession,
    manifest: SolutionManifest,
) -> dict[str, dict[str, object]]:
    resolved: dict[str, dict[str, object]] = {}
    references = {
        (resource.id, resource.version, resource.content_sha256)
        for node in manifest.nodes
        for resource in node.resource_bindings.values()
        if resource.id.startswith("workspace.")
    }
    for resource_id, version, expected_sha256 in references:
        record = await session.scalar(
            select(ResourceVersionRecord).where(
                ResourceVersionRecord.resource_id == resource_id,
                ResourceVersionRecord.version == version,
            )
        )
        if record is None:
            raise InvalidRequest(
                f"bound workspace resource is not published: {resource_id}@{version}"
            )
        if record.status not in {"VERIFIED", "STABLE"}:
            raise InvalidRequest(
                f"bound workspace resource is not executable: {resource_id}@{version}"
            )
        if record.content_sha256 != expected_sha256:
            raise InvalidRequest(f"bound workspace resource hash mismatch: {resource_id}@{version}")
        resolved[f"{resource_id}@{version}"] = dict(record.content)
    return resolved


def _require_workspace(principal: Principal, workspace_id: UUID) -> None:
    if principal.workspace_id != workspace_id:
        raise HTTPException(status_code=403, detail="workspace path does not match token")


def _require_role(principal: Principal, *roles: Role) -> None:
    try:
        principal.require_any_role(*roles)
    except AuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
