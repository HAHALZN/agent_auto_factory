from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Annotated, Any
from uuid import UUID, uuid4

import httpx
from agent_contracts import (
    AgentAssetIntelligenceReport,
    AgentDesignProposal,
    AgentSessionDecisionRequest,
    AgentSessionTurnRequest,
    AgentSessionView,
    AgentVersionDiff,
    AnalyzeAgentAssetsRequest,
    ConfirmAgentSolutionRequest,
    ConfirmGraphPatchRequest,
    CreateAgentDesignProposalRequest,
    CreateAgentSessionRequest,
    DiffAgentVersionsRequest,
    EvolutionProposal,
    GraphCandidateView,
    GraphPatch,
    GraphPatchOperation,
    InitializeGraphOperation,
    MatchProjectSolutionsRequest,
    PlanningFeedback,
    ProjectSolutionCandidates,
    ProposeEvolutionRequest,
    ProposeGraphPatchRequest,
    RecordWorkflowReleaseResultRequest,
    RecordWorkflowSandboxResultRequest,
    ReplanAgentDesignProposalRequest,
    RevertWorkflowRevisionRequest,
    SubmitDecisionBundleRequest,
    SyncCapabilityCatalogRequest,
    WorkflowDraft,
    WorkflowDraftRevision,
)
from algorithm_core.agent_design import AgentDesignOrchestrator
from algorithm_core.asset_intelligence import AgentAssetIntelligence
from algorithm_core.project_planning import ProjectSolutionOrchestrator
from algorithm_core.stage_planning import StageFirstPlanner, StageGraphCompiler
from algorithm_core.v2_conversation import (
    ConversationResponder,
    DeterministicConversationResponder,
)
from algorithm_core.v2_intent import (
    EmbeddingIntentRouter,
    IntentRouter,
    LayeredIntentRouter,
    SessionDefaultIntentRouter,
)
from algorithm_core.v2_orchestrator import AgentCreationOrchestrator
from algorithm_core.v2_planning import GraphPlanner
from fastapi import FastAPI, Header, HTTPException, Request, status
from fastapi.responses import JSONResponse
from model_gateway import ModelGateway, ModelProfile
from sqlalchemy import text
from workflow_core import GraphPatchConflict, GraphPatchInvalid, reverse_patch_operations

from algorithm_api.asset_repository import AgentAssetProjectionRepository
from algorithm_api.auth import (
    ServiceAuthenticationError,
    ServiceClaims,
    decode_business_token,
)
from algorithm_api.database import AlgorithmDatabase
from algorithm_api.embeddings import OpenAICompatibleEmbeddingProvider
from algorithm_api.settings import get_algorithm_settings
from algorithm_api.v2_catalog_repository import (
    CapabilityProjectionRepository,
    PostgresCapabilityCatalogProjection,
)
from algorithm_api.v2_extractor import StructuredRequirementExtractor
from algorithm_api.v2_feedback_repository import PlanningFeedbackRepository
from algorithm_api.v2_intent import (
    GatewayEmbeddingProvider,
    ModelConversationResponder,
    StructuredModelIntentRouter,
)
from algorithm_api.v2_repository import AgentSessionNotFound, AgentSessionRepository
from algorithm_api.v4_graph_repository import GraphRevisionRepository

settings = get_algorithm_settings()
database = AlgorithmDatabase(settings.algorithm_database_url)
embedding_provider = OpenAICompatibleEmbeddingProvider(
    base_url=settings.embedding_base_url,
    api_key=settings.embedding_api_key.get_secret_value(),
    model=settings.embedding_model,
    dimensions=settings.embedding_dimensions,
)
catalog = PostgresCapabilityCatalogProjection(
    database,
    embedding_provider=embedding_provider,
)
fallback_orchestrator = AgentCreationOrchestrator(GraphPlanner(catalog))
fallback_agent_design_orchestrator = AgentDesignOrchestrator(GraphPlanner(catalog))
asset_intelligence = AgentAssetIntelligence()
project_solution_orchestrator = ProjectSolutionOrchestrator()


