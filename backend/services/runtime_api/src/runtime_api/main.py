from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID, uuid4

from agent_contracts import (
    ExecuteWorkflowRunRequest,
    ExecuteWorkflowSandboxRequest,
    ResumeWorkflowRunRequest,
    WorkflowNode,
    WorkflowRunEventsView,
    WorkflowRunStatus,
    WorkflowRunView,
    WorkflowSandboxRunView,
)
from agent_contracts.base import JsonObject
from agent_sdk.auth import (
    AuthenticationError,
    ServiceTokenClaims,
    decode_service_token,
)
from agent_sdk.db.models import WorkflowRunQueueRecord
from fastapi import FastAPI, Header, HTTPException, status
from sqlalchemy import delete, select, text

from runtime_api.dependencies import database, redis, settings
from runtime_api.queue import DurableWorkflowQueue
from runtime_api.sandbox import SandboxExecutionError, WorkflowSandboxExecutor
from runtime_api.v2_runs import (
    CapabilityRuntimeClient,
    WorkflowPaused,
    WorkflowProductionExecutor,
    WorkflowRunRepository,
)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    stop = asyncio.Event()
    worker = asyncio.create_task(
        workflow_queue.run(stop, _execute_workflow_run),
        name="durable-workflow-runner",
    )
    try:
        yield
    finally:
        stop.set()
        worker.cancel()
        try:
            await worker
        except asyncio.CancelledError:
            pass
        await redis.aclose()
        await database.dispose()


app = FastAPI(
    title="Agent Auto Factory Workflow Runtime",
    version="2.0.0",
    lifespan=lifespan,
)
capability_runtime_client = CapabilityRuntimeClient(settings)
sandbox_executor = WorkflowSandboxExecutor(capability_runtime_client)
production_executor = WorkflowProductionExecutor(capability_runtime_client)
workflow_queue = DurableWorkflowQueue(database, worker_id=f"runtime-api:{uuid4()}")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "workflow-runtime"}


@app.get("/ready")
async def ready() -> dict[str, str]:
    try:
        async with database.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
        if not await redis.ping():
            raise RuntimeError("redis ping failed")
    except Exception as exc:
        raise HTTPException(status_code=503, detail="runtime dependencies are not ready") from exc
    return {"status": "ready", "service": "workflow-runtime"}


