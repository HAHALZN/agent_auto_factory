from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from typing import Annotated
from uuid import UUID

from agent_contracts import (
    AlgorithmTaskCallback,
    BusinessTaskEventView,
    BusinessTaskView,
    CancelBusinessTaskRequest,
    ConversationStreamDisplay,
    ConversationStreamEvent,
    CreateBusinessTaskRequest,
    Role,
)
from agent_sdk.auth import (
    AuthenticationError,
    AuthorizationError,
    Principal,
    decode_service_token,
)
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse, StreamingResponse
from redis.asyncio import Redis
from sqlalchemy import text

from task_api.client import HttpAlgorithmClient
from task_api.dependencies import authenticated_principal, database, settings
from task_api.dispatcher import BusinessTaskDispatcher, BusinessTaskReconciler
from task_api.errors import InvalidTaskTransition, TaskConflict, TaskNotFound
from task_api.events import TaskEventNotifier
from task_api.repository import (
    BusinessTaskRepository,
    business_task_event_view,
    business_task_view,
)

algorithm_client = HttpAlgorithmClient(settings)
dispatcher = BusinessTaskDispatcher(
    database=database,
    client=algorithm_client,
    settings=settings,
)
reconciler = BusinessTaskReconciler(
    database=database,
    client=algorithm_client,
    settings=settings,
)
event_notifier = TaskEventNotifier(Redis.from_url(settings.redis_url, decode_responses=True))


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    stop = asyncio.Event()
    background = [
        asyncio.create_task(dispatcher.run(stop), name="business-task-dispatcher"),
        asyncio.create_task(reconciler.run(stop), name="business-task-reconciler"),
    ]
    yield
    stop.set()
    for task in background:
        task.cancel()
    for task in background:
        with suppress(asyncio.CancelledError):
            await task
    await database.dispose()
    await event_notifier.redis.aclose()


app = FastAPI(
    title="Agent Auto Factory Business Task API",
    version="1.0.0",
    lifespan=lifespan,
)


@app.exception_handler(TaskNotFound)
async def handle_not_found(_: Request, exc: TaskNotFound) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(TaskConflict)
@app.exception_handler(InvalidTaskTransition)
async def handle_conflict(
    _: Request,
    exc: TaskConflict | InvalidTaskTransition,
) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "task-api"}


@app.get("/ready")
async def ready() -> dict[str, str]:
    try:
        async with database.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except Exception as exc:
        raise HTTPException(status_code=503, detail="task database is not ready") from exc
    return {"status": "ready", "service": "task-api"}


@app.post(
    "/api/v1/business-tasks",
    response_model=BusinessTaskView,
    status_code=status.HTTP_202_ACCEPTED,
)
async def create_business_task(
    request: CreateBusinessTaskRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=255)],
) -> BusinessTaskView:
    try:
        principal.require_any_role(Role.BUSINESS_DESIGNER, Role.OPERATOR)
    except AuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BusinessTaskRepository(
            session,
            workspace_id=principal.workspace_id,
            actor_user_id=principal.user_id,
        )
        task = await repository.create(
            request,
            client_idempotency_key=idempotency_key,
            default_timeout_seconds=settings.default_business_task_timeout_seconds,
        )
        await session.flush()
        return business_task_view(task)