async def _attach_initial_graph_candidate(
    *,
    session: object,
    view: AgentSessionView,
    message_id: str,
) -> AgentSessionView:
    if not view.requirement_context.active_facts().get("goal.business_outcome"):
        return view
    graph_repository = GraphRevisionRepository(session)  # type: ignore[arg-type]
    latest = await graph_repository.latest_revision(session_id=UUID(view.id))
    proposals = StageFirstPlanner().propose(view.requirement_context)
    goal = str(view.requirement_context.active_facts()["goal.business_outcome"].value)
    graph = StageGraphCompiler().compile(
        graph_id=goal,
        name=goal,
        requirement_revision=view.requirement_context.revision,
        proposals=proposals,
    )
    operations: list[GraphPatchOperation]
    if latest is None or latest.graph is None:
        operations = [InitializeGraphOperation(graph=graph)]
    else:
        pending = await graph_repository.pending_patch(session_id=UUID(view.id))
        effective = (
            (await graph_repository.candidate(session_id=UUID(view.id))).candidate_graph
            if pending is not None
            else latest.graph
        )
        try:
            operations = reverse_patch_operations(effective, graph)
        except GraphPatchInvalid as exc:
            if "already current" in str(exc):
                return view
            raise
    candidate = await graph_repository.propose(
        session_id=UUID(view.id),
        actor_id="chat-planner",
        message_id=message_id,
        operations=operations,
    )
    return view.model_copy(update={"graph_candidate": candidate})


async def _persist_confirmed_solution(
    *,
    session: object,
    repository: AgentSessionRepository,
    record: Any,
    current: AgentSessionView,
    view: AgentSessionView,
    workspace_id: str,
    actor_id: str,
) -> AgentSessionView:
    """Atomically finalize the initial solution, graph patch, draft, and feedback."""
    if current.graph_candidate is not None:
        pending = current.graph_candidate.pending_patch
        try:
            await GraphRevisionRepository(session).confirm(  # type: ignore[arg-type]
                session_id=UUID(current.id),
                patch_id=UUID(pending.id),
                base_revision=pending.base_revision,
                patch_sha256=pending.patch_sha256,
                actor_id=actor_id,
            )
        except (KeyError, GraphPatchConflict) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        view = view.model_copy(update={"graph_candidate": None})
    await repository.save(record, view)
    if view.draft is not None:
        await PlanningFeedbackRepository(session).record(  # type: ignore[arg-type]
            PlanningFeedback(
                id=f"plan:{view.draft.id}",
                workspace_id=workspace_id,
                session_id=view.id,
                draft_id=view.draft.id,
                subject_ids=[item.id for item in view.draft.capability_refs],
                outcome="plan_accepted",
            )
        )
    return view


class _SettingsSecretResolver:
    async def resolve(self, _: str) -> str:
        return settings.llm_api_key.get_secret_value()


def _model_is_configured() -> bool:
    return bool(
        settings.llm_base_url.strip()
        and settings.llm_model.strip()
        and settings.llm_api_key.get_secret_value().strip()
    )


def _embedding_is_configured() -> bool:
    return bool(
        settings.llm_base_url.strip()
        and settings.embedding_model.strip()
        and settings.llm_api_key.get_secret_value().strip()
    )


def _requirement_profile() -> ModelProfile:
    return ModelProfile(
        id="agent-creation-requirement-extractor",
        version="2.0.0",
        base_url=settings.llm_base_url,
        model=settings.llm_model,
        api_key_secret_ref="settings://llm-api-key",  # noqa: S106
        api_style="responses",
        timeout_seconds=settings.llm_timeout_seconds,
    )