@app.post(
    "/internal/v2/workflow-drafts/{draft_id}/sandbox-runs",
    response_model=WorkflowSandboxRunView,
)
async def execute_workflow_draft_sandbox(
    draft_id: str,
    request: ExecuteWorkflowSandboxRequest,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> WorkflowSandboxRunView:
    claims = _require_scope(
        authorization,
        workspace_id=request.workspace_id,
        request_id=request_id,
        business_task_id="workflow-sandbox",
    )
    if claims.workspace_id != request.workspace_id:
        raise HTTPException(status_code=403, detail="service token scope mismatch")
    if request.draft.id != draft_id:
        raise HTTPException(status_code=409, detail="sandbox draft id is stale")
    try:
        return await sandbox_executor.execute(request)
    except SandboxExecutionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post(
    "/internal/v2/workflow-releases/{release_id}/runs",
    response_model=WorkflowRunView,
    status_code=status.HTTP_202_ACCEPTED,
)
async def execute_published_workflow(
    release_id: str,
    request: ExecuteWorkflowRunRequest,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> WorkflowRunView:
    claims = _require_scope(
        authorization,
        workspace_id=request.workspace_id,
        request_id=request_id,
        business_task_id="workflow-run",
    )
    if request.release.id != release_id:
        raise HTTPException(status_code=409, detail="workflow release id is stale")
    try:
        workspace_id = UUID(request.workspace_id)
        async with database.session(workspace_id=workspace_id) as session:
            repository = WorkflowRunRepository(session, workspace_id)
            run = await repository.create(
                request,
                actor_subject=claims.actor_subject or claims.sub,
            )
            view = await repository.view(run)
    except (KeyError, PermissionError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return view


@app.post("/internal/v2/runs/{run_id}/resume", response_model=WorkflowRunView)
async def resume_workflow_run(
    run_id: UUID,
    request: ResumeWorkflowRunRequest,
    workspace_id: UUID,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> WorkflowRunView:
    _require_scope(
        authorization,
        workspace_id=str(workspace_id),
        request_id=request_id,
        business_task_id="workflow-run",
    )
    async with database.session(workspace_id=workspace_id) as session:
        repository = WorkflowRunRepository(session, workspace_id)
        run = await repository.require(run_id, for_update=True)
        if run.status != WorkflowRunStatus.WAITING_USER.value:
            raise HTTPException(status_code=409, detail="workflow run is not waiting for input")
        if run.waiting_node_id != request.node_id:
            raise HTTPException(status_code=409, detail="human task node is stale")
        checkpoint = dict(run.checkpoint)
        decisions = checkpoint.get("human_decisions")
        human_decisions = dict(decisions) if isinstance(decisions, dict) else {}
        human_decisions[request.node_id] = request.decision
        checkpoint["human_decisions"] = human_decisions
        run.checkpoint = checkpoint
        run.waiting_node_id = None
        run.status = WorkflowRunStatus.QUEUED.value
        run.error = None
        existing_queue = await session.scalar(
            select(WorkflowRunQueueRecord).where(WorkflowRunQueueRecord.run_id == run.id)
        )
        if existing_queue is None:
            session.add(
                WorkflowRunQueueRecord(
                    workspace_id=workspace_id,
                    run_id=run.id,
                )
            )
        await repository.append_event(
            run,
            event_type="run.resumed",
            status=WorkflowRunStatus.QUEUED,
            payload={"node_id": request.node_id},
        )
        return await repository.view(run)


@app.get("/internal/v2/runs/{run_id}", response_model=WorkflowRunView)
async def get_workflow_run(
    run_id: UUID,
    workspace_id: UUID,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> WorkflowRunView:
    _require_scope(
        authorization,
        workspace_id=str(workspace_id),
        request_id=request_id,
        business_task_id="workflow-run",
    )
    try:
        async with database.session(workspace_id=workspace_id) as session:
            repository = WorkflowRunRepository(session, workspace_id)
            return await repository.view(await repository.require(run_id))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/internal/v2/runs/{run_id}/events", response_model=WorkflowRunEventsView)
async def get_workflow_run_events(
    run_id: UUID,
    workspace_id: UUID,
    request_id: str,
    after_sequence: int = 0,
    authorization: Annotated[str | None, Header()] = None,
) -> WorkflowRunEventsView:
    _require_scope(
        authorization,
        workspace_id=str(workspace_id),
        request_id=request_id,
        business_task_id="workflow-run",
    )
    try:
        async with database.session(workspace_id=workspace_id) as session:
            return await WorkflowRunRepository(session, workspace_id).events(
                run_id,
                after_sequence=after_sequence,
            )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def _require_scope(
    authorization: str | None,
    *,
    workspace_id: str,
    request_id: str,
    business_task_id: str,
) -> ServiceTokenClaims:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="missing service bearer token")
    try:
        claims = decode_service_token(
            authorization.removeprefix("Bearer "),
            audience=settings.runtime_service_audience,
            public_key=settings.service_jwt_public_key,
            settings=settings,
        )
    except AuthenticationError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    if (
        claims.workspace_id != workspace_id
        or claims.request_id != request_id
        or claims.business_task_id != business_task_id
    ):
        raise HTTPException(status_code=403, detail="service token scope mismatch")
    return claims


async def _execute_workflow_run(
    run_id: UUID,
    workspace_id: UUID,
) -> None:
    async def emit(
        event_type: str,
        event_status: WorkflowRunStatus,
        node: WorkflowNode | None,
        payload: JsonObject,
    ) -> None:
        async with database.session(workspace_id=workspace_id) as session:
            repository = WorkflowRunRepository(session, workspace_id)
            run = await repository.require(run_id, for_update=True)
            await repository.append_event(
                run,
                event_type=event_type,
                status=event_status,
                node=node,
                payload=payload,
            )

    async def persist_checkpoint(node_id: str, output: JsonObject) -> None:
        async with database.session(workspace_id=workspace_id) as session:
            repository = WorkflowRunRepository(session, workspace_id)
            run = await repository.require(run_id, for_update=True)
            checkpoint = dict(run.checkpoint)
            completed = checkpoint.get("completed_nodes")
            completed_nodes = dict(completed) if isinstance(completed, dict) else {}
            completed_nodes[node_id] = output
            checkpoint["completed_nodes"] = completed_nodes
            run.checkpoint = checkpoint

    try:
        async with database.session(workspace_id=workspace_id) as session:
            repository = WorkflowRunRepository(session, workspace_id)
            run = await repository.require(run_id, for_update=True)
            request = ExecuteWorkflowRunRequest.model_validate(run.execution_request)
            checkpoint = dict(run.checkpoint)
            run.status = WorkflowRunStatus.RUNNING.value
            await repository.append_event(
                run,
                event_type="run.started",
                status=WorkflowRunStatus.RUNNING,
                payload={},
            )
        output = await production_executor.execute(
            run_id=str(run_id),
            request=request,
            emit=emit,
            checkpoint=checkpoint,
            persist_checkpoint=persist_checkpoint,
        )
        async with database.session(workspace_id=workspace_id) as session:
            repository = WorkflowRunRepository(session, workspace_id)
            run = await repository.require(run_id, for_update=True)
            run.status = WorkflowRunStatus.SUCCEEDED.value
            run.waiting_node_id = None
            run.output = output
            await repository.append_event(
                run,
                event_type="run.succeeded",
                status=WorkflowRunStatus.SUCCEEDED,
                payload={"output_fields": sorted(output)},
            )
    except WorkflowPaused as exc:
        async with database.session(workspace_id=workspace_id) as session:
            repository = WorkflowRunRepository(session, workspace_id)
            run = await repository.require(run_id, for_update=True)
            run.status = WorkflowRunStatus.WAITING_USER.value
            run.waiting_node_id = exc.node.id
            await repository.append_event(
                run,
                event_type="run.waiting_user",
                status=WorkflowRunStatus.WAITING_USER,
                node=exc.node,
                payload={"node_id": exc.node.id},
            )
            await session.execute(
                delete(WorkflowRunQueueRecord).where(
                    WorkflowRunQueueRecord.run_id == run.id
                )
            )
    except Exception as exc:
        async with database.session(workspace_id=workspace_id) as session:
            repository = WorkflowRunRepository(session, workspace_id)
            run = await repository.require(run_id, for_update=True)
            run.status = WorkflowRunStatus.FAILED.value
            run.error = {"message": str(exc)[:2_000] or type(exc).__name__}
            await repository.append_event(
                run,
                event_type="run.failed",
                status=WorkflowRunStatus.FAILED,
                payload={"error": run.error},
            )
