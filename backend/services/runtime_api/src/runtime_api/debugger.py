from __future__ import annotations

from datetime import datetime
from typing import Any

from agent_contracts import (
    ExecuteWorkflowRunRequest,
    GraphCheckpointListView,
    GraphCheckpointStateView,
    GraphCheckpointSummary,
    GraphEdgeRuntime,
    GraphInterrupt,
    GraphNodeRuntime,
    GraphNodeRuntimeStatus,
    GraphNodeTask,
    GraphRunSnapshotView,
    GraphTopologyView,
    WorkflowRunStatus,
)
from agent_contracts.base import JsonObject
from agent_sdk.db.models import WorkflowRunEventRecord, WorkflowRunRecord
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

_SENSITIVE_PARTS = ("secret", "token", "password", "authorization", "api_key", "apikey")


async def topology(run: WorkflowRunRecord) -> GraphTopologyView:
    request = ExecuteWorkflowRunRequest.model_validate(run.execution_request)
    return GraphTopologyView(
        run_id=str(run.id),
        graph_sha256=request.release.graph_sha256,
        graph=request.graph,
    )


async def snapshot(session: AsyncSession, run: WorkflowRunRecord) -> GraphRunSnapshotView:
    request = ExecuteWorkflowRunRequest.model_validate(run.execution_request)
    records = list(
        (
            await session.scalars(
                select(WorkflowRunEventRecord)
                .where(WorkflowRunEventRecord.run_id == run.id)
                .order_by(WorkflowRunEventRecord.sequence)
            )
        ).all()
    )
    tasks: dict[str, GraphNodeTask] = {}
    node_status: dict[str, GraphNodeRuntimeStatus] = {}
    attempts: dict[str, int] = {}
    edge_counts: dict[str, int] = {}
    for record in records:
        if record.edge_id:
            edge_counts[record.edge_id] = edge_counts.get(record.edge_id, 0) + 1
        if not record.node_id:
            continue
        node_key = f"{record.namespace}::{record.node_id}"
        task_id = record.task_id or f"{run.id}:{node_key}"
        task = tasks.get(task_id) or GraphNodeTask(
            task_id=task_id,
            attempt=record.attempt or 1,
            status=GraphNodeRuntimeStatus.QUEUED,
        )
        status = _node_status(record.event_type)
        if status is None:
            continue
        attempts[node_key] = max(attempts.get(node_key, 0), record.attempt or 1)
        update: dict[str, Any] = {
            "status": status,
            "checkpoint_id": record.checkpoint_id or task.checkpoint_id,
        }
        if status is GraphNodeRuntimeStatus.RUNNING:
            update["started_at"] = record.occurred_at
            update["input"] = _payload_object(record.payload, "input")
        elif status in {
            GraphNodeRuntimeStatus.SUCCEEDED,
            GraphNodeRuntimeStatus.FAILED,
            GraphNodeRuntimeStatus.INTERRUPTED,
        }:
            update["finished_at"] = record.occurred_at
            update["output"] = _payload_object(record.payload, "output")
            update["metrics"] = _payload_object(record.payload, "metrics")
            error = record.payload.get("error")
            update["error"] = str(error) if error else None
        task = task.model_copy(update=update)
        tasks[task_id] = task
        node_status[node_key] = status

    node_views: list[GraphNodeRuntime] = []
    for node in request.graph.nodes:
        node_key = f"::{node.id}"
        node_tasks = [
            task
            for key, task in tasks.items()
            if key == f"{run.id}:{node_key}" or key.endswith(f":{node.id}")
        ]
        node_views.append(
            GraphNodeRuntime(
                node_id=node.id,
                status=node_status.get(node_key, GraphNodeRuntimeStatus.IDLE),
                attempt_count=max(attempts.get(node_key, 0), len(node_tasks)),
                tasks=node_tasks,
            )
        )

    interrupts: list[GraphInterrupt] = []
    if run.waiting_node_id:
        interrupts.append(
            GraphInterrupt(
                interrupt_id=run.waiting_node_id,
                node_id=run.waiting_node_id,
                checkpoint_id=run.latest_checkpoint_id,
                value={"question": "该节点正在等待人工输入"},
            )
        )
    return GraphRunSnapshotView(
        run_id=str(run.id),
        thread_id=run.thread_id,
        status=WorkflowRunStatus(run.status),
        latest_checkpoint_id=run.latest_checkpoint_id,
        nodes=node_views,
        edges=[
            GraphEdgeRuntime(
                edge_id=edge.id,
                status="TRAVERSED" if edge_counts.get(edge.id) else "IDLE",
                traversal_count=edge_counts.get(edge.id, 0),
            )
            for edge in request.graph.edges
        ],
        interrupts=interrupts,
        next_nodes=[run.waiting_node_id] if run.waiting_node_id else [],
    )


def checkpoints(run: WorkflowRunRecord) -> GraphCheckpointListView:
    history = run.checkpoint.get("history")
    values = history if isinstance(history, list) else []
    result: list[GraphCheckpointSummary] = []
    for index, item in enumerate(values, start=1):
        if not isinstance(item, dict) or not isinstance(item.get("checkpoint_id"), str):
            continue
        raw_created = item.get("created_at")
        created_at = (
            datetime.fromisoformat(raw_created)
            if isinstance(raw_created, str)
            else run.updated_at
        )
        result.append(
            GraphCheckpointSummary(
                checkpoint_id=item["checkpoint_id"],
                sequence=int(item.get("sequence") or index),
                step=int(item.get("step") or index),
                node_id=str(item["node_id"]) if item.get("node_id") else None,
                created_at=created_at,
            )
        )
    return GraphCheckpointListView(run_id=str(run.id), checkpoints=result)


def checkpoint_state(run: WorkflowRunRecord, checkpoint_id: str) -> GraphCheckpointStateView:
    history = run.checkpoint.get("history")
    for item in history if isinstance(history, list) else []:
        if isinstance(item, dict) and item.get("checkpoint_id") == checkpoint_id:
            raw = item.get("values")
            values = _redact(raw if isinstance(raw, dict) else {})
            return GraphCheckpointStateView(
                run_id=str(run.id),
                checkpoint_id=checkpoint_id,
                values=values,
                redacted=True,
            )
    raise KeyError("workflow checkpoint not found")


def _node_status(event_type: str) -> GraphNodeRuntimeStatus | None:
    return {
        "node.started": GraphNodeRuntimeStatus.RUNNING,
        "node.succeeded": GraphNodeRuntimeStatus.SUCCEEDED,
        "node.replayed": GraphNodeRuntimeStatus.SUCCEEDED,
        "node.failed": GraphNodeRuntimeStatus.FAILED,
        "node.waiting_user": GraphNodeRuntimeStatus.INTERRUPTED,
        "node.interrupted": GraphNodeRuntimeStatus.INTERRUPTED,
    }.get(event_type)


def _payload_object(payload: JsonObject, key: str) -> JsonObject:
    value = payload.get(key)
    return _redact(value) if isinstance(value, dict) else {}


def _redact(value: JsonObject) -> JsonObject:
    def visit(item: object, key: str = "") -> object:
        if any(part in key.lower() for part in _SENSITIVE_PARTS):
            return "[REDACTED]"
        if isinstance(item, dict):
            return {str(k): visit(v, str(k)) for k, v in list(item.items())[:200]}
        if isinstance(item, list):
            return [visit(child) for child in item[:100]]
        if isinstance(item, str) and len(item) > 4096:
            return item[:4096] + "…"
        return item

    return {str(key): visit(item, str(key)) for key, item in value.items()}