def _embedding_profile() -> ModelProfile:
    return ModelProfile(
        id="agent-creation-intent-embedding",
        version="2.0.0",
        base_url=settings.llm_base_url,
        model=settings.embedding_model,
        api_key_secret_ref="settings://llm-api-key",  # noqa: S106
        timeout_seconds=settings.llm_timeout_seconds,
    )


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    async with AsyncExitStack() as stack:
        gateway: ModelGateway | None = None
        if _model_is_configured() or _embedding_is_configured():
            model_client = httpx.AsyncClient(
                base_url=settings.llm_base_url.rstrip("/"),
                timeout=settings.llm_timeout_seconds,
            )
            stack.push_async_callback(model_client.aclose)
            gateway = ModelGateway(_SettingsSecretResolver(), client=model_client)
        model_router: IntentRouter
        responder: ConversationResponder
        if gateway is not None and _model_is_configured():
            extractor = StructuredRequirementExtractor(gateway, _requirement_profile())
            model_router = StructuredModelIntentRouter(
                gateway,
                _requirement_profile(),
                fallback=SessionDefaultIntentRouter(),
            )
            responder = ModelConversationResponder(
                gateway,
                _requirement_profile(),
                fallback=DeterministicConversationResponder(),
            )
        else:
            extractor = None
            model_router = SessionDefaultIntentRouter()
            responder = DeterministicConversationResponder()
        semantic_router: IntentRouter = model_router
        if gateway is not None and _embedding_is_configured():
            semantic_router = EmbeddingIntentRouter(
                GatewayEmbeddingProvider(gateway, _embedding_profile()),
                fallback=model_router,
                minimum_score=settings.embedding_minimum_score,
                minimum_margin=settings.embedding_minimum_margin,
            )
        application.state.orchestrator = AgentCreationOrchestrator(
            GraphPlanner(catalog),
            extractor=extractor,
            intent_router=LayeredIntentRouter(semantic_router),
            conversation_responder=responder,
        )
        application.state.agent_design_orchestrator = AgentDesignOrchestrator(GraphPlanner(catalog))
        try:
            yield
        finally:
            await database.dispose()


app = FastAPI(
    title="Agent Auto Factory Algorithm Orchestrator",
    version="2.0.0",
    lifespan=lifespan,
)


@app.middleware("http")
async def agent_lifecycle_feature_gate(request: Request, call_next):  # type: ignore[no-untyped-def]
    lifecycle_prefixes = (
        "/internal/v2/agent-design-proposals",
        "/internal/v2/agent-assets",
        "/internal/v2/evolution-proposals",
        "/internal/v2/project-solution-proposals",
    )
    if not settings.agent_lifecycle_enabled and request.url.path.startswith(lifecycle_prefixes):
        return JSONResponse(status_code=404, content={"detail": "Agent lifecycle is disabled"})
    return await call_next(request)


@app.exception_handler(AgentSessionNotFound)
async def handle_agent_session_not_found(_: Request, exc: AgentSessionNotFound) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": f"agent session not found: {exc}"})


def authenticate(authorization: str | None) -> ServiceClaims:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="missing service bearer token")
    try:
        return decode_business_token(
            authorization.removeprefix("Bearer "),
            settings,
        )
    except ServiceAuthenticationError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


def require_scope(
    claims: ServiceClaims,
    *,
    workspace_id: str,
    request_id: str,
    business_task_id: str = "agent-session",
) -> None:
    if (
        claims.workspace_id != workspace_id
        or claims.business_task_id != business_task_id
        or claims.request_id != request_id
    ):
        raise HTTPException(status_code=403, detail="service token scope mismatch")


def _orchestrator() -> AgentCreationOrchestrator:
    return getattr(app.state, "orchestrator", fallback_orchestrator)


def _agent_design_orchestrator() -> AgentDesignOrchestrator:
    return getattr(
        app.state,
        "agent_design_orchestrator",
        fallback_agent_design_orchestrator,
    )


