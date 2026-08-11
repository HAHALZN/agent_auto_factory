from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Annotated
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from agent_contracts import (
    AssignHumanTaskRequest,
    ClaimHumanTaskRequest,
    ExecuteWorkflowRunRequest,
    ExecuteWorkflowSandboxRequest,
    GraphCheckpointListView,
    GraphCheckpointStateView,
    GraphRunEventsView,
    GraphRunSnapshotView,
    GraphTopologyView,
    HumanTaskListView,
    HumanTaskRequest,
    HumanTaskSubmissionRequest,
    HumanTaskView,
    ReleaseHumanTaskRequest,
    ResumeGraphRunRequest,
    ResumeWorkflowRunRequest,
    StageExecutionListView,
    UnassignHumanTaskRequest,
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

from runtime_api.debugger import checkpoint_state, checkpoints, snapshot, stage_executions, topology
from runtime_api.dependencies import database, redis, settings
from runtime_api.human_tasks import (
    HumanTaskConflict,
    HumanTaskRepository,
    human_task_view,
)
from runtime_api.queue import DurableWorkflowQueue
from runtime_api.sandbox import SandboxExecutionError, WorkflowSandboxExecutor
from runtime_api.v2_runs import (
    AgentRuntimeClient,
    CapabilityRuntimeClient,
    WorkflowCancelled,
    WorkflowPaused,
    WorkflowProductionExecutor,
    WorkflowRunRepository,
    WorkflowWaitingExternal,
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
    version="3.0.0",
    lifespan=lifespan,
)
capability_runtime_client = CapabilityRuntimeClient(settings)
sandbox_executor = WorkflowSandboxExecutor(capability_runtime_client)
production_executor = WorkflowProductionExecutor(
    capability_runtime_client,
    AgentRuntimeClient(settings),
)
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
    "/internal/v3/workflow-releases/{release_id}/runs",
    response_model=WorkflowRunView,
    status_code=status.HTTP_202_ACCEPTED,
)
@app.post(
    "/internal/v2/workflow-releases/{release_id}/runs",
    response_model=WorkflowRunView,
    status_code=status.HTTP_202_ACCEPTED,
    deprecated=True,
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


@app.post(
    "/internal/v2/runs/{run_id}/resume",
    response_model=WorkflowRunView,
    deprecated=True,
)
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


@app.get("/internal/v3/runs/{run_id}", response_model=WorkflowRunView)
@app.get("/internal/v2/runs/{run_id}", response_model=WorkflowRunView, deprecated=True)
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


@app.get(
    "/internal/v2/runs/{run_id}/events",
    response_model=WorkflowRunEventsView,
    deprecated=True,
)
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


@app.get("/internal/v3/runs/{run_id}/graph", response_model=GraphTopologyView)
async def get_graph_topology(
    run_id: UUID,
    workspace_id: UUID,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> GraphTopologyView:
    _require_scope(
        authorization,
        workspace_id=str(workspace_id),
        request_id=request_id,
        business_task_id="workflow-run",
    )
    async with database.session(workspace_id=workspace_id) as session:
        run = await WorkflowRunRepository(session, workspace_id).require(run_id)
        return await topology(run)


@app.get("/internal/v3/runs/{run_id}/snapshot", response_model=GraphRunSnapshotView)
async def get_graph_snapshot(
    run_id: UUID,
    workspace_id: UUID,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> GraphRunSnapshotView:
    _require_scope(
        authorization,
        workspace_id=str(workspace_id),
        request_id=request_id,
        business_task_id="workflow-run",
    )
    async with database.session(workspace_id=workspace_id) as session:
        run = await WorkflowRunRepository(session, workspace_id).require(run_id)
        return await snapshot(session, run)


@app.get("/internal/v3/runs/{run_id}/checkpoints", response_model=GraphCheckpointListView)
async def get_graph_checkpoints(
    run_id: UUID,
    workspace_id: UUID,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> GraphCheckpointListView:
    _require_scope(
        authorization,
        workspace_id=str(workspace_id),
        request_id=request_id,
        business_task_id="workflow-run",
    )
    async with database.session(workspace_id=workspace_id) as session:
        run = await WorkflowRunRepository(session, workspace_id).require(run_id)
        return checkpoints(run)


@app.get(
    "/internal/v3/runs/{run_id}/checkpoints/{checkpoint_id}/state",
    response_model=GraphCheckpointStateView,
)
async def get_graph_checkpoint_state(
    run_id: UUID,
    checkpoint_id: str,
    workspace_id: UUID,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> GraphCheckpointStateView:
    _require_scope(
        authorization,
        workspace_id=str(workspace_id),
        request_id=request_id,
        business_task_id="workflow-run",
    )
    try:
        async with database.session(workspace_id=workspace_id) as session:
            run = await WorkflowRunRepository(session, workspace_id).require(run_id)
            return checkpoint_state(run, checkpoint_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/internal/v3/runs/{run_id}/events", response_model=GraphRunEventsView)
async def get_graph_run_events(
    run_id: UUID,
    workspace_id: UUID,
    request_id: str,
    after_sequence: int = 0,
    authorization: Annotated[str | None, Header()] = None,
) -> GraphRunEventsView:
    _require_scope(
        authorization,
        workspace_id=str(workspace_id),
        request_id=request_id,
        business_task_id="workflow-run",
    )
    async with database.session(workspace_id=workspace_id) as session:
        return await WorkflowRunRepository(session, workspace_id).graph_events(
            run_id,
            after_sequence=after_sequence,
        )


@app.get(
    "/internal/v3/runs/{run_id}/stage-executions",
    response_model=StageExecutionListView,
)
async def get_stage_executions(
    run_id: UUID,
    workspace_id: UUID,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> StageExecutionListView:
    claims = _require_scope(
        authorization,
        workspace_id=str(workspace_id),
        request_id=request_id,
        business_task_id="workflow-run",
    )
    _require_actor_permission(claims, "human_task.view")
    async with database.session(workspace_id=workspace_id) as session:
        run = await WorkflowRunRepository(session, workspace_id).require(run_id)
        return await stage_executions(session, run)


@app.get("/internal/v3/human-tasks", response_model=HumanTaskListView)
async def list_human_tasks(
    workspace_id: UUID,
    request_id: str,
    scope: str = "available",
    authorization: Annotated[str | None, Header()] = None,
) -> HumanTaskListView:
    claims = _require_scope(
        authorization,
        workspace_id=str(workspace_id),
        request_id=request_id,
        business_task_id="human-task",
    )
    actor_id = _actor_user_id(claims)
    _require_actor_permission(claims, "human_task.view")
    async with database.session(workspace_id=workspace_id) as session:
        return await HumanTaskRepository(session, workspace_id).list_tasks(
            actor_id=actor_id,
            scope=scope,
        )


@app.get("/internal/v3/human-tasks/{task_id}", response_model=HumanTaskView)
async def get_human_task(
    task_id: UUID,
    workspace_id: UUID,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> HumanTaskView:
    claims = _require_scope(
        authorization,
        workspace_id=str(workspace_id),
        request_id=request_id,
        business_task_id="human-task",
    )
    _require_actor_permission(claims, "human_task.view")
    try:
        async with database.session(workspace_id=workspace_id) as session:
            return human_task_view(
                await HumanTaskRepository(session, workspace_id).require(task_id)
            )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/internal/v3/human-tasks/{task_id}/claim", response_model=HumanTaskView)
async def claim_human_task(
    task_id: UUID,
    request: ClaimHumanTaskRequest,
    workspace_id: UUID,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> HumanTaskView:
    claims = _require_scope(
        authorization,
        workspace_id=str(workspace_id),
        request_id=request_id,
        business_task_id="human-task",
    )
    _require_actor_permission(claims, "human_task.claim")
    try:
        async with database.session(workspace_id=workspace_id) as session:
            task = await HumanTaskRepository(session, workspace_id).claim(
                task_id,
                actor_id=_actor_user_id(claims),
                expected_version=request.expected_version,
            )
            return human_task_view(task)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (HumanTaskConflict, PermissionError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/internal/v4/human-tasks/{task_id}/assign", response_model=HumanTaskView)
async def assign_human_task(
    task_id: UUID,
    request: AssignHumanTaskRequest,
    workspace_id: UUID,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> HumanTaskView:
    claims = _require_scope(
        authorization,
        workspace_id=str(workspace_id),
        request_id=request_id,
        business_task_id="human-task",
    )
    _require_actor_permission(claims, "human_task.assign")
    try:
        async with database.session(workspace_id=workspace_id) as session:
            task = await HumanTaskRepository(session, workspace_id).assign(
                task_id,
                actor_id=_actor_user_id(claims),
                assigned_to=UUID(request.assigned_to),
                expected_version=request.expected_version,
            )
            return human_task_view(task)
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except HumanTaskConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/internal/v4/human-tasks/{task_id}/unassign", response_model=HumanTaskView)
async def unassign_human_task(
    task_id: UUID,
    request: UnassignHumanTaskRequest,
    workspace_id: UUID,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> HumanTaskView:
    claims = _require_scope(
        authorization,
        workspace_id=str(workspace_id),
        request_id=request_id,
        business_task_id="human-task",
    )
    _require_actor_permission(claims, "human_task.assign")
    try:
        async with database.session(workspace_id=workspace_id) as session:
            task = await HumanTaskRepository(session, workspace_id).unassign(
                task_id,
                actor_id=_actor_user_id(claims),
                expected_version=request.expected_version,
            )
            return human_task_view(task)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except HumanTaskConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/internal/v3/human-tasks/{task_id}/release", response_model=HumanTaskView)
async def release_human_task(
    task_id: UUID,
    request: ReleaseHumanTaskRequest,
    workspace_id: UUID,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> HumanTaskView:
    claims = _require_scope(
        authorization,
        workspace_id=str(workspace_id),
        request_id=request_id,
        business_task_id="human-task",
    )
    _require_actor_permission(claims, "human_task.claim")
    try:
        async with database.session(workspace_id=workspace_id) as session:
            task = await HumanTaskRepository(session, workspace_id).release(
                task_id,
                actor_id=_actor_user_id(claims),
                expected_version=request.expected_version,
            )
            return human_task_view(task)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (HumanTaskConflict, PermissionError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/internal/v3/human-tasks/{task_id}/submissions", response_model=HumanTaskView)
async def submit_human_task(
    task_id: UUID,
    request: HumanTaskSubmissionRequest,
    workspace_id: UUID,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> HumanTaskView:
    claims = _require_scope(
        authorization,
        workspace_id=str(workspace_id),
        request_id=request_id,
        business_task_id="human-task",
    )
    _require_actor_permission(claims, "human_task.submit")
    try:
        async with database.session(workspace_id=workspace_id) as session:
            task, resumed_run = await HumanTaskRepository(session, workspace_id).submit(
                task_id,
                actor_id=_actor_user_id(claims),
                submission=request,
            )
            if resumed_run is not None:
                await WorkflowRunRepository(session, workspace_id).append_event(
                    resumed_run,
                    event_type="run.queued",
                    status=WorkflowRunStatus.QUEUED,
                    task_id=str(task.id),
                    payload={"resumed": True, "human_task_id": str(task.id)},
                )
            return human_task_view(task)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (HumanTaskConflict, PermissionError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/internal/v3/runs/{run_id}/resume", response_model=WorkflowRunView)
async def resume_graph_run(
    run_id: UUID,
    request: ResumeGraphRunRequest,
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
        if run.status != WorkflowRunStatus.WAITING_USER.value or not run.waiting_node_id:
            raise HTTPException(status_code=409, detail="workflow run is not interrupted")
        if request.checkpoint_id and request.checkpoint_id != run.latest_checkpoint_id:
            raise HTTPException(status_code=409, detail="workflow checkpoint is stale")
        if run.waiting_node_id not in request.interrupts:
            raise HTTPException(status_code=409, detail="workflow interrupt is stale")
        checkpoint = dict(run.checkpoint)
        decisions = dict(checkpoint.get("human_decisions") or {})
        value = request.interrupts[run.waiting_node_id]
        decisions[run.waiting_node_id] = value if isinstance(value, dict) else {"value": value}
        checkpoint["human_decisions"] = decisions
        run.checkpoint = checkpoint
        run.waiting_node_id = None
        run.status = WorkflowRunStatus.QUEUED.value
        run.error = None
        session.add(WorkflowRunQueueRecord(workspace_id=workspace_id, run_id=run.id))
        await repository.append_event(
            run,
            event_type="run.queued",
            status=WorkflowRunStatus.QUEUED,
            payload={"resumed": True},
            checkpoint_id=run.latest_checkpoint_id,
        )
        return await repository.view(run)


@app.post("/internal/v3/runs/{run_id}/cancel", response_model=WorkflowRunView)
async def cancel_graph_run(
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
    async with database.session(workspace_id=workspace_id) as session:
        repository = WorkflowRunRepository(session, workspace_id)
        run = await repository.require(run_id, for_update=True)
        if WorkflowRunStatus(run.status) in {
            WorkflowRunStatus.SUCCEEDED,
            WorkflowRunStatus.FAILED,
            WorkflowRunStatus.CANCELLED,
        }:
            raise HTTPException(status_code=409, detail="workflow run is already terminal")
        run.status = WorkflowRunStatus.CANCELLED.value
        run.waiting_node_id = None
        run.waiting_task_id = None
        await HumanTaskRepository(session, workspace_id).cancel_for_run(run.id)
        await session.execute(
            delete(WorkflowRunQueueRecord).where(WorkflowRunQueueRecord.run_id == run.id)
        )
        await repository.append_event(
            run,
            event_type="run.cancelled",
            status=WorkflowRunStatus.CANCELLED,
            payload={},
            checkpoint_id=run.latest_checkpoint_id,
        )
        return await repository.view(run)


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


def _actor_user_id(claims: ServiceTokenClaims) -> UUID:
    if claims.actor_user_id is None:
        raise HTTPException(status_code=403, detail="service token has no actor user id")
    return claims.actor_user_id


def _require_actor_permission(claims: ServiceTokenClaims, permission: str) -> None:
    if permission not in claims.permissions:
        raise HTTPException(status_code=403, detail=f"actor requires permission: {permission}")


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
                checkpoint_id=(
                    str(payload["checkpoint_id"])
                    if isinstance(payload.get("checkpoint_id"), str)
                    else None
                ),
                namespace=str(payload.get("namespace") or ""),
                step=int(payload["step"]) if isinstance(payload.get("step"), int) else None,
                edge_id=(
                    str(payload["edge_id"])
                    if isinstance(payload.get("edge_id"), str)
                    else None
                ),
                task_id=(
                    str(payload["task_id"])
                    if isinstance(payload.get("task_id"), str)
                    else (f"{run_id}:{node.id}" if node else None)
                ),
                attempt=int(payload.get("attempt") or 1) if node else None,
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
            checkpoint_id = str(uuid5(NAMESPACE_URL, f"{run_id}:checkpoint:{node_id}"))
            history = list(checkpoint.get("history") or [])
            merged: JsonObject = {}
            for value in completed_nodes.values():
                if isinstance(value, dict):
                    merged.update(value)
            history.append(
                {
                    "checkpoint_id": checkpoint_id,
                    "node_id": node_id,
                    "step": len(history) + 1,
                    "values": merged,
                    "created_at": datetime.now(UTC).isoformat(),
                }
            )
            event = await repository.append_event(
                run,
                event_type="checkpoint.created",
                status=WorkflowRunStatus.RUNNING,
                payload={"checkpoint_id": checkpoint_id, "node_id": node_id},
                checkpoint_id=checkpoint_id,
                step=len(history),
                task_id=f"{run_id}:{node_id}",
                attempt=1,
            )
            history[-1]["sequence"] = event.sequence
            checkpoint["history"] = history
            run.checkpoint = checkpoint
            run.latest_checkpoint_id = checkpoint_id

    async def persist_stage_attempt(node_id: str, attempts: JsonObject) -> None:
        async with database.session(workspace_id=workspace_id) as session:
            run = await WorkflowRunRepository(session, workspace_id).require(
                run_id,
                for_update=True,
            )
            checkpoint = dict(run.checkpoint)
            stage_results = dict(checkpoint.get("stage_attempt_results") or {})
            stage_results[node_id] = attempts
            checkpoint["stage_attempt_results"] = stage_results
            run.checkpoint = checkpoint

    async def is_cancelled() -> bool:
        async with database.session(workspace_id=workspace_id) as session:
            run = await WorkflowRunRepository(session, workspace_id).require(run_id)
            return run.status == WorkflowRunStatus.CANCELLED.value

    async def dispatch_human_task(
        node: WorkflowNode,
        task_request: HumanTaskRequest,
        delegation_sequence: int,
    ) -> str:
        if node.stage is None:
            raise ValueError("only business stages may dispatch Human Tasks")
        async with database.session(workspace_id=workspace_id) as session:
            repository = WorkflowRunRepository(session, workspace_id)
            run = await repository.require(run_id, for_update=True)
            task_repository = HumanTaskRepository(session, workspace_id)
            task = await task_repository.create_for_stage(
                run=run,
                stage_id=node.stage.id,
                node_id=node.id,
                delegation_sequence=delegation_sequence,
                request=task_request,
            )
            checkpoint = dict(run.checkpoint)
            stage_task_ids = dict(checkpoint.get("stage_task_ids") or {})
            stage_task_ids[node.id] = str(task.id)
            checkpoint["stage_task_ids"] = stage_task_ids
            stage_task_requests = dict(checkpoint.get("stage_task_requests") or {})
            stage_task_requests[node.id] = task_request.model_dump(mode="json")
            checkpoint["stage_task_requests"] = stage_task_requests
            run.checkpoint = checkpoint
            await repository.append_event(
                run,
                event_type="node.interrupted",
                status=WorkflowRunStatus.WAITING_EXTERNAL,
                node=node,
                task_id=str(task.id),
                payload={
                    "task_id": str(task.id),
                    "stage_id": node.stage.id,
                    "reason": "human_task_dispatched",
                },
            )
            return str(task.id)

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
            persist_stage_attempt=persist_stage_attempt,
            is_cancelled=is_cancelled,
            dispatch_human_task=dispatch_human_task,
        )
        async with database.session(workspace_id=workspace_id) as session:
            repository = WorkflowRunRepository(session, workspace_id)
            run = await repository.require(run_id, for_update=True)
            if run.status == WorkflowRunStatus.CANCELLED.value:
                return
            run.status = WorkflowRunStatus.SUCCEEDED.value
            run.waiting_node_id = None
            run.output = output
            await repository.append_event(
                run,
                event_type="run.succeeded",
                status=WorkflowRunStatus.SUCCEEDED,
                payload={"output_fields": sorted(output)},
            )
    except WorkflowCancelled:
        async with database.session(workspace_id=workspace_id) as session:
            run = await WorkflowRunRepository(session, workspace_id).require(
                run_id,
                for_update=True,
            )
            if run.status != WorkflowRunStatus.CANCELLED.value:
                run.status = WorkflowRunStatus.CANCELLED.value
                await WorkflowRunRepository(session, workspace_id).append_event(
                    run,
                    event_type="run.cancelled",
                    status=WorkflowRunStatus.CANCELLED,
                    payload={},
                    checkpoint_id=run.latest_checkpoint_id,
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
    except WorkflowWaitingExternal as exc:
        async with database.session(workspace_id=workspace_id) as session:
            repository = WorkflowRunRepository(session, workspace_id)
            run = await repository.require(run_id, for_update=True)
            run.status = WorkflowRunStatus.WAITING_EXTERNAL.value
            run.waiting_node_id = exc.node.id
            run.waiting_task_id = UUID(exc.task_id)
            await repository.append_event(
                run,
                event_type="run.waiting_external",
                status=WorkflowRunStatus.WAITING_EXTERNAL,
                node=exc.node,
                task_id=exc.task_id,
                payload={"node_id": exc.node.id, "task_id": exc.task_id},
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
