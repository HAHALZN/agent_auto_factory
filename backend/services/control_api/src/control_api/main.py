from __future__ import annotations

import asyncio
import io
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID, uuid4

import httpx
from agent_contracts import (
    AcceptEvolutionProposalRequest,
    AgentAssetIntelligenceReport,
    AgentCompileJobView,
    AgentDesignProposal,
    AgentDraftRevision,
    AgentDraftView,
    AgentSessionDecisionRequest,
    AgentSessionStreamRequest,
    AgentSessionTurnRequest,
    AgentSessionView,
    AgentVersion,
    AgentVersionDiff,
    AgentView,
    AnalyzeAgentAssetsRequest,
    ApproveAgentDraftRevisionRequest,
    AssignHumanTaskRequest,
    CapabilityCatalogView,
    CapabilityPackageLock,
    CapabilityPackageSpec,
    ClaimHumanTaskRequest,
    CompileAgentDraftRequest,
    CompileProjectSolutionRequest,
    ConfirmAgentSolutionRequest,
    ConfirmGraphPatchRequest,
    ConfirmProjectSolutionRequest,
    CreateAgentDraftRequest,
    CreateAgentEntrypointRunRequest,
    CreateAgentRequest,
    CreateAgentSessionRequest,
    CreateProjectSolutionRequest,
    CreateWorkflowReleaseRequest,
    CreateWorkflowRunRequest,
    CreateWorkflowSandboxRunRequest,
    DiffAgentVersionsRequest,
    ExecuteWorkflowRunRequest,
    ExecuteWorkflowSandboxRequest,
    GraphCandidateView,
    GraphCheckpointListView,
    GraphCheckpointStateView,
    GraphPatch,
    GraphRunEventsView,
    GraphRunSnapshotView,
    GraphTopologyView,
    HumanTaskListView,
    HumanTaskSubmissionRequest,
    HumanTaskView,
    LocalTokenRequest,
    LocalTokenResponse,
    MatchProjectSolutionsRequest,
    PendingDecision,
    Permission,
    PlanningFeedback,
    ProjectRelease,
    ProjectSolutionCandidates,
    ProjectSolutionRevision,
    ProjectSolutionView,
    ProposeGraphPatchRequest,
    RegisterCapabilityPackageRequest,
    ReleaseHumanTaskRequest,
    ResumeGraphRunRequest,
    ResumeWorkflowRunRequest,
    RevertWorkflowRevisionRequest,
    Role,
    StageExecutionListView,
    StageExecutionPolicy,
    SubmitDecisionBundleRequest,
    UnassignHumanTaskRequest,
    UpdateWorkspaceStagePolicyRequest,
    WorkflowDraft,
    WorkflowDraftRevision,
    WorkflowGraph,
    WorkflowGraphV4,
    WorkflowNodeRef,
    WorkflowReleaseView,
    WorkflowRunEventsView,
    WorkflowRunView,
    WorkflowSandboxRunView,
    WorkspaceStagePolicy,
    content_sha256,
)
from agent_sdk.artifacts import ArtifactObjectStore
from agent_sdk.auth import (
    AuthorizationError,
    Principal,
    issue_local_token,
    issue_service_token,
)
from agent_sdk.db.models import (
    AgentCompileJobRecord,
    AgentDraftRecord,
    AgentDraftRevisionRecord,
    AgentRecord,
    AgentVersionRecord,
    Artifact,
    CapabilityPackageRecord,
    Membership,
    ProjectReleaseRecord,
    ProjectSolutionRecord,
    ProjectSolutionRevisionRecord,
    User,
    WorkflowReleaseRecord,
    WorkspaceStagePolicyRecord,
)
from agent_sdk.idempotency import RedisIdempotencyMiddleware
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import select, text

from control_api.agent_runtime import build_agent_execution_request
from control_api.dependencies import authenticated_principal, database, redis, settings
from control_api.project_compiler import build_project_release_package
from control_api.release import build_workflow_release_package


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    await redis.aclose()
    await database.dispose()


app = FastAPI(
    title="Agent Auto Factory Control API",
    version="2.0.0",
    lifespan=lifespan,
)
app.add_middleware(
    RedisIdempotencyMiddleware,
    redis=redis,
    service="control-api",
    excluded_paths={
        "/api/v2/auth/local-token",
        "/api/v2/auth/logout",
        "/api/v2/agent-session-turn-streams",
    },
)
artifact_store = ArtifactObjectStore(settings)
AGENT_COMPILER_VERSION = "2.0.0"
PROJECT_COMPILER_VERSION = "2.0.0"


@app.middleware("http")
async def agent_lifecycle_feature_gate(request: Request, call_next):  # type: ignore[no-untyped-def]
    lifecycle_prefixes = (
        "/api/v2/agents",
        "/api/v2/agent-drafts",
        "/api/v2/compile-jobs",
        "/api/v2/agent-versions",
        "/api/v2/projects/",
        "/api/v2/project-solutions",
        "/api/v2/project-releases",
        "/api/v2/evolution-proposals",
    )
    if not settings.agent_lifecycle_enabled and request.url.path.startswith(lifecycle_prefixes):
        return JSONResponse(status_code=404, content={"detail": "Agent lifecycle is disabled"})
    return await call_next(request)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "control-api"}


@app.get("/ready")
async def ready() -> dict[str, str]:
    async with database.session() as session:
        await session.execute(text("SELECT 1"))
    return {"status": "ready", "service": "control-api"}


@app.post("/api/v2/auth/local-token", response_model=LocalTokenResponse)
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


@app.post("/api/v2/auth/logout", status_code=204)
async def logout(response: Response) -> None:
    response.delete_cookie("agent_factory_session", path="/")
    response.delete_cookie("agent_factory_workspace", path="/")


@app.get("/api/v4/workspaces/{workspace_id}/stage-policy", response_model=WorkspaceStagePolicy)
async def get_workspace_stage_policy(
    workspace_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> WorkspaceStagePolicy:
    if workspace_id != principal.workspace_id:
        raise HTTPException(status_code=403, detail="workspace scope mismatch")
    async with database.session(workspace_id=workspace_id) as session:
        record = await session.scalar(
            select(WorkspaceStagePolicyRecord).where(
                WorkspaceStagePolicyRecord.workspace_id == workspace_id
            )
        )
        if record is None:
            return WorkspaceStagePolicy(
                workspace_id=str(workspace_id), policy=StageExecutionPolicy()
            )
        return WorkspaceStagePolicy(
            workspace_id=str(workspace_id),
            policy=record.policy,
            version=record.version,
            updated_by=str(record.updated_by),
            updated_at=record.updated_at,
        )


@app.put("/api/v4/workspaces/{workspace_id}/stage-policy", response_model=WorkspaceStagePolicy)
async def update_workspace_stage_policy(
    workspace_id: UUID,
    request: UpdateWorkspaceStagePolicyRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> WorkspaceStagePolicy:
    if workspace_id != principal.workspace_id:
        raise HTTPException(status_code=403, detail="workspace scope mismatch")
    _require_role(principal, Role.PLATFORM_ADMIN)
    async with database.session(workspace_id=workspace_id) as session:
        record = await session.scalar(
            select(WorkspaceStagePolicyRecord)
            .where(WorkspaceStagePolicyRecord.workspace_id == workspace_id)
            .with_for_update()
        )
        if record is None:
            if request.expected_version is not None:
                raise HTTPException(status_code=409, detail="workspace Stage policy is stale")
            record = WorkspaceStagePolicyRecord(
                workspace_id=workspace_id,
                policy=request.policy.model_dump(mode="json"),
                version=1,
                updated_by=principal.user_id,
            )
            session.add(record)
        else:
            if request.expected_version != record.version:
                raise HTTPException(status_code=409, detail="workspace Stage policy is stale")
            record.policy = request.policy.model_dump(mode="json")
            record.version += 1
            record.updated_by = principal.user_id
        await session.flush()
        return WorkspaceStagePolicy(
            workspace_id=str(workspace_id),
            policy=record.policy,
            version=record.version,
            updated_by=str(record.updated_by),
            updated_at=record.updated_at,
        )


async def _service_request(
    *,
    principal: Principal,
    service: str,
    method: str,
    path: str,
    payload: dict[str, object] | None = None,
    business_task_id: str | None = None,
) -> dict[str, object]:
    request_id = str(uuid4())
    if service == "algorithm":
        base_url = settings.algorithm_service_base_url
        audience = settings.algorithm_service_audience
        task_id = business_task_id or "agent-session"
        timeout = 60.0
    elif service == "runtime":
        base_url = settings.runtime_service_base_url
        audience = settings.runtime_service_audience
        task_id = business_task_id or "workflow-sandbox"
        timeout = 120.0
    else:
        raise ValueError(f"unknown internal service: {service}")
    token = issue_service_token(
        subject=settings.business_service_name,
        audience=audience,
        request_id=request_id,
        business_task_id=task_id,
        workspace_id=str(principal.workspace_id),
        settings=settings,
        actor_subject=principal.subject,
        actor_user_id=principal.user_id,
        permissions=_principal_permission_values(principal),
    )
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=3.0)) as client:
            response = await client.request(
                method,
                f"{base_url.rstrip('/')}{path}",
                params={
                    "workspace_id": str(principal.workspace_id),
                    "request_id": request_id,
                },
                headers={"Authorization": f"Bearer {token}"},
                json=payload,
            )
        if response.status_code in {404, 409, 422}:
            try:
                detail = response.json().get("detail", response.text)
            except ValueError:
                detail = response.text
            raise HTTPException(status_code=response.status_code, detail=detail)
        response.raise_for_status()
        body = response.json()
        if not isinstance(body, dict):
            raise ValueError("internal service returned a non-object response")
        return body
    except HTTPException:
        raise
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(status_code=503, detail=f"{service} service unavailable") from exc


async def _algorithm_request(
    *,
    principal: Principal,
    method: str,
    path: str,
    payload: dict[str, object] | None = None,
    business_task_id: str | None = None,
) -> dict[str, object]:
    return await _service_request(
        principal=principal,
        service="algorithm",
        method=method,
        path=path,
        payload=payload,
        business_task_id=business_task_id,
    )