def _authorize(
    authorization: str | None,
    *,
    workspace_id: str,
    request_id: str,
    business_task_id: str = "agent-session",
) -> ServiceClaims:
    claims = authenticate(authorization)
    require_scope(
        claims,
        workspace_id=workspace_id,
        request_id=request_id,
        business_task_id=business_task_id,
    )
    return claims


@app.get("/internal/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "algorithm-orchestrator"}


@app.get("/internal/ready")
async def ready() -> dict[str, str]:
    try:
        async with database.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except Exception as exc:
        raise HTTPException(status_code=503, detail="algorithm database is not ready") from exc
    return {"status": "ready", "service": "algorithm-orchestrator"}


@app.put("/internal/v2/capability-catalog")
async def sync_capability_catalog(
    request: SyncCapabilityCatalogRequest,
    workspace_id: str,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, object]:
    _authorize(authorization, workspace_id=workspace_id, request_id=request_id)
    async with database.session() as session:
        count = await CapabilityProjectionRepository(
            session,
            embedding_provider=embedding_provider,
        ).replace_scope(
            workspace_id=workspace_id,
            packages=request.packages,
        )
    return {"status": "synchronized", "count": count}


@app.post(
    "/internal/v2/agent-design-proposals",
    response_model=AgentDesignProposal,
    status_code=status.HTTP_201_CREATED,
)
async def create_agent_design_proposal(
    request: CreateAgentDesignProposalRequest,
    workspace_id: str,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> AgentDesignProposal:
    claims = _authorize(
        authorization,
        workspace_id=workspace_id,
        request_id=request_id,
        business_task_id="agent-design",
    )
    permissions = frozenset(claims.permissions) & frozenset(
        request.permissions or claims.permissions
    )
    return await _agent_design_orchestrator().generate(
        proposal_id=request.proposal_id or f"proposal-{uuid4()}",
        workspace_id=workspace_id,
        context=request.context,
        permissions=permissions,
    )


@app.post(
    "/internal/v2/agent-design-proposals/{proposal_id}/replan",
    response_model=AgentDesignProposal,
)
async def replan_agent_design_proposal(
    proposal_id: str,
    request: ReplanAgentDesignProposalRequest,
    workspace_id: str,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> AgentDesignProposal:
    claims = _authorize(
        authorization,
        workspace_id=workspace_id,
        request_id=request_id,
        business_task_id="agent-design",
    )
    permissions = frozenset(claims.permissions) & frozenset(
        request.permissions or claims.permissions
    )
    return await _agent_design_orchestrator().generate(
        proposal_id=proposal_id,
        workspace_id=workspace_id,
        context=request.context,
        permissions=permissions,
    )


@app.post(
    "/internal/v2/agent-assets/analyze",
    response_model=AgentAssetIntelligenceReport,
)
async def analyze_agent_assets(
    request: AnalyzeAgentAssetsRequest,
    workspace_id: str,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> AgentAssetIntelligenceReport:
    _authorize(
        authorization,
        workspace_id=workspace_id,
        request_id=request_id,
        business_task_id="agent-assets",
    )
    async with database.session() as session:
        repository = AgentAssetProjectionRepository(session)
        cached = await repository.get(workspace_id=workspace_id, request=request)
        if cached is not None:
            return cached
        report = asset_intelligence.analyze(
            request.version,
            delivery_evidence=request.delivery_evidence,
            deprecated_capabilities=frozenset(request.deprecated_capabilities),
        )
        await repository.put(
            workspace_id=workspace_id,
            request=request,
            report=report,
        )
        return report


@app.post(
    "/internal/v2/agent-assets/diff",
    response_model=AgentVersionDiff,
)
async def diff_agent_versions(
    request: DiffAgentVersionsRequest,
    workspace_id: str,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> AgentVersionDiff:
    _authorize(
        authorization,
        workspace_id=workspace_id,
        request_id=request_id,
        business_task_id="agent-assets",
    )
    return asset_intelligence.diff(request.previous, request.current)


@app.post(
    "/internal/v2/evolution-proposals",
    response_model=EvolutionProposal | None,
)
async def propose_agent_evolution(
    request: ProposeEvolutionRequest,
    workspace_id: str,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> EvolutionProposal | None:
    _authorize(
        authorization,
        workspace_id=workspace_id,
        request_id=request_id,
        business_task_id="agent-assets",
    )
    proposal = asset_intelligence.propose_evolution(
        request.version,
        customization_id=request.customization_id,
        source_project_solution_versions=request.source_project_solution_versions,
        reuse_evidence=request.reuse_evidence,
    )
    if proposal is not None:
        async with database.session() as session:
            await AgentAssetProjectionRepository(session).save_evolution(
                workspace_id=workspace_id,
                proposal=proposal,
            )
    return proposal


@app.post(
    "/internal/v2/project-solution-proposals",
    response_model=ProjectSolutionCandidates,
)
async def propose_project_solutions(
    request: MatchProjectSolutionsRequest,
    workspace_id: str,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> ProjectSolutionCandidates:
    _authorize(
        authorization,
        workspace_id=workspace_id,
        request_id=request_id,
        business_task_id="project-solution",
    )
    return ProjectSolutionCandidates(
        proposals=project_solution_orchestrator.propose(
            proposal_id=request.proposal_id,
            project_id=request.project_id,
            workspace_id=workspace_id,
            requirements=request.requirements,
            candidate_versions=request.candidate_versions,
            limit=request.limit,
        )
    )


@app.post(
    "/internal/v2/agent-sessions",
    response_model=AgentSessionView,
    status_code=status.HTTP_201_CREATED,
)
async def create_agent_session(
    request: CreateAgentSessionRequest,
    workspace_id: str,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> AgentSessionView:
    claims = _authorize(authorization, workspace_id=workspace_id, request_id=request_id)
    owner_subject = claims.actor_subject or claims.sub
    async with database.session() as session:
        repository = AgentSessionRepository(session)
        existing = await repository.find_by_client_session(
            workspace_id=workspace_id,
            owner_subject=owner_subject,
            client_session_id=request.client_session_id,
        )
        if existing is not None:
            return repository.view(existing)
    session_id = uuid4()
    view = await _orchestrator().create(
        session_id=str(session_id),
        workspace_id=workspace_id,
        message=request.message,
        message_id=request.message_id or request_id,
        permissions=frozenset(claims.permissions),
        intent_hint=request.intent_hint,
    )
    async with database.session() as session:
        repository = AgentSessionRepository(session)
        existing = await repository.find_by_client_session(
            workspace_id=workspace_id,
            owner_subject=owner_subject,
            client_session_id=request.client_session_id,
        )
        if existing is not None:
            return repository.view(existing)
        record = await repository.create(
            view,
            owner_subject=owner_subject,
            client_session_id=request.client_session_id,
        )
        view = await _attach_initial_graph_candidate(
            session=session,
            view=view,
            message_id=request.message_id or request_id,
        )
        await repository.save(record, view)
    return view


@app.get("/internal/v2/agent-sessions/{session_id}", response_model=AgentSessionView)
async def get_agent_session(
    session_id: UUID,
    workspace_id: str,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> AgentSessionView:
    claims = _authorize(authorization, workspace_id=workspace_id, request_id=request_id)
    async with database.session() as session:
        record = await AgentSessionRepository(session).require(
            session_id,
            workspace_id=workspace_id,
            owner_subject=claims.actor_subject or claims.sub,
        )
        return AgentSessionRepository.view(record)


@app.post("/internal/v2/agent-sessions/{session_id}/turns", response_model=AgentSessionView)
async def create_agent_session_turn(
    session_id: UUID,
    request: AgentSessionTurnRequest,
    workspace_id: str,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> AgentSessionView:
    claims = _authorize(authorization, workspace_id=workspace_id, request_id=request_id)
    async with database.session() as session:
        repository = AgentSessionRepository(session)
        record = await repository.require(
            session_id,
            workspace_id=workspace_id,
            owner_subject=claims.actor_subject or claims.sub,
            for_update=True,
        )
        if request.message_id and any(
            message.id == request.message_id for message in repository.view(record).messages
        ):
            return repository.view(record)
        previous_view = repository.view(record)
        view = await _orchestrator().turn(
            previous_view,
            message=request.message,
            message_id=request.message_id or request_id,
            permissions=frozenset(claims.permissions),
            intent_hint=request.intent_hint,
        )
        if view.last_intent is not None and view.last_intent.type.value == "confirm_plan":
            return await _persist_confirmed_solution(
                session=session,
                repository=repository,
                record=record,
                current=previous_view,
                view=view,
                workspace_id=workspace_id,
                actor_id=claims.actor_subject or claims.sub,
            )
        elif view.requirement_context.revision != previous_view.requirement_context.revision:
            view = await _attach_initial_graph_candidate(
                session=session,
                view=view,
                message_id=request.message_id or request_id,
            )
        await repository.save(record, view)
        return view


@app.post(
    "/internal/v2/agent-sessions/{session_id}/decisions",
    response_model=AgentSessionView,
)
async def decide_agent_session(
    session_id: UUID,
    request: AgentSessionDecisionRequest,
    workspace_id: str,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> AgentSessionView:
    raise HTTPException(
        status_code=410, detail="single-decision API retired; use V4 decision bundles"
    )


@app.post(
    "/internal/v4/agent-sessions/{session_id}/decision-bundles/{bundle_id}/answers",
    response_model=AgentSessionView,
)
async def decide_agent_session_bundle(
    session_id: UUID,
    bundle_id: str,
    request: SubmitDecisionBundleRequest,
    workspace_id: str,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> AgentSessionView:
    claims = _authorize(authorization, workspace_id=workspace_id, request_id=request_id)
    async with database.session() as session:
        repository = AgentSessionRepository(session)
        record = await repository.require(
            session_id,
            workspace_id=workspace_id,
            owner_subject=claims.actor_subject or claims.sub,
            for_update=True,
        )
        try:
            current = repository.view(record)
            if current.decision_bundle is not None and current.decision_bundle.id != bundle_id:
                raise ValueError("decision bundle is stale")
            view = await _orchestrator().decide_bundle(
                current,
                request,
                message_id=request_id,
                permissions=frozenset(claims.permissions),
            )
        except ValueError as exc:
            status_code = (
                422
                if "invalid selection" in str(exc)
                or "outside the allowed" in str(exc)
                or "custom decision" in str(exc)
                else 409
            )
            raise HTTPException(status_code=status_code, detail=str(exc)) from exc
        if view.requirement_context.revision != current.requirement_context.revision:
            view = await _attach_initial_graph_candidate(
                session=session,
                view=view,
                message_id=request_id,
            )
        await repository.save(record, view)
        return view


@app.post(
    "/internal/v2/agent-sessions/{session_id}/solution/confirm",
    response_model=AgentSessionView,
)
async def confirm_agent_solution(
    session_id: UUID,
    request: ConfirmAgentSolutionRequest,
    workspace_id: str,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> AgentSessionView:
    claims = _authorize(authorization, workspace_id=workspace_id, request_id=request_id)
    async with database.session() as session:
        repository = AgentSessionRepository(session)
        record = await repository.require(
            session_id,
            workspace_id=workspace_id,
            owner_subject=claims.actor_subject or claims.sub,
            for_update=True,
        )
        current = repository.view(record)
        try:
            view = await _orchestrator().confirm_solution(
                current,
                solution_id=request.solution_id,
                requirement_revision=request.requirement_revision,
                permissions=frozenset(claims.permissions),
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return await _persist_confirmed_solution(
            session=session,
            repository=repository,
            record=record,
            current=current,
            view=view,
            workspace_id=workspace_id,
            actor_id=claims.actor_subject or claims.sub,
        )


@app.get("/internal/v2/workflow-drafts/{draft_id}", response_model=WorkflowDraft)
async def get_workflow_draft(
    draft_id: str,
    workspace_id: str,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> WorkflowDraft:
    claims = _authorize(authorization, workspace_id=workspace_id, request_id=request_id)
    async with database.session() as session:
        _, draft = await AgentSessionRepository(session).require_by_draft(
            draft_id,
            workspace_id=workspace_id,
            owner_subject=claims.actor_subject or claims.sub,
        )
        return draft


@app.post(
    "/internal/v4/agent-sessions/{session_id}/graph-patches",
    response_model=GraphCandidateView,
    status_code=201,
)
async def propose_graph_patch(
    session_id: UUID,
    request: ProposeGraphPatchRequest,
    workspace_id: str,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> GraphCandidateView:
    claims = _authorize(authorization, workspace_id=workspace_id, request_id=request_id)
    if any(operation.op == "SET_STAGE_POLICY_OVERRIDE" for operation in request.operations):
        if "stage_policy.override" not in claims.permissions:
            raise HTTPException(status_code=403, detail="PlatformAdmin is required")
    async with database.session() as session:
        await AgentSessionRepository(session).require(
            session_id,
            workspace_id=workspace_id,
            owner_subject=claims.actor_subject or claims.sub,
            for_update=True,
        )
        try:
            return await GraphRevisionRepository(session).propose(
                session_id=session_id,
                actor_id=claims.actor_subject or claims.sub,
                message_id=request.message_id,
                operations=request.operations,
            )
        except GraphPatchInvalid as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get(
    "/internal/v4/agent-sessions/{session_id}/graph-candidate",
    response_model=GraphCandidateView,
)
async def get_graph_candidate(
    session_id: UUID,
    workspace_id: str,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> GraphCandidateView:
    claims = _authorize(authorization, workspace_id=workspace_id, request_id=request_id)
    async with database.session() as session:
        await AgentSessionRepository(session).require(
            session_id,
            workspace_id=workspace_id,
            owner_subject=claims.actor_subject or claims.sub,
        )
        try:
            return await GraphRevisionRepository(session).candidate(session_id=session_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post(
    "/internal/v4/agent-sessions/{session_id}/graph-patches/{patch_id}/confirm",
    response_model=WorkflowDraftRevision,
)
async def confirm_graph_patch(
    session_id: UUID,
    patch_id: UUID,
    request: ConfirmGraphPatchRequest,
    workspace_id: str,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> WorkflowDraftRevision:
    claims = _authorize(authorization, workspace_id=workspace_id, request_id=request_id)
    async with database.session() as session:
        session_repository = AgentSessionRepository(session)
        session_record = await session_repository.require(
            session_id,
            workspace_id=workspace_id,
            owner_subject=claims.actor_subject or claims.sub,
            for_update=True,
        )
        try:
            revision = await GraphRevisionRepository(session).confirm(
                session_id=session_id,
                patch_id=patch_id,
                base_revision=request.base_revision,
                patch_sha256=request.patch_sha256,
                actor_id=claims.actor_subject or claims.sub,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except GraphPatchConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        state = dict(session_record.state)
        state["sandbox_run"] = None
        state["release"] = None
        state["graph_candidate"] = None
        session_record.state = state
        session_record.version += 1
        return revision


@app.post(
    "/internal/v4/agent-sessions/{session_id}/graph-patches/{patch_id}/reject",
    response_model=GraphPatch,
)
async def reject_graph_patch(
    session_id: UUID,
    patch_id: UUID,
    workspace_id: str,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> GraphPatch:
    claims = _authorize(authorization, workspace_id=workspace_id, request_id=request_id)
    async with database.session() as session:
        await AgentSessionRepository(session).require(
            session_id,
            workspace_id=workspace_id,
            owner_subject=claims.actor_subject or claims.sub,
            for_update=True,
        )
        try:
            return await GraphRevisionRepository(session).reject(
                session_id=session_id, patch_id=patch_id
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except GraphPatchConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post(
    "/internal/v4/agent-sessions/{session_id}/revisions/revert",
    response_model=WorkflowDraftRevision,
)
async def revert_workflow_revision(
    session_id: UUID,
    request: RevertWorkflowRevisionRequest,
    workspace_id: str,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> WorkflowDraftRevision:
    claims = _authorize(authorization, workspace_id=workspace_id, request_id=request_id)
    async with database.session() as session:
        record = await AgentSessionRepository(session).require(
            session_id,
            workspace_id=workspace_id,
            owner_subject=claims.actor_subject or claims.sub,
            for_update=True,
        )
        try:
            revision = await GraphRevisionRepository(session).revert(
                session_id=session_id,
                target_revision=request.revision,
                actor_id=claims.actor_subject or claims.sub,
                message_id=request_id,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (GraphPatchConflict, GraphPatchInvalid) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        state = dict(record.state)
        state.update({"sandbox_run": None, "release": None, "graph_candidate": None})
        record.state = state
        record.version += 1
        return revision


@app.post("/internal/v2/planning-feedback", status_code=204)
async def record_planning_feedback(
    feedback: PlanningFeedback,
    workspace_id: str,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> None:
    _authorize(authorization, workspace_id=workspace_id, request_id=request_id)
    if feedback.workspace_id != workspace_id:
        raise HTTPException(status_code=403, detail="feedback workspace scope mismatch")
    async with database.session() as session:
        await PlanningFeedbackRepository(session).record(feedback)


@app.post(
    "/internal/v2/workflow-drafts/{draft_id}/sandbox-result",
    response_model=AgentSessionView,
)
async def record_workflow_sandbox_result(
    draft_id: str,
    request: RecordWorkflowSandboxResultRequest,
    workspace_id: str,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> AgentSessionView:
    claims = _authorize(authorization, workspace_id=workspace_id, request_id=request_id)
    async with database.session() as session:
        repository = AgentSessionRepository(session)
        record, _ = await repository.require_by_draft(
            draft_id,
            workspace_id=workspace_id,
            owner_subject=claims.actor_subject or claims.sub,
            for_update=True,
        )
        try:
            view = _orchestrator().record_sandbox_result(repository.view(record), request.run)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        await repository.save(record, view)
        await PlanningFeedbackRepository(session).record(
            PlanningFeedback(
                id=f"sandbox:{request.run.id}",
                workspace_id=workspace_id,
                session_id=view.id,
                draft_id=draft_id,
                subject_ids=[
                    node.capability_id
                    for node in request.run.node_runs
                    if node.capability_id is not None
                ],
                outcome=(
                    "sandbox_succeeded" if request.run.status == "SUCCEEDED" else "sandbox_failed"
                ),
                detail={"mode": request.run.mode},
            )
        )
        return view


@app.post(
    "/internal/v2/workflow-drafts/{draft_id}/release-result",
    response_model=AgentSessionView,
)
async def record_workflow_release_result(
    draft_id: str,
    request: RecordWorkflowReleaseResultRequest,
    workspace_id: str,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> AgentSessionView:
    claims = _authorize(authorization, workspace_id=workspace_id, request_id=request_id)
    async with database.session() as session:
        repository = AgentSessionRepository(session)
        record, _ = await repository.require_by_draft(
            draft_id,
            workspace_id=workspace_id,
            owner_subject=claims.actor_subject or claims.sub,
            for_update=True,
        )
        try:
            view = _orchestrator().record_release(repository.view(record), request.release)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        await repository.save(record, view)
        return view
