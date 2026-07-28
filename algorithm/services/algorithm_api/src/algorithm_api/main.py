from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from datetime import UTC, datetime
from time import monotonic
from typing import Annotated, Literal
from uuid import UUID, uuid4

import httpx
from agent_contracts import (
    AlgorithmTaskSignal,
    AlgorithmTaskView,
    CancelAlgorithmTaskRequest,
    ConversationRouteRequest,
    ConversationRouteResponse,
    ConversationStreamDisplay,
    ConversationStreamEvent,
    ModelRuntimeStatus,
    SubmitAlgorithmTaskRequest,
    SubmitAlgorithmTaskResponse,
)
from algorithm_core import (
    CapabilityCatalog,
    RequirementAgentUnavailable,
    RequirementUnderstandingAgent,
)
from builtin_capabilities.catalog import builtin_manifests
from fastapi import FastAPI, Header, HTTPException, Request, status
from fastapi.responses import JSONResponse, StreamingResponse
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from model_gateway import ModelGateway, ModelProfile
from redis.asyncio import Redis
from sqlalchemy import text

from algorithm_api.auth import (
    ServiceAuthenticationError,
    ServiceClaims,
    decode_business_token,
)
from algorithm_api.database import AlgorithmDatabase
from algorithm_api.errors import AlgorithmTaskConflict, AlgorithmTaskNotFound
from algorithm_api.outbox import AlgorithmOutboxDispatcher
from algorithm_api.repository import (
    AlgorithmTaskRepository,
    algorithm_task_view,
    submission_response,
)
from algorithm_api.settings import get_algorithm_settings

settings = get_algorithm_settings()
database = AlgorithmDatabase(settings.algorithm_database_url)
redis = Redis.from_url(settings.algorithm_redis_url, decode_responses=True)
outbox_dispatcher = AlgorithmOutboxDispatcher(
    database=database,
    redis=redis,
    settings=settings,
)
capability_catalog = CapabilityCatalog(builtin_manifests())


class _SettingsSecretResolver:
    async def resolve(self, _: str) -> str:
        return settings.llm_api_key.get_secret_value()


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    async with AsyncExitStack() as stack:
        checkpointer = await stack.enter_async_context(
            AsyncPostgresSaver.from_conn_string(settings.requirement_agent_checkpoint_url)
        )
        await checkpointer.setup()
        if _model_is_configured():
            model_client = httpx.AsyncClient(
                base_url=settings.llm_base_url.rstrip("/"),
                timeout=settings.llm_timeout_seconds,
            )
            stack.push_async_callback(model_client.aclose)
            application.state.requirement_agent = RequirementUnderstandingAgent(
                gateway=ModelGateway(_SettingsSecretResolver(), client=model_client),
                profile=_requirement_profile(),
                checkpointer=checkpointer,
            )
        else:
            application.state.requirement_agent = None

        stop = asyncio.Event()
        dispatcher_task = asyncio.create_task(
            outbox_dispatcher.run(stop),
            name="algorithm-outbox-dispatcher",
        )
        try:
            yield
        finally:
            stop.set()
            dispatcher_task.cancel()
            with suppress(asyncio.CancelledError):
                await dispatcher_task
            await redis.aclose()
            await database.dispose()


app = FastAPI(
    title="Agent Auto Factory Algorithm API",
    version="1.0.0",
    lifespan=lifespan,
)


@app.exception_handler(AlgorithmTaskNotFound)
async def handle_not_found(_: Request, exc: AlgorithmTaskNotFound) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(AlgorithmTaskConflict)
async def handle_conflict(_: Request, exc: AlgorithmTaskConflict) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": str(exc)})


def authenticate(
    authorization: str | None,
) -> ServiceClaims:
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
    business_task_id: str,
    request_id: str,
) -> None:
    if (
        claims.workspace_id != workspace_id
        or claims.business_task_id != business_task_id
        or claims.request_id != request_id
    ):
        raise HTTPException(status_code=403, detail="service token scope mismatch")