@app.get(
    "/api/v1/business-tasks/{business_task_id}",
    response_model=BusinessTaskView,
)
async def get_business_task(
    business_task_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> BusinessTaskView:
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BusinessTaskRepository(
            session,
            workspace_id=principal.workspace_id,
            actor_user_id=principal.user_id,
        )
        return business_task_view(await repository.require(business_task_id))


@app.get(
    "/api/v1/business-tasks/{business_task_id}/events",
    response_model=list[BusinessTaskEventView],
)
async def get_business_task_events(
    business_task_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> list[BusinessTaskEventView]:
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BusinessTaskRepository(
            session,
            workspace_id=principal.workspace_id,
            actor_user_id=principal.user_id,
        )
        task = await repository.require(business_task_id)
        return [business_task_event_view(item) for item in await repository.list_events(task)]


@app.get(
    "/api/v1/business-tasks/{business_task_id}/events/stream",
    response_class=StreamingResponse,
)
async def stream_business_task_events(
    business_task_id: UUID,
    request: Request,
    principal: Annotated[Principal, Depends(authenticated_principal)],
    after_seq: Annotated[int, Query(ge=0)] = 0,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
) -> StreamingResponse:
    cursor = _event_cursor(after_seq, last_event_id)
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BusinessTaskRepository(
            session,
            workspace_id=principal.workspace_id,
            actor_user_id=principal.user_id,
        )
        await repository.require(business_task_id)
    return StreamingResponse(
        _business_task_event_stream(request, principal, business_task_id, cursor),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post(
    "/api/v1/business-tasks/{business_task_id}/cancel",
    response_model=BusinessTaskView,
    status_code=status.HTTP_202_ACCEPTED,
)
async def cancel_business_task(
    business_task_id: UUID,
    request: CancelBusinessTaskRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> BusinessTaskView:
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BusinessTaskRepository(
            session,
            workspace_id=principal.workspace_id,
            actor_user_id=principal.user_id,
        )
        task = await repository.require(business_task_id, for_update=True)
        await repository.cancel(task, reason=request.reason)
        await session.flush()
        return business_task_view(task)


@app.post(
    "/api/v1/business-tasks/{business_task_id}/retry",
    response_model=BusinessTaskView,
    status_code=status.HTTP_202_ACCEPTED,
)
async def retry_business_task(
    business_task_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=255)],
) -> BusinessTaskView:
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BusinessTaskRepository(
            session,
            workspace_id=principal.workspace_id,
            actor_user_id=principal.user_id,
        )
        task = await repository.require(business_task_id, for_update=True)
        await repository.retry(
            task,
            idempotency_key=idempotency_key,
            default_timeout_seconds=settings.default_business_task_timeout_seconds,
        )
        await session.flush()
        return business_task_view(task)


@app.post(
    "/internal/v1/callbacks/algorithm-tasks",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def algorithm_task_callback(
    callback: AlgorithmTaskCallback,
    authorization: Annotated[str | None, Header()] = None,
) -> None:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="missing service bearer token")
    try:
        claims = decode_service_token(
            authorization.removeprefix("Bearer "),
            audience=settings.business_callback_audience,
            public_key=settings.algorithm_jwt_public_key,
            settings=settings,
        )
    except AuthenticationError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    if (
        claims.sub != settings.algorithm_service_name
        or claims.business_task_id != callback.business_task_id
        or claims.request_id != callback.request_id
        or claims.workspace_id != callback.workspace_id
    ):
        raise HTTPException(status_code=403, detail="service token scope mismatch")
    workspace_id = UUID(callback.workspace_id)
    async with database.session(workspace_id=workspace_id) as session:
        repository = BusinessTaskRepository(
            session,
            workspace_id=workspace_id,
            actor_user_id=None,
        )
        task = await repository.apply_callback(callback)
        await session.flush()
        events = await repository.list_events(task)
        event_seq = events[-1].seq if events else None
    if event_seq is not None:
        await event_notifier.notify(task.id, event_seq)


async def _business_task_event_stream(
    request: Request,
    principal: Principal,
    task_id: UUID,
    cursor: int,
) -> AsyncIterator[str]:
    async with event_notifier.subscription(task_id) as subscription:
        while not await request.is_disconnected():
            async with database.session(workspace_id=principal.workspace_id) as session:
                repository = BusinessTaskRepository(
                    session,
                    workspace_id=principal.workspace_id,
                    actor_user_id=principal.user_id,
                )
                task = await repository.require(task_id)
                events = await repository.list_events(task)
            emitted = False
            for event in events:
                if event.seq <= cursor:
                    continue
                cursor = event.seq
                emitted = True
                stream_event = _stream_event(task_id, business_task_event_view(event))
                yield (
                    f"id: {stream_event.seq}\n"
                    "event: conversation.event\n"
                    f"data: {stream_event.model_dump_json()}\n\n"
                )
            if not emitted:
                await subscription.wait(timeout_seconds=1.0)
                yield ": keep-alive\n\n"
            await asyncio.sleep(0)


def _stream_event(task_id: UUID, event: BusinessTaskEventView) -> ConversationStreamEvent:
    payload = dict(event.payload)
    stream = payload.get("stream_event")
    if isinstance(stream, dict):
        try:
            return ConversationStreamEvent(
                event_id=event.event_id,
                seq=event.seq,
                event_type=stream["event_type"],
                occurred_at=event.occurred_at,
                correlation_id=str(task_id),
                display=ConversationStreamDisplay.model_validate(stream["display"]),
                payload=stream.get("payload", {}),
            )
        except (KeyError, TypeError, ValueError):
            pass
    status = event.status.value
    return ConversationStreamEvent(
        event_id=event.event_id,
        seq=event.seq,
        event_type="task.lifecycle",
        occurred_at=event.occurred_at,
        correlation_id=str(task_id),
        display=ConversationStreamDisplay(
            title="任务状态已更新",
            summary=f"当前状态：{status}",
            status=status,
        ),
        payload={
            "task_id": str(task_id),
            "task_status": status,
            "business_event_type": event.event_type,
        },
    )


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