async def _sync_capability_catalog(principal: Principal) -> None:
    async with database.session(workspace_id=principal.workspace_id) as session:
        package_records = await session.scalars(
            select(CapabilityPackageRecord)
            .where(CapabilityPackageRecord.workspace_id == principal.workspace_id)
            .order_by(
                CapabilityPackageRecord.package_id,
                CapabilityPackageRecord.version,
            )
        )
        packages = [record.package for record in package_records]
    await _algorithm_request(
        principal=principal,
        method="PUT",
        path="/internal/v2/capability-catalog",
        payload={"packages": packages},
    )


@app.get("/api/v2/capability-catalog", response_model=CapabilityCatalogView)
async def get_capability_catalog(
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> CapabilityCatalogView:
    _require_role(
        principal,
        Role.BUSINESS_DESIGNER,
        Role.CAPABILITY_MAINTAINER,
        Role.PLATFORM_ADMIN,
        Role.VIEWER,
    )
    async with database.session(workspace_id=principal.workspace_id) as session:
        records = await session.scalars(
            select(CapabilityPackageRecord).order_by(
                CapabilityPackageRecord.package_id,
                CapabilityPackageRecord.version,
            )
        )
        packages = [CapabilityPackageSpec.model_validate(record.package) for record in records]
    return CapabilityCatalogView(
        packages=packages,
        capabilities=[item for package in packages for item in package.capabilities],
        skills=[item for package in packages for item in package.skills],
        workflow_templates=[item for package in packages for item in package.workflow_templates],
    )


@app.post("/api/v2/capability-packages", response_model=CapabilityPackageSpec, status_code=201)
async def register_capability_package(
    request: RegisterCapabilityPackageRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> CapabilityPackageSpec:
    _require_role(principal, Role.CAPABILITY_MAINTAINER, Role.PLATFORM_ADMIN)
    package = request.package
    async with database.session(workspace_id=principal.workspace_id) as session:
        existing = await session.scalar(
            select(CapabilityPackageRecord).where(
                CapabilityPackageRecord.workspace_id == principal.workspace_id,
                CapabilityPackageRecord.package_id == package.id,
                CapabilityPackageRecord.version == package.version,
            )
        )
        if existing is not None:
            raise HTTPException(
                status_code=409,
                detail="Capability Package version already exists and is immutable",
            )
        session.add(
            CapabilityPackageRecord(
                workspace_id=principal.workspace_id,
                package_id=package.id,
                version=package.version,
                status=package.status.value,
                package=package.model_dump(mode="json"),
                content_sha256=package.content_sha256,
                registered_by=principal.user_id,
            )
        )
        await session.flush()
    await _sync_capability_catalog(principal)
    return package


@app.post("/api/v2/agents", response_model=AgentView, status_code=201)
async def create_agent(
    request: CreateAgentRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> AgentView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    async with database.session(workspace_id=principal.workspace_id) as session:
        existing = await session.scalar(
            select(AgentRecord).where(
                AgentRecord.workspace_id == principal.workspace_id,
                AgentRecord.definition_id == request.definition.id,
            )
        )
        if existing is not None:
            raise HTTPException(status_code=409, detail="Agent definition id already exists")
        record = AgentRecord(
            workspace_id=principal.workspace_id,
            definition_id=request.definition.id,
            definition=request.definition.model_dump(mode="json"),
            status="draft",
            created_by=principal.user_id,
        )
        session.add(record)
        await session.flush()
        return _agent_view(record)


@app.post("/api/v2/agents/{agent_id}/drafts", response_model=AgentDraftView, status_code=201)
async def create_agent_draft(
    agent_id: UUID,
    request: CreateAgentDraftRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> AgentDraftView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    async with database.session(workspace_id=principal.workspace_id) as session:
        agent = await session.scalar(
            select(AgentRecord).where(
                AgentRecord.id == agent_id,
                AgentRecord.workspace_id == principal.workspace_id,
            )
        )
        if agent is None:
            raise HTTPException(status_code=404, detail="Agent not found")
        if request.proposal.agent.id != agent.definition_id:
            raise HTTPException(status_code=409, detail="Proposal belongs to another Agent")
        if request.proposal.workspace_id != str(principal.workspace_id):
            raise HTTPException(status_code=403, detail="Proposal workspace scope mismatch")
        draft = AgentDraftRecord(
            workspace_id=principal.workspace_id,
            agent_id=agent.id,
            status="AWAITING_APPROVAL",
            current_revision=1,
            created_by=principal.user_id,
        )
        session.add(draft)
        await session.flush()
        revision = AgentDraftRevisionRecord(
            workspace_id=principal.workspace_id,
            agent_id=agent.id,
            draft_id=draft.id,
            revision=1,
            content_hash=content_sha256(request.proposal),
            proposal=request.proposal.model_dump(mode="json"),
            status="awaiting_approval",
        )
        session.add(revision)
        await session.flush()
        return _agent_draft_view(draft, revision)


@app.post(
    "/api/v2/agent-drafts/{draft_id}/revisions/{revision}/approve",
    response_model=AgentDraftView,
)
async def approve_agent_draft_revision(
    draft_id: UUID,
    revision: int,
    request: ApproveAgentDraftRevisionRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> AgentDraftView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    if request.revision != revision:
        raise HTTPException(status_code=409, detail="stale revision number")
    async with database.session(workspace_id=principal.workspace_id) as session:
        draft = await session.scalar(
            select(AgentDraftRecord)
            .where(
                AgentDraftRecord.id == draft_id,
                AgentDraftRecord.workspace_id == principal.workspace_id,
            )
            .with_for_update()
        )
        if draft is None:
            raise HTTPException(status_code=404, detail="Agent draft not found")
        record = await session.scalar(
            select(AgentDraftRevisionRecord)
            .where(
                AgentDraftRevisionRecord.draft_id == draft_id,
                AgentDraftRevisionRecord.revision == revision,
            )
            .with_for_update()
        )
        if record is None:
            raise HTTPException(status_code=404, detail="Agent draft revision not found")
        if draft.current_revision != revision or record.content_hash != request.content_hash:
            raise HTTPException(status_code=409, detail="stale revision or content hash")
        if record.status not in {"awaiting_approval", "approved"}:
            raise HTTPException(status_code=409, detail="Agent draft revision cannot be approved")
        record.status = "approved"
        record.approved_by = principal.user_id
        record.approved_at = datetime.now(UTC)
        draft.status = "APPROVED"
        await session.flush()
        return _agent_draft_view(draft, record)


@app.post(
    "/api/v2/agent-drafts/{draft_id}/compile",
    response_model=AgentCompileJobView,
    status_code=202,
)
async def compile_agent_draft(
    draft_id: UUID,
    request: CompileAgentDraftRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> AgentCompileJobView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    async with database.session(workspace_id=principal.workspace_id) as session:
        draft = await session.scalar(
            select(AgentDraftRecord)
            .where(
                AgentDraftRecord.id == draft_id,
                AgentDraftRecord.workspace_id == principal.workspace_id,
            )
            .with_for_update()
        )
        if draft is None:
            raise HTTPException(status_code=404, detail="Agent draft not found")
        revision = await session.scalar(
            select(AgentDraftRevisionRecord).where(
                AgentDraftRevisionRecord.draft_id == draft_id,
                AgentDraftRevisionRecord.revision == request.revision,
            )
        )
        if revision is None:
            raise HTTPException(status_code=404, detail="Agent draft revision not found")
        if (
            draft.current_revision != request.revision
            or revision.content_hash != request.content_hash
        ):
            raise HTTPException(status_code=409, detail="stale revision or content hash")
        if revision.status != "approved":
            raise HTTPException(status_code=409, detail="Agent draft revision is not approved")
        idempotency_key = f"{revision.id}:{revision.content_hash}:{AGENT_COMPILER_VERSION}"
        existing = await session.scalar(
            select(AgentCompileJobRecord).where(
                AgentCompileJobRecord.idempotency_key == idempotency_key
            )
        )
        if existing is not None:
            if existing.requested_version != request.version:
                raise HTTPException(
                    status_code=409,
                    detail="Approved revision is already compiling as another version",
                )
            return _agent_compile_job_view(existing)
        published = await session.scalar(
            select(AgentVersionRecord).where(
                AgentVersionRecord.agent_id == draft.agent_id,
                AgentVersionRecord.version == request.version,
            )
        )
        if published is not None:
            raise HTTPException(status_code=409, detail="Agent version is immutable and exists")
        job = AgentCompileJobRecord(
            workspace_id=principal.workspace_id,
            agent_id=draft.agent_id,
            draft_id=draft.id,
            revision_id=revision.id,
            revision=revision.revision,
            content_hash=revision.content_hash,
            requested_version=request.version,
            compiler_version=AGENT_COMPILER_VERSION,
            idempotency_key=idempotency_key,
            status="QUEUED",
            requested_by=principal.user_id,
        )
        session.add(job)
        draft.status = "COMPILING"
        await session.flush()
        return _agent_compile_job_view(job)


@app.get("/api/v2/compile-jobs/{job_id}", response_model=AgentCompileJobView)
async def get_agent_compile_job(
    job_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> AgentCompileJobView:
    async with database.session(workspace_id=principal.workspace_id) as session:
        job = await session.scalar(
            select(AgentCompileJobRecord).where(
                AgentCompileJobRecord.id == job_id,
                AgentCompileJobRecord.workspace_id == principal.workspace_id,
            )
        )
        if job is None:
            raise HTTPException(status_code=404, detail="Agent compile job not found")
        return _agent_compile_job_view(job)


@app.get("/api/v2/agent-versions/{version_id}", response_model=AgentVersion)
async def get_agent_version(
    version_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> AgentVersion:
    async with database.session(workspace_id=principal.workspace_id) as session:
        version = await session.scalar(
            select(AgentVersionRecord).where(
                AgentVersionRecord.id == version_id,
                AgentVersionRecord.workspace_id == principal.workspace_id,
            )
        )
        if version is None:
            raise HTTPException(status_code=404, detail="Agent version not found")
        return AgentVersion.model_validate(version.manifest)


@app.get(
    "/api/v2/agent-versions/{version_id}/assets",
    response_model=AgentAssetIntelligenceReport,
)
async def get_agent_version_assets(
    version_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> AgentAssetIntelligenceReport:
    version = await _load_agent_version(principal, version_id)
    payload = await _algorithm_request(
        principal=principal,
        method="POST",
        path="/internal/v2/agent-assets/analyze",
        payload=AnalyzeAgentAssetsRequest(version=version).model_dump(mode="json"),
        business_task_id="agent-assets",
    )
    return AgentAssetIntelligenceReport.model_validate(payload)


@app.get(
    "/api/v2/agent-versions/{version_id}/diff/{previous_version_id}",
    response_model=AgentVersionDiff,
)
async def get_agent_version_diff(
    version_id: UUID,
    previous_version_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> AgentVersionDiff:
    current = await _load_agent_version(principal, version_id)
    previous = await _load_agent_version(principal, previous_version_id)
    payload = await _algorithm_request(
        principal=principal,
        method="POST",
        path="/internal/v2/agent-assets/diff",
        payload=DiffAgentVersionsRequest(
            previous=previous,
            current=current,
        ).model_dump(mode="json"),
        business_task_id="agent-assets",
    )
    return AgentVersionDiff.model_validate(payload)


@app.post(
    "/api/v2/evolution-proposals/{proposal_id}/accept",
    response_model=AgentDraftView,
    status_code=201,
)
async def accept_evolution_proposal(
    proposal_id: str,
    request: AcceptEvolutionProposalRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> AgentDraftView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    if request.proposal.id != proposal_id:
        raise HTTPException(status_code=409, detail="stale EvolutionProposal id")
    if request.proposal.review_status != "proposed":
        raise HTTPException(status_code=409, detail="EvolutionProposal cannot be accepted")
    try:
        version_id = UUID(request.base_agent_version_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="base_agent_version_id must be a UUID") from exc
    async with database.session(workspace_id=principal.workspace_id) as session:
        version = await session.scalar(
            select(AgentVersionRecord).where(
                AgentVersionRecord.id == version_id,
                AgentVersionRecord.workspace_id == principal.workspace_id,
                AgentVersionRecord.status == "published",
            )
        )
        if version is None:
            raise HTTPException(status_code=404, detail="Base AgentVersion not found")
        manifest = AgentVersion.model_validate(version.manifest)
        if request.proposal.target_agent_id != manifest.agent_id:
            raise HTTPException(status_code=409, detail="EvolutionProposal targets another Agent")
        source_revision = await session.scalar(
            select(AgentDraftRevisionRecord).where(
                AgentDraftRevisionRecord.id == version.approved_revision_id,
                AgentDraftRevisionRecord.workspace_id == principal.workspace_id,
            )
        )
        if source_revision is None:
            raise HTTPException(status_code=409, detail="Base Agent revision is unavailable")
        source_proposal = AgentDesignProposal.model_validate(source_revision.proposal)
        evolution_decision = PendingDecision(
            id=f"accept:{request.proposal.id}",
            fact_key="agent.evolution_change",
            question=("请细化并确认演进建议：" + request.proposal.proposed_capability_or_change),
            suggested_answers=[request.proposal.proposed_capability_or_change],
            graph_impact=0.8,
            uncertainty=0.5,
            risk=0.5,
            user_cost=0.3,
        )
        evolved_proposal = source_proposal.model_copy(
            update={
                "id": f"{source_proposal.id}:evolution:{uuid4()}",
                "pending_decisions": [
                    *source_proposal.pending_decisions,
                    evolution_decision,
                ],
            }
        )
        draft = AgentDraftRecord(
            workspace_id=principal.workspace_id,
            agent_id=version.agent_id,
            status="DRAFT",
            current_revision=1,
            created_by=principal.user_id,
        )
        session.add(draft)
        await session.flush()
        revision = AgentDraftRevisionRecord(
            workspace_id=principal.workspace_id,
            agent_id=version.agent_id,
            draft_id=draft.id,
            revision=1,
            content_hash=content_sha256(evolved_proposal),
            proposal=evolved_proposal.model_dump(mode="json"),
            status="draft",
        )
        session.add(revision)
        await session.flush()
        return _agent_draft_view(draft, revision)


@app.post(
    "/api/v2/projects/{project_id}/solutions",
    response_model=ProjectSolutionView,
    status_code=201,
)
async def create_project_solution(
    project_id: UUID,
    request: CreateProjectSolutionRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> ProjectSolutionView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    async with database.session(workspace_id=principal.workspace_id) as session:
        records = await session.scalars(
            select(AgentVersionRecord)
            .where(
                AgentVersionRecord.workspace_id == principal.workspace_id,
                AgentVersionRecord.status == "published",
            )
            .order_by(AgentVersionRecord.created_at.desc())
        )
        candidate_versions = [AgentVersion.model_validate(record.manifest) for record in records]
    payload = await _algorithm_request(
        principal=principal,
        method="POST",
        path="/internal/v2/project-solution-proposals",
        payload=MatchProjectSolutionsRequest(
            proposal_id=str(uuid4()),
            project_id=str(project_id),
            requirements=request.requirements,
            candidate_versions=candidate_versions,
        ).model_dump(mode="json"),
        business_task_id="project-solution",
    )
    candidates = ProjectSolutionCandidates.model_validate(payload)
    if not candidates.proposals:
        raise HTTPException(
            status_code=422,
            detail="No AgentVersion satisfies all project hard constraints",
        )
    proposal = candidates.proposals[0]
    async with database.session(workspace_id=principal.workspace_id) as session:
        solution = ProjectSolutionRecord(
            workspace_id=principal.workspace_id,
            project_id=project_id,
            status="AWAITING_CONFIRMATION",
            current_revision=1,
            created_by=principal.user_id,
        )
        session.add(solution)
        await session.flush()
        revision = ProjectSolutionRevisionRecord(
            workspace_id=principal.workspace_id,
            solution_id=solution.id,
            revision=1,
            content_hash=content_sha256(proposal),
            proposal=proposal.model_dump(mode="json"),
            status="awaiting_confirmation",
        )
        session.add(revision)
        await session.flush()
        return _project_solution_view(solution, revision)


@app.post(
    "/api/v2/project-solutions/{solution_id}/revisions/{revision}/confirm",
    response_model=ProjectSolutionView,
)
async def confirm_project_solution(
    solution_id: UUID,
    revision: int,
    request: ConfirmProjectSolutionRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> ProjectSolutionView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    if request.revision != revision:
        raise HTTPException(status_code=409, detail="stale revision number")
    async with database.session(workspace_id=principal.workspace_id) as session:
        solution = await session.scalar(
            select(ProjectSolutionRecord)
            .where(
                ProjectSolutionRecord.id == solution_id,
                ProjectSolutionRecord.workspace_id == principal.workspace_id,
            )
            .with_for_update()
        )
        if solution is None:
            raise HTTPException(status_code=404, detail="Project solution not found")
        record = await session.scalar(
            select(ProjectSolutionRevisionRecord)
            .where(
                ProjectSolutionRevisionRecord.solution_id == solution_id,
                ProjectSolutionRevisionRecord.revision == revision,
            )
            .with_for_update()
        )
        if record is None:
            raise HTTPException(status_code=404, detail="Project solution revision not found")
        if solution.current_revision != revision or record.content_hash != request.content_hash:
            raise HTTPException(status_code=409, detail="stale revision or content hash")
        if record.status not in {"awaiting_confirmation", "confirmed"}:
            raise HTTPException(status_code=409, detail="Project solution cannot be confirmed")
        record.status = "confirmed"
        record.confirmed_by = principal.user_id
        record.confirmed_at = datetime.now(UTC)
        solution.status = "CONFIRMED"
        await session.flush()
        return _project_solution_view(solution, record)


@app.post(
    "/api/v2/project-solutions/{solution_id}/compile",
    response_model=ProjectRelease,
    status_code=201,
)
async def compile_project_solution(
    solution_id: UUID,
    request: CompileProjectSolutionRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> ProjectRelease:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    if request.compiler_version != PROJECT_COMPILER_VERSION:
        raise HTTPException(status_code=409, detail="Unsupported Project Compiler version")
    async with database.session(workspace_id=principal.workspace_id) as session:
        solution = await session.scalar(
            select(ProjectSolutionRecord).where(
                ProjectSolutionRecord.id == solution_id,
                ProjectSolutionRecord.workspace_id == principal.workspace_id,
            )
        )
        if solution is None:
            raise HTTPException(status_code=404, detail="Project solution not found")
        revision = await session.scalar(
            select(ProjectSolutionRevisionRecord).where(
                ProjectSolutionRevisionRecord.solution_id == solution_id,
                ProjectSolutionRevisionRecord.revision == request.revision,
            )
        )
        if revision is None:
            raise HTTPException(status_code=404, detail="Project solution revision not found")
        if (
            solution.current_revision != request.revision
            or revision.content_hash != request.content_hash
        ):
            raise HTTPException(status_code=409, detail="stale revision or content hash")
        if revision.status != "confirmed":
            raise HTTPException(status_code=409, detail="Project solution is not confirmed")
        existing = await session.scalar(
            select(ProjectReleaseRecord).where(
                ProjectReleaseRecord.solution_revision_id == revision.id
            )
        )
        if existing is not None:
            return _project_release(existing)
        proposal = _project_solution_revision(revision)
        try:
            base_version_id = UUID(proposal.proposal.base_agent_version_id)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail="Invalid base AgentVersion id") from exc
        base_record = await session.scalar(
            select(AgentVersionRecord).where(
                AgentVersionRecord.id == base_version_id,
                AgentVersionRecord.workspace_id == principal.workspace_id,
                AgentVersionRecord.status == "published",
            )
        )
        if base_record is None:
            raise HTTPException(status_code=409, detail="Locked base AgentVersion is unavailable")
        base = AgentVersion.model_validate(base_record.manifest)
    try:
        package = build_project_release_package(
            base,
            proposal,
            compiler_version=request.compiler_version,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    artifact_id = uuid4()
    object_key = (
        f"project-releases/{principal.workspace_id}/{solution.project_id}/"
        f"{package.package_sha256}/{artifact_id}.zip"
    )
    await asyncio.to_thread(
        artifact_store.upload,
        object_key,
        io.BytesIO(package.content),
        content_type="application/zip",
    )
    try:
        async with database.session(workspace_id=principal.workspace_id) as session:
            session.add(
                Artifact(
                    id=artifact_id,
                    workspace_id=principal.workspace_id,
                    object_key=object_key,
                    filename=f"project-{solution.project_id}-{package.package_sha256[:12]}.zip",
                    content_type="application/zip",
                    size_bytes=len(package.content),
                    sha256=package.package_sha256,
                    sensitivity="internal",
                    created_by=principal.user_id,
                )
            )
            record = ProjectReleaseRecord(
                workspace_id=principal.workspace_id,
                project_id=solution.project_id,
                solution_revision_id=revision.id,
                base_agent_version_id=UUID(package.base_agent_version_id),
                base_agent_version_hash=package.base_agent_version_hash,
                project_diff=package.project_diff,
                package_sha256=package.package_sha256,
                object_key=object_key,
                compiler_version=request.compiler_version,
                status="released",
                released_by=principal.user_id,
            )
            session.add(record)
            stored_solution = await session.get(ProjectSolutionRecord, solution_id)
            if stored_solution is not None:
                stored_solution.status = "RELEASED"
            await session.flush()
            return _project_release(record)
    except Exception:
        await asyncio.to_thread(artifact_store.delete, object_key)
        raise


@app.get("/api/v2/project-releases/{release_id}", response_model=ProjectRelease)
async def get_project_release(
    release_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> ProjectRelease:
    async with database.session(workspace_id=principal.workspace_id) as session:
        record = await session.scalar(
            select(ProjectReleaseRecord).where(
                ProjectReleaseRecord.id == release_id,
                ProjectReleaseRecord.workspace_id == principal.workspace_id,
            )
        )
        if record is None:
            raise HTTPException(status_code=404, detail="Project release not found")
        return _project_release(record)


@app.post(
    "/api/v2/agent-versions/{version_id}/runs",
    response_model=WorkflowRunView,
    status_code=202,
)
async def run_agent_version_entrypoint(
    version_id: UUID,
    request: CreateAgentEntrypointRunRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> WorkflowRunView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    version = await _load_agent_version(principal, version_id)
    execution = await _agent_execution_request(
        principal=principal,
        version=version,
        source_release_id=version_id,
        request=request,
    )
    response = await _service_request(
        principal=principal,
        service="runtime",
        method="POST",
        path=f"/internal/v3/workflow-releases/{version_id}/runs",
        business_task_id="workflow-run",
        payload=execution.model_dump(mode="json"),
    )
    return WorkflowRunView.model_validate(response)


@app.post(
    "/api/v2/project-releases/{release_id}/runs",
    response_model=WorkflowRunView,
    status_code=202,
)
async def run_project_release_entrypoint(
    release_id: UUID,
    request: CreateAgentEntrypointRunRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> WorkflowRunView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    async with database.session(workspace_id=principal.workspace_id) as session:
        release = await session.scalar(
            select(ProjectReleaseRecord).where(
                ProjectReleaseRecord.id == release_id,
                ProjectReleaseRecord.workspace_id == principal.workspace_id,
                ProjectReleaseRecord.status.in_({"released", "delivered"}),
            )
        )
        if release is None:
            raise HTTPException(status_code=404, detail="Project release not found")
        base_record = await session.scalar(
            select(AgentVersionRecord).where(
                AgentVersionRecord.id == release.base_agent_version_id,
                AgentVersionRecord.workspace_id == principal.workspace_id,
                AgentVersionRecord.manifest_sha256 == release.base_agent_version_hash,
                AgentVersionRecord.status == "published",
            )
        )
        if base_record is None:
            raise HTTPException(status_code=409, detail="Locked base AgentVersion is unavailable")
        version = AgentVersion.model_validate(base_record.manifest)
        effective_graphs = release.project_diff.get("effective_workflow_graphs")
        if isinstance(effective_graphs, dict):
            version = version.model_copy(
                update={
                    "workflow_graphs": [
                        WorkflowGraph.model_validate(graph)
                        for _, graph in sorted(effective_graphs.items())
                    ]
                }
            )
    execution = await _agent_execution_request(
        principal=principal,
        version=version,
        source_release_id=release_id,
        request=request,
        source_package_sha256=release.package_sha256,
        source_object_key=release.object_key,
    )
    response = await _service_request(
        principal=principal,
        service="runtime",
        method="POST",
        path=f"/internal/v3/workflow-releases/{release_id}/runs",
        business_task_id="workflow-run",
        payload=execution.model_dump(mode="json"),
    )
    return WorkflowRunView.model_validate(response)


@app.post("/api/v2/agent-sessions", response_model=AgentSessionView, status_code=201)
async def create_agent_session(
    request: CreateAgentSessionRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> AgentSessionView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    await _sync_capability_catalog(principal)
    response = await _algorithm_request(
        principal=principal,
        method="POST",
        path="/internal/v2/agent-sessions",
        payload=request.model_dump(mode="json"),
    )
    return AgentSessionView.model_validate(response)


@app.get("/api/v2/agent-sessions/{session_id}", response_model=AgentSessionView)
async def get_agent_session(
    session_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> AgentSessionView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    response = await _algorithm_request(
        principal=principal,
        method="GET",
        path=f"/internal/v2/agent-sessions/{session_id}",
    )
    return AgentSessionView.model_validate(response)


@app.post("/api/v2/agent-sessions/{session_id}/turns", response_model=AgentSessionView)
async def create_agent_session_turn(
    session_id: UUID,
    request: AgentSessionTurnRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> AgentSessionView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    response = await _algorithm_request(
        principal=principal,
        method="POST",
        path=f"/internal/v2/agent-sessions/{session_id}/turns",
        payload=request.model_dump(mode="json"),
    )
    return AgentSessionView.model_validate(response)


def _sse_event(event: str, data: dict[str, object]) -> str:
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return f"event: {event}\ndata: {payload}\n\n"


def _assistant_chunks(content: str, *, size: int = 24) -> list[str]:
    return [content[index : index + size] for index in range(0, len(content), size)]


def _agent_view(record: AgentRecord) -> AgentView:
    return AgentView(
        id=str(record.id),
        workspace_id=str(record.workspace_id),
        definition=record.definition,
        status=record.status,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def _agent_draft_revision(record: AgentDraftRevisionRecord) -> AgentDraftRevision:
    return AgentDraftRevision(
        id=str(record.id),
        agent_id=AgentDesignProposal.model_validate(record.proposal).agent.id,
        draft_id=str(record.draft_id),
        revision=record.revision,
        proposal=AgentDesignProposal.model_validate(record.proposal),
        content_hash=record.content_hash,
        status=record.status,
        approved_by=str(record.approved_by) if record.approved_by is not None else None,
        approved_at=record.approved_at,
        created_at=record.created_at,
    )


def _agent_draft_view(
    draft: AgentDraftRecord,
    revision: AgentDraftRevisionRecord,
) -> AgentDraftView:
    return AgentDraftView(
        id=str(draft.id),
        agent_id=str(draft.agent_id),
        workspace_id=str(draft.workspace_id),
        status=draft.status,
        current_revision=draft.current_revision,
        revision=_agent_draft_revision(revision),
        created_at=draft.created_at,
        updated_at=draft.updated_at,
    )


def _agent_compile_job_view(record: AgentCompileJobRecord) -> AgentCompileJobView:
    return AgentCompileJobView(
        id=str(record.id),
        agent_id=str(record.agent_id),
        draft_id=str(record.draft_id),
        revision_id=str(record.revision_id),
        revision=record.revision,
        content_hash=record.content_hash,
        requested_version=record.requested_version,
        compiler_version=record.compiler_version,
        status=record.status,
        result_version_id=(
            str(record.result_version_id) if record.result_version_id is not None else None
        ),
        error=record.error,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


async def _load_agent_version(principal: Principal, version_id: UUID) -> AgentVersion:
    async with database.session(workspace_id=principal.workspace_id) as session:
        version = await session.scalar(
            select(AgentVersionRecord).where(
                AgentVersionRecord.id == version_id,
                AgentVersionRecord.workspace_id == principal.workspace_id,
            )
        )
        if version is None:
            raise HTTPException(status_code=404, detail="Agent version not found")
        return AgentVersion.model_validate(version.manifest)


async def _agent_execution_request(
    *,
    principal: Principal,
    version: AgentVersion,
    source_release_id: UUID,
    request: CreateAgentEntrypointRunRequest,
    source_package_sha256: str | None = None,
    source_object_key: str | None = None,
) -> ExecuteWorkflowRunRequest:
    if version.compiler_version != AGENT_COMPILER_VERSION:
        raise HTTPException(
            status_code=409,
            detail="AgentVersion compiler is incompatible with this runtime",
        )
    package_locks = {
        (lock.subject_id, lock.version): lock
        for lock in version.dependency_locks
        if lock.kind == "package"
    }
    packages: list[CapabilityPackageSpec] = []
    async with database.session(workspace_id=principal.workspace_id) as session:
        for (package_id, package_version), lock in sorted(package_locks.items()):
            record = await session.scalar(
                select(CapabilityPackageRecord).where(
                    CapabilityPackageRecord.workspace_id == principal.workspace_id,
                    CapabilityPackageRecord.package_id == package_id,
                    CapabilityPackageRecord.version == package_version,
                )
            )
            if record is None:
                raise HTTPException(
                    status_code=409,
                    detail=f"Locked Capability Package is unavailable: {package_id}",
                )
            package = CapabilityPackageSpec.model_validate(record.package)
            if package.content_sha256 != lock.content_sha256:
                raise HTTPException(
                    status_code=409,
                    detail=f"Locked Capability Package hash changed: {package_id}",
                )
            packages.append(package)
        if any(graph.schema_version == "workflow.graph.v3" for graph in version.workflow_graphs):
            dynamic_records = list(
                (
                    await session.scalars(
                        select(CapabilityPackageRecord).where(
                            CapabilityPackageRecord.workspace_id == principal.workspace_id,
                            CapabilityPackageRecord.status.in_(["verified", "stable"]),
                        )
                    )
                ).all()
            )
            known_packages = {(item.id, item.version) for item in packages}
            for record in dynamic_records:
                package = CapabilityPackageSpec.model_validate(record.package)
                if (package.id, package.version) not in known_packages:
                    packages.append(package)
                    known_packages.add((package.id, package.version))
    try:
        return build_agent_execution_request(
            version,
            source_release_id=str(source_release_id),
            workspace_id=str(principal.workspace_id),
            entrypoint_id=request.entrypoint_id,
            input=request.input,
            packages=packages,
            actor_permissions=_principal_permission_values(principal),
            source_package_sha256=source_package_sha256,
            source_object_key=source_object_key,
        )
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _project_solution_revision(
    record: ProjectSolutionRevisionRecord,
) -> ProjectSolutionRevision:
    return ProjectSolutionRevision(
        id=str(record.id),
        solution_id=str(record.solution_id),
        revision=record.revision,
        proposal=record.proposal,
        content_hash=record.content_hash,
        status=record.status,
        confirmed_by=str(record.confirmed_by) if record.confirmed_by is not None else None,
        confirmed_at=record.confirmed_at,
    )


def _project_solution_view(
    solution: ProjectSolutionRecord,
    revision: ProjectSolutionRevisionRecord,
) -> ProjectSolutionView:
    return ProjectSolutionView(
        id=str(solution.id),
        project_id=str(solution.project_id),
        workspace_id=str(solution.workspace_id),
        status=solution.status,
        current_revision=solution.current_revision,
        revision=_project_solution_revision(revision),
    )


def _project_release(record: ProjectReleaseRecord) -> ProjectRelease:
    return ProjectRelease(
        id=str(record.id),
        project_id=str(record.project_id),
        solution_revision_id=str(record.solution_revision_id),
        base_agent_version_id=str(record.base_agent_version_id),
        base_agent_version_hash=record.base_agent_version_hash,
        project_diff=record.project_diff,
        package_sha256=record.package_sha256,
        object_key=record.object_key,
        compiler_version=record.compiler_version,
        status=record.status,
        released_at=record.created_at,
    )


@app.post("/api/v2/agent-session-turn-streams")
async def stream_agent_session_turn(
    request: AgentSessionStreamRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> StreamingResponse:
    _require_role(principal, Role.BUSINESS_DESIGNER)

    async def events() -> AsyncIterator[str]:
        try:
            yield _sse_event(
                "session.status",
                {"stage": "routing", "label": "正在识别当前请求"},
            )
            payload: dict[str, object]
            if request.session_id is None:
                await _sync_capability_catalog(principal)
                path = "/internal/v2/agent-sessions"
                payload = {
                    "message": request.message,
                    "message_id": request.message_id,
                    "client_session_id": request.client_session_id,
                    "intent_hint": (
                        request.intent_hint.value if request.intent_hint is not None else None
                    ),
                }
            else:
                try:
                    session_id = UUID(request.session_id)
                except ValueError as exc:
                    raise HTTPException(
                        status_code=422, detail="session_id must be a UUID"
                    ) from exc
                path = f"/internal/v2/agent-sessions/{session_id}/turns"
                payload = {
                    "message": request.message,
                    "message_id": request.message_id,
                    "intent_hint": (
                        request.intent_hint.value if request.intent_hint is not None else None
                    ),
                }

            yield _sse_event(
                "session.status",
                {"stage": "processing", "label": "正在处理本轮对话"},
            )
            response = await _algorithm_request(
                principal=principal,
                method="POST",
                path=path,
                payload=payload,
            )
            view = AgentSessionView.model_validate(response)
            assistant = next(
                (message for message in reversed(view.messages) if message.role == "assistant"),
                None,
            )
            if assistant is not None:
                for chunk in _assistant_chunks(assistant.content):
                    yield _sse_event(
                        "assistant.delta",
                        {"message_id": assistant.id, "delta": chunk},
                    )
                    await asyncio.sleep(0)
            yield _sse_event(
                "session.completed",
                {"session": view.model_dump(mode="json")},
            )
        except asyncio.CancelledError:
            raise
        except HTTPException as exc:
            yield _sse_event("session.error", {"detail": str(exc.detail)})
        except Exception:
            yield _sse_event("session.error", {"detail": "流式规划服务暂时不可用"})

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )


@app.post(
    "/api/v4/agent-sessions/{session_id}/graph-patches",
    response_model=GraphCandidateView,
    status_code=201,
)
async def propose_graph_patch(
    session_id: UUID,
    request: ProposeGraphPatchRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> GraphCandidateView:
    if any(operation.op == "SET_STAGE_POLICY_OVERRIDE" for operation in request.operations):
        _require_permission(principal, Permission.STAGE_POLICY_OVERRIDE)
    return GraphCandidateView.model_validate(
        await _service_request(
            principal=principal,
            service="algorithm",
            method="POST",
            path=f"/internal/v4/agent-sessions/{session_id}/graph-patches",
            payload=request.model_dump(mode="json"),
        )
    )


@app.get(
    "/api/v4/agent-sessions/{session_id}/graph-candidate",
    response_model=GraphCandidateView,
)
async def get_graph_candidate(
    session_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> GraphCandidateView:
    return GraphCandidateView.model_validate(
        await _service_request(
            principal=principal,
            service="algorithm",
            method="GET",
            path=f"/internal/v4/agent-sessions/{session_id}/graph-candidate",
        )
    )


@app.post(
    "/api/v4/agent-sessions/{session_id}/graph-patches/{patch_id}/confirm",
    response_model=WorkflowDraftRevision,
)
async def confirm_graph_patch(
    session_id: UUID,
    patch_id: UUID,
    request: ConfirmGraphPatchRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> WorkflowDraftRevision:
    return WorkflowDraftRevision.model_validate(
        await _service_request(
            principal=principal,
            service="algorithm",
            method="POST",
            path=(f"/internal/v4/agent-sessions/{session_id}/graph-patches/{patch_id}/confirm"),
            payload=request.model_dump(mode="json"),
        )
    )


@app.post(
    "/api/v4/agent-sessions/{session_id}/graph-patches/{patch_id}/reject",
    response_model=GraphPatch,
)
async def reject_graph_patch(
    session_id: UUID,
    patch_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> GraphPatch:
    return GraphPatch.model_validate(
        await _service_request(
            principal=principal,
            service="algorithm",
            method="POST",
            path=(f"/internal/v4/agent-sessions/{session_id}/graph-patches/{patch_id}/reject"),
            payload={},
        )
    )


@app.post(
    "/api/v4/agent-sessions/{session_id}/revisions/revert",
    response_model=WorkflowDraftRevision,
)
async def revert_workflow_revision(
    session_id: UUID,
    request: RevertWorkflowRevisionRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> WorkflowDraftRevision:
    return WorkflowDraftRevision.model_validate(
        await _service_request(
            principal=principal,
            service="algorithm",
            method="POST",
            path=f"/internal/v4/agent-sessions/{session_id}/revisions/revert",
            payload=request.model_dump(mode="json"),
        )
    )


@app.post("/api/v2/agent-sessions/{session_id}/decisions", response_model=AgentSessionView)
async def decide_agent_session(
    session_id: UUID,
    request: AgentSessionDecisionRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> AgentSessionView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    raise HTTPException(
        status_code=410, detail="single-decision API retired; use V4 decision bundles"
    )


@app.post(
    "/api/v4/agent-sessions/{session_id}/decision-bundles/{bundle_id}/answers",
    response_model=AgentSessionView,
)
async def decide_agent_session_bundle(
    session_id: UUID,
    bundle_id: str,
    request: SubmitDecisionBundleRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> AgentSessionView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    response = await _algorithm_request(
        principal=principal,
        method="POST",
        path=f"/internal/v4/agent-sessions/{session_id}/decision-bundles/{bundle_id}/answers",
        payload=request.model_dump(mode="json"),
    )
    return AgentSessionView.model_validate(response)


@app.post(
    "/api/v2/agent-sessions/{session_id}/solution/confirm",
    response_model=AgentSessionView,
)
async def confirm_agent_solution(
    session_id: UUID,
    request: ConfirmAgentSolutionRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> AgentSessionView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    response = await _algorithm_request(
        principal=principal,
        method="POST",
        path=f"/internal/v2/agent-sessions/{session_id}/solution/confirm",
        payload=request.model_dump(mode="json"),
    )
    return AgentSessionView.model_validate(response)


@app.post(
    "/api/v2/workflow-drafts/{draft_id}/sandbox-runs",
    response_model=AgentSessionView,
)
async def run_workflow_draft_sandbox(
    draft_id: str,
    request: CreateWorkflowSandboxRunRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> AgentSessionView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    draft = WorkflowDraft.model_validate(
        await _algorithm_request(
            principal=principal,
            method="GET",
            path=f"/internal/v2/workflow-drafts/{draft_id}",
        )
    )
    agent_session = AgentSessionView.model_validate(
        await _algorithm_request(
            principal=principal,
            method="GET",
            path=f"/internal/v2/agent-sessions/{draft.session_id}",
        )
    )
    if agent_session.phase.value != "TESTING":
        raise HTTPException(
            status_code=409,
            detail="Workflow Draft must be complete before sandbox execution",
        )
    packages = (
        (
            await _executable_catalog_packages(principal=principal)
            if draft.graph.schema_version == "workflow.graph.v3"
            else await _resolve_capability_packages(
                principal=principal,
                references=draft.capability_refs,
            )
        )
        if request.mode == "referenced_capabilities"
        else []
    )
    run_payload = await _service_request(
        principal=principal,
        service="runtime",
        method="POST",
        path=f"/internal/v2/workflow-drafts/{draft_id}/sandbox-runs",
        payload=ExecuteWorkflowSandboxRequest(
            workspace_id=str(principal.workspace_id),
            draft=draft,
            packages=packages,
            actor_permissions=_principal_permission_values(principal),
            input=request.input,
            mode=request.mode,
        ).model_dump(mode="json"),
    )
    run = WorkflowSandboxRunView.model_validate(run_payload)
    response = await _algorithm_request(
        principal=principal,
        method="POST",
        path=f"/internal/v2/workflow-drafts/{draft_id}/sandbox-result",
        payload={"run": run.model_dump(mode="json")},
    )
    return AgentSessionView.model_validate(response)


@app.post("/api/v2/workflow-drafts/{draft_id}/releases", response_model=AgentSessionView)
async def release_workflow_draft(
    draft_id: str,
    request: CreateWorkflowReleaseRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> AgentSessionView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    draft = WorkflowDraft.model_validate(
        await _algorithm_request(
            principal=principal,
            method="GET",
            path=f"/internal/v2/workflow-drafts/{draft_id}",
        )
    )
    agent_session = AgentSessionView.model_validate(
        await _algorithm_request(
            principal=principal,
            method="GET",
            path=f"/internal/v2/agent-sessions/{draft.session_id}",
        )
    )
    if agent_session.phase.value != "READY_TO_RELEASE":
        raise HTTPException(
            status_code=409,
            detail="Workflow Draft must pass its current sandbox before release",
        )
    package_specs = await _resolve_capability_packages(
        principal=principal,
        references=draft.capability_refs,
    )
    package_lock = [
        CapabilityPackageLock(
            id=item.id,
            version=item.version,
            content_sha256=item.content_sha256,
        )
        for item in package_specs
    ]
    try:
        package = build_workflow_release_package(
            draft,
            version=request.version,
            package_lock=package_lock,
            packages=package_specs,
            actor_permissions=frozenset(role.value for role in principal.roles),
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    artifact_id = uuid4()
    object_key = (
        f"workflow-releases/{principal.workspace_id}/{draft.graph.id}/"
        f"{request.version}/{artifact_id}.zip"
    )
    async with database.session(workspace_id=principal.workspace_id) as session:
        existing = await session.scalar(
            select(WorkflowReleaseRecord).where(
                WorkflowReleaseRecord.workspace_id == principal.workspace_id,
                WorkflowReleaseRecord.graph_id == draft.graph.id,
                WorkflowReleaseRecord.version == request.version,
            )
        )
        if existing is not None:
            raise HTTPException(
                status_code=409,
                detail="Workflow release version already exists and is immutable",
            )
    await asyncio.to_thread(
        artifact_store.upload,
        object_key,
        io.BytesIO(package.content),
        content_type="application/zip",
    )
    try:
        async with database.session(workspace_id=principal.workspace_id) as session:
            session.add(
                Artifact(
                    id=artifact_id,
                    workspace_id=principal.workspace_id,
                    object_key=object_key,
                    filename=f"{draft.graph.id}-{request.version}.zip",
                    content_type="application/zip",
                    size_bytes=len(package.content),
                    sha256=package.package_sha256,
                    sensitivity="internal",
                    created_by=principal.user_id,
                )
            )
            release_record = WorkflowReleaseRecord(
                workspace_id=principal.workspace_id,
                session_id=draft.session_id,
                draft_id=draft.id,
                graph_id=draft.graph.id,
                version=request.version,
                graph=draft.graph.model_dump(mode="json"),
                capability_lock=[item.model_dump(mode="json") for item in draft.capability_refs],
                package_lock=[item.model_dump(mode="json") for item in package_lock],
                risk_decisions=[item.model_dump(mode="json") for item in draft.risk_decisions],
                graph_sha256=package.graph_sha256,
                package_sha256=package.package_sha256,
                object_key=object_key,
                status="PUBLISHED",
                published_by=principal.user_id,
            )
            session.add(release_record)
            await session.flush()
            release = WorkflowReleaseView(
                id=str(release_record.id),
                draft_id=draft.id,
                session_id=draft.session_id,
                workspace_id=str(principal.workspace_id),
                graph_id=draft.graph.id,
                version=request.version,
                graph_sha256=package.graph_sha256,
                package_sha256=package.package_sha256,
                object_key=object_key,
                capability_lock=draft.capability_refs,
                package_lock=package_lock,
                risk_decisions=draft.risk_decisions,
                published_at=release_record.created_at,
            )
    except Exception:
        await asyncio.to_thread(artifact_store.delete, object_key)
        raise
    response = await _algorithm_request(
        principal=principal,
        method="POST",
        path=f"/internal/v2/workflow-drafts/{draft_id}/release-result",
        payload={"release": release.model_dump(mode="json")},
    )
    return AgentSessionView.model_validate(response)


@app.post(
    "/api/v2/workflow-releases/{release_id}/runs",
    response_model=WorkflowRunView,
    status_code=202,
    deprecated=True,
)
async def run_workflow_release(
    release_id: UUID,
    request: CreateWorkflowRunRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> WorkflowRunView:
    raise HTTPException(
        status_code=410,
        detail="legacy workflow graph execution is gone; use the V4 run API",
    )


async def _start_workflow_run(
    *,
    release_id: UUID,
    request: CreateWorkflowRunRequest,
    principal: Principal,
    runtime_api_version: str,
) -> WorkflowRunView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    release, graph, packages = await _load_release_execution(
        principal=principal,
        release_id=release_id,
    )
    response = await _service_request(
        principal=principal,
        service="runtime",
        method="POST",
        path=f"/internal/{runtime_api_version}/workflow-releases/{release_id}/runs",
        business_task_id="workflow-run",
        payload=ExecuteWorkflowRunRequest(
            workspace_id=str(principal.workspace_id),
            release=release,
            graph=graph,
            packages=packages,
            actor_permissions=_principal_permission_values(principal),
            input=request.input,
            entrypoint_id=request.entrypoint_id,
        ).model_dump(mode="json"),
    )
    return WorkflowRunView.model_validate(response)


@app.get("/api/v2/runs/{run_id}", response_model=WorkflowRunView, deprecated=True)
async def get_workflow_run(
    run_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> WorkflowRunView:
    _require_role(principal, Role.BUSINESS_DESIGNER, Role.VIEWER)
    response = await _service_request(
        principal=principal,
        service="runtime",
        method="GET",
        path=f"/internal/v2/runs/{run_id}",
        business_task_id="workflow-run",
    )
    return WorkflowRunView.model_validate(response)


@app.post(
    "/api/v2/runs/{run_id}/resume",
    response_model=WorkflowRunView,
    deprecated=True,
)
async def resume_workflow_run(
    run_id: UUID,
    request: ResumeWorkflowRunRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> WorkflowRunView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    response = await _service_request(
        principal=principal,
        service="runtime",
        method="POST",
        path=f"/internal/v2/runs/{run_id}/resume",
        business_task_id="workflow-run",
        payload=request.model_dump(mode="json"),
    )
    run = WorkflowRunView.model_validate(response)
    await _record_run_feedback(
        principal=principal,
        run=run,
        outcome="human_intervention",
        feedback_id=f"human:{run.id}:{request.node_id}",
    )
    return run


@app.get("/api/v2/runs/{run_id}/events", deprecated=True)
async def stream_workflow_run_events(
    run_id: UUID,
    request: Request,
    principal: Annotated[Principal, Depends(authenticated_principal)],
    after_sequence: int = 0,
) -> StreamingResponse:
    _require_role(principal, Role.BUSINESS_DESIGNER, Role.VIEWER)

    async def stream() -> AsyncIterator[str]:
        cursor = max(after_sequence, 0)
        while not await request.is_disconnected():
            response = await _service_request(
                principal=principal,
                service="runtime",
                method="GET",
                path=(f"/internal/v2/runs/{run_id}/events?after_sequence={cursor}"),
                business_task_id="workflow-run",
            )
            batch = WorkflowRunEventsView.model_validate(response)
            for event in batch.events:
                yield (
                    f"id: {event.sequence}\n"
                    "event: workflow.run\n"
                    f"data: {json.dumps(event.model_dump(mode='json'), ensure_ascii=False)}\n\n"
                )
                cursor = event.sequence
            if batch.terminal:
                run = WorkflowRunView.model_validate(
                    await _service_request(
                        principal=principal,
                        service="runtime",
                        method="GET",
                        path=f"/internal/v2/runs/{run_id}",
                        business_task_id="workflow-run",
                    )
                )
                if run.status in {run.status.SUCCEEDED, run.status.FAILED}:
                    await _record_run_feedback(
                        principal=principal,
                        run=run,
                        outcome=(
                            "run_succeeded" if run.status is run.status.SUCCEEDED else "run_failed"
                        ),
                        feedback_id=f"run:{run.id}:{run.status.value}",
                    )
                yield "event: stream.completed\ndata: {}\n\n"
                return
            if not batch.events:
                yield ": keepalive\n\n"
            await asyncio.sleep(0.5)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post(
    "/api/v3/workflow-releases/{release_id}/runs",
    response_model=WorkflowRunView,
    status_code=202,
)
async def run_graph_release(
    release_id: UUID,
    request: CreateWorkflowRunRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> WorkflowRunView:
    return await _start_workflow_run(
        release_id=release_id,
        request=request,
        principal=principal,
        runtime_api_version="v3",
    )


@app.post(
    "/api/v4/workflow-releases/{release_id}/runs",
    response_model=WorkflowRunView,
    status_code=202,
)
async def run_v4_graph_release(
    release_id: UUID,
    request: CreateWorkflowRunRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> WorkflowRunView:
    return await _start_workflow_run(
        release_id=release_id,
        request=request,
        principal=principal,
        runtime_api_version="v3",
    )


@app.get("/api/v4/runs/{run_id}", response_model=WorkflowRunView)
@app.get("/api/v3/runs/{run_id}", response_model=WorkflowRunView, deprecated=True)
async def get_graph_run(
    run_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> WorkflowRunView:
    _require_role(principal, Role.BUSINESS_DESIGNER, Role.VIEWER)
    return WorkflowRunView.model_validate(
        await _service_request(
            principal=principal,
            service="runtime",
            method="GET",
            path=f"/internal/v3/runs/{run_id}",
            business_task_id="workflow-run",
        )
    )


@app.get("/api/v4/runs/{run_id}/graph", response_model=GraphTopologyView)
@app.get("/api/v3/runs/{run_id}/graph", response_model=GraphTopologyView, deprecated=True)
async def get_graph_run_topology(
    run_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> GraphTopologyView:
    _require_role(principal, Role.BUSINESS_DESIGNER, Role.VIEWER)
    return GraphTopologyView.model_validate(
        await _service_request(
            principal=principal,
            service="runtime",
            method="GET",
            path=f"/internal/v3/runs/{run_id}/graph",
            business_task_id="workflow-run",
        )
    )


@app.get("/api/v4/runs/{run_id}/snapshot", response_model=GraphRunSnapshotView)
@app.get("/api/v3/runs/{run_id}/snapshot", response_model=GraphRunSnapshotView, deprecated=True)
async def get_graph_run_snapshot(
    run_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> GraphRunSnapshotView:
    _require_role(principal, Role.BUSINESS_DESIGNER, Role.VIEWER)
    return GraphRunSnapshotView.model_validate(
        await _service_request(
            principal=principal,
            service="runtime",
            method="GET",
            path=f"/internal/v3/runs/{run_id}/snapshot",
            business_task_id="workflow-run",
        )
    )


@app.get("/api/v4/runs/{run_id}/checkpoints", response_model=GraphCheckpointListView)
@app.get(
    "/api/v3/runs/{run_id}/checkpoints",
    response_model=GraphCheckpointListView,
    deprecated=True,
)
async def get_graph_run_checkpoints(
    run_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> GraphCheckpointListView:
    _require_role(principal, Role.BUSINESS_DESIGNER, Role.VIEWER)
    return GraphCheckpointListView.model_validate(
        await _service_request(
            principal=principal,
            service="runtime",
            method="GET",
            path=f"/internal/v3/runs/{run_id}/checkpoints",
            business_task_id="workflow-run",
        )
    )


@app.get(
    "/api/v4/runs/{run_id}/checkpoints/{checkpoint_id}/state",
    response_model=GraphCheckpointStateView,
)
@app.get(
    "/api/v3/runs/{run_id}/checkpoints/{checkpoint_id}/state",
    response_model=GraphCheckpointStateView,
    deprecated=True,
)
async def get_graph_run_checkpoint_state(
    run_id: UUID,
    checkpoint_id: str,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> GraphCheckpointStateView:
    _require_role(principal, Role.BUSINESS_DESIGNER, Role.VIEWER)
    return GraphCheckpointStateView.model_validate(
        await _service_request(
            principal=principal,
            service="runtime",
            method="GET",
            path=f"/internal/v3/runs/{run_id}/checkpoints/{checkpoint_id}/state",
            business_task_id="workflow-run",
        )
    )


@app.post("/api/v4/runs/{run_id}/resume", response_model=WorkflowRunView)
@app.post("/api/v3/runs/{run_id}/resume", response_model=WorkflowRunView, deprecated=True)
async def resume_graph_runtime(
    run_id: UUID,
    request: ResumeGraphRunRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> WorkflowRunView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    return WorkflowRunView.model_validate(
        await _service_request(
            principal=principal,
            service="runtime",
            method="POST",
            path=f"/internal/v3/runs/{run_id}/resume",
            business_task_id="workflow-run",
            payload=request.model_dump(mode="json"),
        )
    )


@app.post("/api/v4/runs/{run_id}/cancel", response_model=WorkflowRunView)
@app.post("/api/v3/runs/{run_id}/cancel", response_model=WorkflowRunView, deprecated=True)
async def cancel_graph_runtime(
    run_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> WorkflowRunView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    return WorkflowRunView.model_validate(
        await _service_request(
            principal=principal,
            service="runtime",
            method="POST",
            path=f"/internal/v3/runs/{run_id}/cancel",
            business_task_id="workflow-run",
            payload={},
        )
    )


@app.get("/api/v4/human-tasks", response_model=HumanTaskListView)
@app.get("/api/v3/human-tasks", response_model=HumanTaskListView, deprecated=True)
async def list_human_tasks(
    principal: Annotated[Principal, Depends(authenticated_principal)],
    scope: str = "available",
) -> HumanTaskListView:
    _require_permission(principal, Permission.HUMAN_TASK_VIEW)
    if scope not in {"available", "mine", "all"}:
        raise HTTPException(
            status_code=422,
            detail="human task scope must be available, mine, or all",
        )
    return HumanTaskListView.model_validate(
        await _service_request(
            principal=principal,
            service="runtime",
            method="GET",
            path=f"/internal/v3/human-tasks?scope={scope}",
            business_task_id="human-task",
        )
    )


@app.get(
    "/api/v4/runs/{run_id}/stage-executions",
    response_model=StageExecutionListView,
)
@app.get(
    "/api/v3/runs/{run_id}/stage-executions",
    response_model=StageExecutionListView,
    deprecated=True,
)
async def get_stage_executions(
    run_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> StageExecutionListView:
    _require_permission(principal, Permission.HUMAN_TASK_VIEW)
    return StageExecutionListView.model_validate(
        await _service_request(
            principal=principal,
            service="runtime",
            method="GET",
            path=f"/internal/v3/runs/{run_id}/stage-executions",
            business_task_id="workflow-run",
        )
    )


@app.get("/api/v4/human-tasks/{task_id}", response_model=HumanTaskView)
@app.get("/api/v3/human-tasks/{task_id}", response_model=HumanTaskView, deprecated=True)
async def get_human_task(
    task_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> HumanTaskView:
    _require_permission(principal, Permission.HUMAN_TASK_VIEW)
    return HumanTaskView.model_validate(
        await _service_request(
            principal=principal,
            service="runtime",
            method="GET",
            path=f"/internal/v3/human-tasks/{task_id}",
            business_task_id="human-task",
        )
    )


@app.post("/api/v4/human-tasks/{task_id}/claim", response_model=HumanTaskView)
@app.post("/api/v3/human-tasks/{task_id}/claim", response_model=HumanTaskView, deprecated=True)
async def claim_human_task(
    task_id: UUID,
    request: ClaimHumanTaskRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> HumanTaskView:
    _require_permission(principal, Permission.HUMAN_TASK_CLAIM)
    return HumanTaskView.model_validate(
        await _service_request(
            principal=principal,
            service="runtime",
            method="POST",
            path=f"/internal/v3/human-tasks/{task_id}/claim",
            business_task_id="human-task",
            payload=request.model_dump(mode="json"),
        )
    )


@app.post("/api/v4/human-tasks/{task_id}/assign", response_model=HumanTaskView)
async def assign_human_task(
    task_id: UUID,
    request: AssignHumanTaskRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> HumanTaskView:
    _require_permission(principal, Permission.HUMAN_TASK_ASSIGN)
    return HumanTaskView.model_validate(
        await _service_request(
            principal=principal,
            service="runtime",
            method="POST",
            path=f"/internal/v4/human-tasks/{task_id}/assign",
            business_task_id="human-task",
            payload=request.model_dump(mode="json"),
        )
    )


@app.post("/api/v4/human-tasks/{task_id}/unassign", response_model=HumanTaskView)
async def unassign_human_task(
    task_id: UUID,
    request: UnassignHumanTaskRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> HumanTaskView:
    _require_permission(principal, Permission.HUMAN_TASK_ASSIGN)
    return HumanTaskView.model_validate(
        await _service_request(
            principal=principal,
            service="runtime",
            method="POST",
            path=f"/internal/v4/human-tasks/{task_id}/unassign",
            business_task_id="human-task",
            payload=request.model_dump(mode="json"),
        )
    )


@app.post("/api/v4/human-tasks/{task_id}/release", response_model=HumanTaskView)
@app.post("/api/v3/human-tasks/{task_id}/release", response_model=HumanTaskView, deprecated=True)
async def release_human_task(
    task_id: UUID,
    request: ReleaseHumanTaskRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> HumanTaskView:
    _require_permission(principal, Permission.HUMAN_TASK_CLAIM)
    return HumanTaskView.model_validate(
        await _service_request(
            principal=principal,
            service="runtime",
            method="POST",
            path=f"/internal/v3/human-tasks/{task_id}/release",
            business_task_id="human-task",
            payload=request.model_dump(mode="json"),
        )
    )


@app.post("/api/v4/human-tasks/{task_id}/submissions", response_model=HumanTaskView)
@app.post(
    "/api/v3/human-tasks/{task_id}/submissions",
    response_model=HumanTaskView,
    deprecated=True,
)
async def submit_human_task(
    task_id: UUID,
    request: HumanTaskSubmissionRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> HumanTaskView:
    _require_permission(principal, Permission.HUMAN_TASK_SUBMIT)
    return HumanTaskView.model_validate(
        await _service_request(
            principal=principal,
            service="runtime",
            method="POST",
            path=f"/internal/v3/human-tasks/{task_id}/submissions",
            business_task_id="human-task",
            payload=request.model_dump(mode="json"),
        )
    )


@app.get("/api/v4/runs/{run_id}/events")
@app.get("/api/v3/runs/{run_id}/events", deprecated=True)
async def stream_graph_run_events(
    run_id: UUID,
    request: Request,
    principal: Annotated[Principal, Depends(authenticated_principal)],
    after_sequence: int = 0,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
) -> StreamingResponse:
    _require_role(principal, Role.BUSINESS_DESIGNER, Role.VIEWER)

    async def stream() -> AsyncIterator[str]:
        try:
            header_cursor = int(last_event_id or 0)
        except ValueError:
            header_cursor = 0
        cursor = max(after_sequence, header_cursor, 0)
        while not await request.is_disconnected():
            batch = GraphRunEventsView.model_validate(
                await _service_request(
                    principal=principal,
                    service="runtime",
                    method="GET",
                    path=f"/internal/v3/runs/{run_id}/events?after_sequence={cursor}",
                    business_task_id="workflow-run",
                )
            )
            for event in batch.events:
                yield (
                    f"id: {event.sequence}\n"
                    "event: graph.run\n"
                    f"data: {json.dumps(event.model_dump(mode='json'), ensure_ascii=False)}\n\n"
                )
                cursor = event.sequence
            if batch.terminal:
                yield "event: stream.completed\ndata: {}\n\n"
                return
            if not batch.events:
                yield ": keepalive\n\n"
            await asyncio.sleep(0.25)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


async def _record_run_feedback(
    *,
    principal: Principal,
    run: WorkflowRunView,
    outcome: str,
    feedback_id: str,
) -> None:
    """Project immutable runtime facts back into algorithm ranking statistics."""
    async with database.session(workspace_id=principal.workspace_id) as session:
        release = await session.scalar(
            select(WorkflowReleaseRecord).where(
                WorkflowReleaseRecord.id == UUID(run.release_id),
                WorkflowReleaseRecord.workspace_id == principal.workspace_id,
            )
        )
        scenario_id = run.graph_id
        candidate_subject_ids: list[str] = []
        selected_subject_ids: list[str] = []
        session_id = "published-run"
        draft_id = run.graph_id
        if release is not None:
            selected_subject_ids = sorted(
                {
                    str(item["id"])
                    for item in release.capability_lock
                    if isinstance(item, dict) and item.get("id")
                }
            )
            candidate_subject_ids = selected_subject_ids
            session_id = release.session_id
            draft_id = release.draft_id
        else:
            agent_record = await session.scalar(
                select(AgentVersionRecord).where(
                    AgentVersionRecord.id == UUID(run.release_id),
                    AgentVersionRecord.workspace_id == principal.workspace_id,
                )
            )
            project_release = None
            if agent_record is None:
                project_release = await session.scalar(
                    select(ProjectReleaseRecord).where(
                        ProjectReleaseRecord.id == UUID(run.release_id),
                        ProjectReleaseRecord.workspace_id == principal.workspace_id,
                    )
                )
                if project_release is not None:
                    agent_record = await session.scalar(
                        select(AgentVersionRecord).where(
                            AgentVersionRecord.id == project_release.base_agent_version_id,
                            AgentVersionRecord.workspace_id == principal.workspace_id,
                        )
                    )
            if agent_record is None:
                return
            version = AgentVersion.model_validate(agent_record.manifest)
            draft_id, scenario_id = _agent_graph_context(version, run.graph_id)
            candidate_subject_ids = sorted(
                lock.subject_id for lock in version.dependency_locks if lock.kind == "capability"
            )
            selected_subject_ids = candidate_subject_ids
            session_id = version.approved_revision_id
            if project_release is not None:
                bindings = project_release.project_diff.get("capability_bindings")
                if isinstance(bindings, list):
                    candidate_subject_ids = sorted(
                        str(item["capability_id"])
                        for item in bindings
                        if isinstance(item, dict) and item.get("capability_id")
                    )
                    selected_subject_ids = sorted(
                        str(item["capability_id"])
                        for item in bindings
                        if isinstance(item, dict)
                        and item.get("capability_id")
                        and item.get("enabled") is True
                    )
        feedback = PlanningFeedback(
            id=feedback_id,
            workspace_id=str(principal.workspace_id),
            session_id=session_id,
            draft_id=draft_id,
            scenario_id=scenario_id,
            subject_ids=selected_subject_ids,
            candidate_subject_ids=candidate_subject_ids,
            selected_subject_ids=selected_subject_ids,
            outcome=outcome,
            latency_seconds=max(
                0.0,
                (run.updated_at - run.created_at).total_seconds(),
            ),
            detail={
                "run_id": run.id,
                "release_id": run.release_id,
                "status": run.status.value,
            },
            run_result={
                "run_id": run.id,
                "status": run.status.value,
                "error": run.error,
            },
        )
    await _algorithm_request(
        principal=principal,
        method="POST",
        path="/internal/v2/planning-feedback",
        payload=feedback.model_dump(mode="json"),
    )


def _agent_graph_context(version: AgentVersion, graph_id: str) -> tuple[str, str]:
    draft_id = next(
        (
            workflow_id
            for workflow_id, bound_graph_id in version.workflow_bindings.items()
            if bound_graph_id == graph_id
        ),
        graph_id,
    )
    scenario_id = next(
        (scenario.id for scenario in version.scenarios if draft_id in scenario.workflow_draft_ids),
        graph_id,
    )
    return draft_id, scenario_id


async def _load_release_execution(
    *,
    principal: Principal,
    release_id: UUID,
) -> tuple[WorkflowReleaseView, WorkflowGraph | WorkflowGraphV4, list[CapabilityPackageSpec]]:
    async with database.session(workspace_id=principal.workspace_id) as session:
        record = await session.scalar(
            select(WorkflowReleaseRecord).where(
                WorkflowReleaseRecord.id == release_id,
                WorkflowReleaseRecord.workspace_id == principal.workspace_id,
            )
        )
        if record is None:
            raise HTTPException(status_code=404, detail="workflow release not found")
        if record.status != "PUBLISHED":
            raise HTTPException(
                status_code=410, detail="workflow release is incompatible; recompile it"
            )
        graph = (
            WorkflowGraphV4.model_validate(record.graph)
            if record.graph.get("schema_version") == "workflow.graph.v4"
            else WorkflowGraph.model_validate(record.graph)
        )
        release = WorkflowReleaseView(
            id=str(record.id),
            draft_id=record.draft_id,
            session_id=record.session_id,
            workspace_id=str(record.workspace_id),
            graph_id=record.graph_id,
            version=record.version,
            status=record.status,
            graph_sha256=record.graph_sha256,
            package_sha256=record.package_sha256,
            object_key=record.object_key,
            capability_lock=record.capability_lock,
            package_lock=record.package_lock,
            risk_decisions=record.risk_decisions,
            published_at=record.created_at,
        )
        packages: list[CapabilityPackageSpec] = []
        for locked in release.package_lock:
            package_record = await session.scalar(
                select(CapabilityPackageRecord).where(
                    CapabilityPackageRecord.workspace_id == principal.workspace_id,
                    CapabilityPackageRecord.package_id == locked.id,
                    CapabilityPackageRecord.version == locked.version,
                )
            )
            if package_record is None:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        f"locked Capability Package is unavailable: {locked.id}@{locked.version}"
                    ),
                )
            package = CapabilityPackageSpec.model_validate(package_record.package)
            if package.content_sha256 != locked.content_sha256:
                raise HTTPException(
                    status_code=409,
                    detail=f"Capability Package hash mismatch: {locked.id}@{locked.version}",
                )
            packages.append(package)
        if graph.schema_version == "workflow.graph.v3" and any(
            node.kind.value == "business_stage" for node in graph.nodes
        ):
            records = list(
                (
                    await session.scalars(
                        select(CapabilityPackageRecord).where(
                            CapabilityPackageRecord.workspace_id == principal.workspace_id,
                            CapabilityPackageRecord.status.in_(["verified", "stable"]),
                        )
                    )
                ).all()
            )
            known = {(item.id, item.version) for item in packages}
            for package_record in records:
                package = CapabilityPackageSpec.model_validate(package_record.package)
                if (package.id, package.version) not in known:
                    packages.append(package)
                    known.add((package.id, package.version))
    if not release.package_lock and release.capability_lock:
        raise HTTPException(
            status_code=409,
            detail="workflow release has no immutable Capability Package lock",
        )
    return release, graph, packages


async def _resolve_capability_packages(
    *,
    principal: Principal,
    references: list[WorkflowNodeRef],
) -> list[CapabilityPackageSpec]:
    async with database.session(workspace_id=principal.workspace_id) as session:
        records = list(
            (
                await session.scalars(
                    select(CapabilityPackageRecord).where(
                        CapabilityPackageRecord.workspace_id == principal.workspace_id
                    )
                )
            ).all()
        )
    all_packages = [CapabilityPackageSpec.model_validate(item.package) for item in records]
    selected: dict[tuple[str, str], CapabilityPackageSpec] = {}
    for reference in references:
        matches = []
        for package in all_packages:
            capability = next(
                (
                    item
                    for item in package.capabilities
                    if item.id == reference.id and item.version == reference.version
                ),
                None,
            )
            skill = next(
                (
                    item
                    for item in package.skills
                    if item.id == reference.id and item.version == reference.version
                ),
                None,
            )
            if capability is None and skill is None:
                continue
            member_hash = capability.content_sha256 if capability is not None else None
            if reference.content_sha256 and member_hash != reference.content_sha256:
                continue
            matches.append(package)
        if len(matches) != 1:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"release reference {reference.id}@{reference.version} must resolve "
                    "to exactly one Capability Package"
                ),
            )
        package = matches[0]
        if package.status.value not in {"verified", "stable"}:
            raise HTTPException(
                status_code=409,
                detail=f"Capability Package {package.id}@{package.version} is not executable",
            )
        selected[(package.id, package.version)] = package
    return list(selected.values())


async def _executable_catalog_packages(
    *,
    principal: Principal,
) -> list[CapabilityPackageSpec]:
    async with database.session(workspace_id=principal.workspace_id) as session:
        records = list(
            (
                await session.scalars(
                    select(CapabilityPackageRecord).where(
                        CapabilityPackageRecord.workspace_id == principal.workspace_id,
                        CapabilityPackageRecord.status.in_(["verified", "stable"]),
                    )
                )
            ).all()
        )
    return [CapabilityPackageSpec.model_validate(item.package) for item in records]


def _require_role(principal: Principal, *roles: Role) -> None:
    try:
        principal.require_any_role(*roles)
    except AuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


def _require_permission(principal: Principal, permission: Permission) -> None:
    try:
        principal.require_permission(permission)
    except AuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


def _principal_permission_values(principal: Principal) -> list[str]:
    return sorted(
        {role.value for role in principal.roles}
        | {permission.value for permission in principal.permissions}
    )