@app.get("/internal/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "algorithm-api"}


@app.get("/internal/ready")
async def ready() -> dict[str, str]:
    try:
        async with database.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
        if not await redis.ping():
            raise RuntimeError("algorithm Redis ping failed")
    except Exception as exc:
        raise HTTPException(status_code=503, detail="algorithm dependencies are not ready") from exc
    return {"status": "ready", "service": "algorithm-api"}


@app.get("/internal/v1/capabilities")
async def list_capabilities(
    workspace_id: str,
    query: str = "",
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, object]:
    claims = authenticate(authorization)
    if claims.workspace_id != workspace_id:
        raise HTTPException(status_code=403, detail="service token workspace mismatch")
    capabilities = capability_catalog.retrieve(
        query=query,
        workspace_id=workspace_id,
    )
    return {"capabilities": [item.model_dump(mode="json") for item in capabilities]}


@app.get("/internal/v1/model-status", response_model=ModelRuntimeStatus)
async def get_model_status(
    workspace_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> ModelRuntimeStatus:
    claims = authenticate(authorization)
    if claims.workspace_id != workspace_id:
        raise HTTPException(status_code=403, detail="service token workspace mismatch")
    configured = _model_is_configured()
    return ModelRuntimeStatus(
        configured=configured,
        mode="llm" if configured else "deterministic",
        model=settings.llm_model if configured else None,
    )


@app.post("/internal/v1/requirement-agent/turn", response_model=ConversationRouteResponse)
async def requirement_agent_turn(
    request: ConversationRouteRequest,
    workspace_id: str,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> ConversationRouteResponse:
    claims = authenticate(authorization)
    require_scope(
        claims,
        workspace_id=workspace_id,
        business_task_id="requirement-agent",
        request_id=request_id,
    )
    return await _requirement_agent_response(
        request=request,
        workspace_id=workspace_id,
        subject=claims.sub,
    )


@app.post("/internal/v1/requirement-agent/turn/stream", response_class=StreamingResponse)
async def requirement_agent_turn_stream(
    request: ConversationRouteRequest,
    workspace_id: str,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> StreamingResponse:
    claims = authenticate(authorization)
    require_scope(
        claims,
        workspace_id=workspace_id,
        business_task_id="requirement-agent",
        request_id=request_id,
    )
    return StreamingResponse(
        _requirement_agent_event_stream(
            request=request,
            workspace_id=workspace_id,
            subject=claims.sub,
            correlation_id=request_id,
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


async def _requirement_agent_response(
    *,
    request: ConversationRouteRequest,
    workspace_id: str,
    subject: str,
) -> ConversationRouteResponse:
    if not _model_is_configured():
        raise HTTPException(status_code=503, detail="需求理解 Agent 不可用，请配置模型服务")
    thread_id = (
        f"design-session:{request.build_id}"
        if request.build_id
        else f"requirement-session:{workspace_id}:{subject}:{request.client_session_id}"
    )
    shared_agent = getattr(app.state, "requirement_agent", None)
    if shared_agent is not None:
        try:
            return await shared_agent.turn(
                request,
                capabilities=capability_catalog.retrieve(query="", workspace_id=workspace_id),
                thread_id=thread_id,
            )
        except RequirementAgentUnavailable as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    # This fallback supports direct unit invocation before the FastAPI lifespan has started.
    try:
        async with AsyncPostgresSaver.from_conn_string(
            settings.requirement_agent_checkpoint_url
        ) as checkpointer:
            agent = RequirementUnderstandingAgent(
                gateway=ModelGateway(_SettingsSecretResolver()),
                profile=_requirement_profile(),
                checkpointer=checkpointer,
            )
            return await agent.turn(
                request,
                capabilities=capability_catalog.retrieve(query="", workspace_id=workspace_id),
                thread_id=thread_id,
            )
    except RequirementAgentUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


async def _requirement_agent_event_stream(
    *,
    request: ConversationRouteRequest,
    workspace_id: str,
    subject: str,
    correlation_id: str,
) -> AsyncIterator[str]:
    sequence = 0

    def next_event(
        event_type: Literal[
            "assistant.delta",
            "assistant.completed",
            "task.lifecycle",
            "workflow.step",
            "artifact.available",
            "operation.error",
        ],
        *,
        title: str,
        summary: str | None = None,
        payload: dict[str, object] | None = None,
    ) -> str:
        nonlocal sequence
        sequence += 1
        event = ConversationStreamEvent(
            event_id=str(uuid4()),
            seq=sequence,
            event_type=event_type,
            occurred_at=datetime.now(UTC),
            correlation_id=correlation_id,
            display=ConversationStreamDisplay(title=title, summary=summary),
            payload=payload or {},
        )
        return _sse_event(event)

    yield next_event("task.lifecycle", title="正在理解业务需求", summary="正在校验需求与可用能力。")
    started = monotonic()
    response_task = asyncio.create_task(
        _requirement_agent_response(
            request=request,
            workspace_id=workspace_id,
            subject=subject,
        )
    )
    try:
        while not response_task.done():
            done, _ = await asyncio.wait({response_task}, timeout=2.0)
            if not done:
                elapsed_seconds = int(monotonic() - started)
                yield next_event(
                    "task.lifecycle",
                    title="正在理解业务需求",
                    summary=f"正在生成结构化需求（已等待 {elapsed_seconds} 秒）。",
                    payload={"stage": "requirement_understanding", "elapsed_seconds": elapsed_seconds},
                )
        response = response_task.result()
    except HTTPException as exc:
        yield next_event(
            "operation.error",
            title="需求理解暂不可用",
            summary=str(exc.detail),
        )
        return
    finally:
        if not response_task.done():
            response_task.cancel()
            with suppress(asyncio.CancelledError):
                await response_task

    # Requirement understanding already made the single authoritative model call.
    # Do not make a second request merely to rephrase it for streaming: that doubled
    # latency and could cause the displayed reply to differ from the verified result.
    yield next_event(
        "assistant.completed",
        title="平台助手",
        summary="已完成需求理解。",
        payload={
            "response": response.model_dump(mode="json"),
            "timing": {"requirement_understanding_ms": round((monotonic() - started) * 1000)},
        },
    )


def _requirement_profile() -> ModelProfile:
    return ModelProfile(
        id="requirement-understanding-agent",
        version="1.0.0",
        base_url=settings.llm_base_url,
        model=settings.llm_model,
        api_key_secret_ref="settings://llm-api-key",  # noqa: S106 - secret reference
        api_style="responses",
        timeout_seconds=settings.llm_timeout_seconds,
    )


def _model_is_configured() -> bool:
    return bool(
        settings.llm_base_url.strip()
        and settings.llm_model.strip()
        and settings.llm_api_key.get_secret_value().strip()
    )


def _sse_event(event: ConversationStreamEvent) -> str:
    return f"id: {event.seq}\nevent: conversation.event\ndata: {event.model_dump_json()}\n\n"


@app.post(
    "/internal/v1/algorithm-tasks",
    response_model=SubmitAlgorithmTaskResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def submit_algorithm_task(
    request: SubmitAlgorithmTaskRequest,
    authorization: Annotated[str | None, Header()] = None,
) -> SubmitAlgorithmTaskResponse:
    claims = authenticate(authorization)
    require_scope(
        claims,
        workspace_id=request.workspace_id,
        business_task_id=request.business_task_id,
        request_id=request.request_id,
    )
    async with database.session() as session:
        task, _ = await AlgorithmTaskRepository(session).submit(request)
        await session.flush()
        return submission_response(task)


@app.get(
    "/internal/v1/algorithm-tasks/{algorithm_task_id}",
    response_model=AlgorithmTaskView,
)
async def get_algorithm_task(
    algorithm_task_id: UUID,
    authorization: Annotated[str | None, Header()] = None,
) -> AlgorithmTaskView:
    claims = authenticate(authorization)
    async with database.session() as session:
        task = await AlgorithmTaskRepository(session).require(algorithm_task_id)
        require_scope(
            claims,
            workspace_id=task.workspace_id,
            business_task_id=task.business_task_id,
            request_id=task.request_id,
        )
        return algorithm_task_view(task)


@app.post(
    "/internal/v1/algorithm-tasks/{algorithm_task_id}/cancel",
    response_model=AlgorithmTaskView,
    status_code=status.HTTP_202_ACCEPTED,
)
async def cancel_algorithm_task(
    algorithm_task_id: UUID,
    request: CancelAlgorithmTaskRequest,
    authorization: Annotated[str | None, Header()] = None,
) -> AlgorithmTaskView:
    claims = authenticate(authorization)
    async with database.session() as session:
        repository = AlgorithmTaskRepository(session)
        task = await repository.require(algorithm_task_id, for_update=True)
        require_scope(
            claims,
            workspace_id=task.workspace_id,
            business_task_id=task.business_task_id,
            request_id=request.request_id,
        )
        await repository.cancel(task, request)
        await session.flush()
        return algorithm_task_view(task)


@app.post(
    "/internal/v1/algorithm-tasks/{algorithm_task_id}/signals",
    response_model=AlgorithmTaskView,
    status_code=status.HTTP_202_ACCEPTED,
)
async def signal_algorithm_task(
    algorithm_task_id: UUID,
    request: AlgorithmTaskSignal,
    authorization: Annotated[str | None, Header()] = None,
) -> AlgorithmTaskView:
    claims = authenticate(authorization)
    async with database.session() as session:
        repository = AlgorithmTaskRepository(session)
        task = await repository.require(algorithm_task_id, for_update=True)
        require_scope(
            claims,
            workspace_id=task.workspace_id,
            business_task_id=task.business_task_id,
            request_id=request.request_id,
        )
        await repository.signal(task, request)
        await session.flush()
        return algorithm_task_view(task)
