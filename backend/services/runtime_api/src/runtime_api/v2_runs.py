from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

import httpx
from agent_contracts import (
    CapabilityPackageSpec,
    ExecuteWorkflowRunRequest,
    GraphRunEvent,
    GraphRunEventsView,
    InvokePackagedCapabilityRequest,
    PackagedCapabilityResult,
    WorkflowNode,
    WorkflowNodeKind,
    WorkflowRunEventsView,
    WorkflowRunEventView,
    WorkflowRunStatus,
    WorkflowRunView,
    content_sha256,
)
from agent_contracts.base import JsonObject
from agent_sdk.auth import issue_internal_token
from agent_sdk.db.models import (
    WorkflowRunEventRecord,
    WorkflowRunQueueRecord,
    WorkflowRunRecord,
)
from agent_sdk.settings import Settings
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from workflow_core import ExecutionPolicyEvaluator

from runtime_api.graph import LangGraphWorkflowCompiler

RunEventSink = Callable[
    [str, WorkflowRunStatus, WorkflowNode | None, JsonObject],
    Awaitable[None],
]
CheckpointSink = Callable[[str, JsonObject], Awaitable[None]]
CancellationProbe = Callable[[], Awaitable[bool]]


class WorkflowPaused(RuntimeError):
    def __init__(self, node: WorkflowNode) -> None:
        self.node = node
        super().__init__(f"workflow is waiting for human input at node {node.id}")


class WorkflowCancelled(RuntimeError):
    pass


class CapabilityRuntimeClient:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def invoke(
        self,
        *,
        workspace_id: str,
        run_id: str,
        node: WorkflowNode,
        package: CapabilityPackageSpec,
        value: JsonObject,
        sandbox: bool = False,
    ) -> PackagedCapabilityResult:
        if node.ref is None:
            raise ValueError(f"executable node {node.id} has no versioned reference")
        # Stable per run/node so a reclaimed durable job cannot repeat a side effect
        # merely because the runtime process died after the remote call returned.
        invocation_id = uuid5(NAMESPACE_URL, f"agent-factory:{run_id}:{node.id}")
        token = issue_internal_token(
            subject="runtime-api",
            workspace_id=UUID(workspace_id),
            settings=self.settings,
            invocation_id=invocation_id,
        )
        request = InvokePackagedCapabilityRequest(
            workspace_id=workspace_id,
            run_id=run_id,
            node_id=node.id,
            invocation_id=str(invocation_id),
            package=package,
            capability_ref=node.ref,
            input=value,
            sandbox=sandbox,
        )
        async with httpx.AsyncClient(timeout=httpx.Timeout(130.0, connect=5.0)) as client:
            response = await client.post(
                f"{self.settings.capability_worker_base_url.rstrip('/')}"
                "/internal/v2/package-invocations",
                headers={"Authorization": f"Bearer {token}"},
                json=request.model_dump(mode="json"),
            )
        response.raise_for_status()
        return PackagedCapabilityResult.model_validate(response.json())


class WorkflowProductionExecutor:
    """Execute a published V2 graph through the same compiler used by sandbox."""

    def __init__(self, capability_runtime: CapabilityRuntimeClient) -> None:
        self.capability_runtime = capability_runtime
        self.compiler = LangGraphWorkflowCompiler()

    async def execute(
        self,
        *,
        run_id: str,
        request: ExecuteWorkflowRunRequest,
        emit: RunEventSink,
        checkpoint: JsonObject | None = None,
        persist_checkpoint: CheckpointSink | None = None,
        is_cancelled: CancellationProbe | None = None,
    ) -> JsonObject:
        _validate_execution_request(request)
        package_by_ref = _package_index(request.packages)
        entrypoint = next(
            (
                item
                for item in request.graph.entrypoints
                if item.id == request.entrypoint_id
            ),
            None,
        )
        if entrypoint is None:
            raise KeyError(f"unknown workflow entrypoint: {request.entrypoint_id}")
        missing = sorted(
            set(entrypoint.input_schema.get("required") or []) - set(request.input)
        )
        if missing:
            raise ValueError(f"workflow input is missing required fields: {', '.join(missing)}")

        checkpoint_state = checkpoint or {}
        completed = checkpoint_state.get("completed_nodes")
        completed_nodes = dict(completed) if isinstance(completed, dict) else {}
        decisions = checkpoint_state.get("human_decisions")
        human_decisions = dict(decisions) if isinstance(decisions, dict) else {}

        async def save(node_id: str, output: JsonObject) -> None:
            completed_nodes[node_id] = output
            if persist_checkpoint is not None:
                await persist_checkpoint(node_id, output)

        async def invoke(node: WorkflowNode, state: JsonObject) -> JsonObject:
            if is_cancelled is not None and await is_cancelled():
                raise WorkflowCancelled("workflow run was cancelled")
            cached = completed_nodes.get(node.id)
            if isinstance(cached, dict):
                await emit(
                    "node.replayed",
                    WorkflowRunStatus.RUNNING,
                    node,
                    {"output_fields": sorted(cached)},
                )
                return {**state, **cached}
            if node.kind in {WorkflowNodeKind.ROUTER, WorkflowNodeKind.JOIN}:
                await emit("node.succeeded", WorkflowRunStatus.RUNNING, node, {})
                return state
            if node.kind is WorkflowNodeKind.HUMAN_TASK:
                decision = human_decisions.get(node.id)
                if not isinstance(decision, dict):
                    await emit(
                        "node.waiting_user",
                        WorkflowRunStatus.WAITING_USER,
                        node,
                        {"input_fields": sorted(state)},
                    )
                    raise WorkflowPaused(node)
                await save(node.id, decision)
                await emit(
                    "node.succeeded",
                    WorkflowRunStatus.RUNNING,
                    node,
                    {"decision_fields": sorted(decision)},
                )
                return {**state, **decision}
            if node.ref is None:
                raise ValueError(f"node {node.id} has no package reference")
            package = package_by_ref.get((node.ref.id, node.ref.version))
            if package is None:
                raise KeyError(f"no package resolves {node.ref.id}@{node.ref.version}")
            _enforce_permissions(node, package, set(request.actor_permissions))
            await emit("node.started", WorkflowRunStatus.RUNNING, node, {})
            result = await self.capability_runtime.invoke(
                workspace_id=request.workspace_id,
                run_id=run_id,
                node=node,
                package=package,
                value=state,
            )
            if is_cancelled is not None and await is_cancelled():
                raise WorkflowCancelled("workflow run was cancelled")
            if result.status != "SUCCEEDED":
                await emit(
                    "node.failed",
                    WorkflowRunStatus.FAILED,
                    node,
                    {"error": result.error or "capability invocation failed"},
                )
                raise RuntimeError(result.error or f"node {node.id} failed")
            await emit(
                "node.succeeded",
                WorkflowRunStatus.RUNNING,
                node,
                {"metrics": result.metrics, "output_fields": sorted(result.output)},
            )
            await save(node.id, result.output)
            return {**state, **result.output}

        async def observe_edge(edge: Any, state: JsonObject) -> None:
            await emit(
                "edge.traversed",
                WorkflowRunStatus.RUNNING,
                None,
                {
                    "edge_id": edge.id,
                    "source": edge.source,
                    "target": edge.target,
                    "control": edge.control.type,
                    "state_fields": sorted(state),
                },
            )

        compiled = self.compiler.compile(
            workflow=request.graph,
            entrypoint=entrypoint.id,
            invoker=invoke,
            edge_observer=observe_edge,
        )
        output = await compiled.ainvoke(dict(request.input))
        required_output = set(entrypoint.output_schema.get("required") or [])
        missing_output = sorted(required_output - set(output))
        if missing_output:
            raise ValueError(
                f"workflow output is missing required fields: {', '.join(missing_output)}"
            )
        if not isinstance(output, dict):
            raise TypeError("compiled workflow returned a non-object output")
        return dict(output)


class WorkflowRunRepository:
    def __init__(self, session: AsyncSession, workspace_id: UUID) -> None:
        self.session = session
        self.workspace_id = workspace_id

    async def create(
        self,
        request: ExecuteWorkflowRunRequest,
        *,
        actor_subject: str,
    ) -> WorkflowRunRecord:
        now = datetime.now(UTC)
        run_id = uuid4()
        run = WorkflowRunRecord(
            id=run_id,
            workspace_id=self.workspace_id,
            release_id=UUID(request.release.id),
            graph_id=request.graph.id,
            graph_version=request.release.version,
            entrypoint_id=request.entrypoint_id,
            status=WorkflowRunStatus.QUEUED.value,
            input=request.input,
            trace_id=str(uuid4()),
            thread_id=str(run_id),
            compiler_version="graph-factory-v3",
            execution_request=request.model_dump(mode="json"),
            created_by=actor_subject,
        )
        self.session.add(run)
        await self.session.flush()
        self.session.add(
            WorkflowRunQueueRecord(
                workspace_id=self.workspace_id,
                run_id=run.id,
            )
        )
        await self.append_event(
            run,
            event_type="run.queued",
            status=WorkflowRunStatus.QUEUED,
            payload={},
            occurred_at=now,
        )
        return run

    async def require(self, run_id: UUID, *, for_update: bool = False) -> WorkflowRunRecord:
        statement = select(WorkflowRunRecord).where(
            WorkflowRunRecord.id == run_id,
            WorkflowRunRecord.workspace_id == self.workspace_id,
        )
        if for_update:
            statement = statement.with_for_update()
        run = await self.session.scalar(statement)
        if run is None:
            raise KeyError("workflow run not found")
        return run

    async def append_event(
        self,
        run: WorkflowRunRecord,
        *,
        event_type: str,
        status: WorkflowRunStatus,
        payload: JsonObject,
        node: WorkflowNode | None = None,
        occurred_at: datetime | None = None,
        source_event_id: str | None = None,
        checkpoint_id: str | None = None,
        namespace: str = "",
        step: int | None = None,
        edge_id: str | None = None,
        task_id: str | None = None,
        attempt: int | None = None,
    ) -> WorkflowRunEventRecord:
        last_sequence = await self.session.scalar(
            select(func.max(WorkflowRunEventRecord.sequence)).where(
                WorkflowRunEventRecord.run_id == run.id
            )
        )
        event = WorkflowRunEventRecord(
            workspace_id=self.workspace_id,
            run_id=run.id,
            sequence=int(last_sequence or 0) + 1,
            source_event_id=source_event_id or str(uuid4()),
            event_type=event_type,
            status=status.value,
            node_id=node.id if node else None,
            capability_id=node.ref.id if node and node.ref else None,
            checkpoint_id=checkpoint_id,
            namespace=namespace,
            step=step,
            edge_id=edge_id,
            task_id=task_id,
            attempt=attempt,
            payload=payload,
            occurred_at=occurred_at or datetime.now(UTC),
        )
        self.session.add(event)
        await self.session.flush()
        return event

    async def graph_events(
        self,
        run_id: UUID,
        *,
        after_sequence: int = 0,
    ) -> GraphRunEventsView:
        run = await self.require(run_id)
        records = list(
            (
                await self.session.scalars(
                    select(WorkflowRunEventRecord)
                    .where(
                        WorkflowRunEventRecord.run_id == run.id,
                        WorkflowRunEventRecord.sequence > after_sequence,
                    )
                    .order_by(WorkflowRunEventRecord.sequence)
                )
            ).all()
        )
        events = [_graph_event_view(run, item) for item in records]
        return GraphRunEventsView(
            run_id=str(run.id),
            after_sequence=after_sequence,
            events=events,
            next_sequence=events[-1].sequence if events else after_sequence,
            terminal=WorkflowRunStatus(run.status)
            in {
                WorkflowRunStatus.SUCCEEDED,
                WorkflowRunStatus.FAILED,
                WorkflowRunStatus.CANCELLED,
            },
        )

    async def events(self, run_id: UUID, *, after_sequence: int = 0) -> WorkflowRunEventsView:
        run = await self.require(run_id)
        records = list(
            (
                await self.session.scalars(
                    select(WorkflowRunEventRecord)
                    .where(
                        WorkflowRunEventRecord.run_id == run.id,
                        WorkflowRunEventRecord.sequence > after_sequence,
                    )
                    .order_by(WorkflowRunEventRecord.sequence)
                )
            ).all()
        )
        events = [_event_view(item) for item in records]
        next_sequence = events[-1].sequence if events else after_sequence
        return WorkflowRunEventsView(
            run_id=str(run.id),
            after_sequence=after_sequence,
            events=events,
            next_sequence=next_sequence,
            terminal=WorkflowRunStatus(run.status)
            in {
                WorkflowRunStatus.SUCCEEDED,
                WorkflowRunStatus.FAILED,
                WorkflowRunStatus.CANCELLED,
            },
        )

    async def view(self, run: WorkflowRunRecord, *, include_events: bool = True) -> WorkflowRunView:
        events = (
            (await self.events(run.id, after_sequence=0)).events if include_events else []
        )
        return WorkflowRunView(
            id=str(run.id),
            release_id=str(run.release_id),
            workspace_id=str(run.workspace_id),
            graph_id=run.graph_id,
            graph_version=run.graph_version,
            entrypoint_id=run.entrypoint_id,
            status=WorkflowRunStatus(run.status),
            input=run.input,
            output=run.output,
            error=run.error,
            waiting_node_id=run.waiting_node_id,
            trace_id=run.trace_id,
            events=events,
            created_at=run.created_at,
            updated_at=run.updated_at,
        )


def _validate_execution_request(request: ExecuteWorkflowRunRequest) -> None:
    if request.release.workspace_id != request.workspace_id:
        raise PermissionError("release workspace does not match the execution workspace")
    if request.release.graph_id != request.graph.id:
        raise ValueError("release graph id does not match the execution graph")
    if request.release.graph_sha256 != content_sha256(request.graph):
        raise ValueError("release graph hash does not match the execution graph")
    graph_refs = sorted(
        (node.ref.id, node.ref.version, node.ref.content_sha256)
        for node in request.graph.nodes
        if node.ref is not None
    )
    lock_refs = sorted(
        (item.id, item.version, item.content_sha256)
        for item in request.release.capability_lock
    )
    if graph_refs != lock_refs:
        raise ValueError("release capability lock does not match graph node references")
    package_refs = sorted(
        (item.id, item.version, item.content_sha256) for item in request.packages
    )
    package_lock = sorted(
        (item.id, item.version, item.content_sha256)
        for item in request.release.package_lock
    )
    if package_refs != package_lock:
        raise ValueError("release package lock does not match resolved Capability Packages")
    policy = ExecutionPolicyEvaluator().evaluate(
        graph=request.graph,
        packages=request.packages,
        risk_decisions=request.release.risk_decisions,
        actor_permissions=frozenset(request.actor_permissions),
    )
    if not policy.allowed:
        raise PermissionError("execution policy rejected the run: " + "; ".join(policy.errors))


def _package_index(
    packages: list[CapabilityPackageSpec],
) -> dict[tuple[str, str], CapabilityPackageSpec]:
    index: dict[tuple[str, str], CapabilityPackageSpec] = {}
    for package in packages:
        if package.status.value not in {"verified", "stable"}:
            continue
        for member in package.capabilities:
            key = (member.id, member.version)
            if key in index:
                raise ValueError(f"multiple packages resolve {member.id}@{member.version}")
            index[key] = package
        for skill in package.skills:
            key = (skill.id, skill.version)
            if key in index:
                raise ValueError(f"multiple packages resolve {skill.id}@{skill.version}")
            index[key] = package
    return index


def _enforce_permissions(
    node: WorkflowNode,
    package: CapabilityPackageSpec,
    actor_permissions: set[str],
) -> None:
    if node.ref is None:
        return
    capability = next(
        (
            item
            for item in package.capabilities
            if item.id == node.ref.id and item.version == node.ref.version
        ),
        None,
    )
    skill = next(
        (
            item
            for item in package.skills
            if item.id == node.ref.id and item.version == node.ref.version
        ),
        None,
    )
    if capability is None and skill is None:
        raise KeyError(f"package member disappeared: {node.ref.id}@{node.ref.version}")
    if capability is not None:
        risk = capability.risk
    else:
        assert skill is not None
        risk = skill.risk
    missing = sorted(set(risk.required_permissions) - actor_permissions)
    if missing:
        raise PermissionError(
            f"node {node.id} requires missing permissions: {', '.join(missing)}"
        )


def _event_view(record: WorkflowRunEventRecord) -> WorkflowRunEventView:
    return WorkflowRunEventView(
        id=str(record.id),
        run_id=str(record.run_id),
        sequence=record.sequence,
        event_type=record.event_type,
        status=WorkflowRunStatus(record.status),
        node_id=record.node_id,
        capability_id=record.capability_id,
        payload=record.payload,
        occurred_at=record.occurred_at,
    )


def _graph_event_view(run: WorkflowRunRecord, record: WorkflowRunEventRecord) -> GraphRunEvent:
    event_type = record.event_type
    allowed = {
        "run.queued",
        "run.started",
        "node.started",
        "node.succeeded",
        "node.failed",
        "node.interrupted",
        "edge.traversed",
        "checkpoint.created",
        "run.succeeded",
        "run.failed",
        "run.cancelled",
    }
    if event_type == "node.waiting_user":
        event_type = "node.interrupted"
    if event_type == "node.replayed":
        event_type = "node.succeeded"
    if event_type not in allowed:
        event_type = (
            "run.failed"
            if record.status == WorkflowRunStatus.FAILED.value
            else "run.started"
        )
    return GraphRunEvent(
        source_event_id=record.source_event_id,
        sequence=record.sequence,
        run_id=str(record.run_id),
        thread_id=run.thread_id,
        checkpoint_id=record.checkpoint_id,
        namespace=record.namespace,
        step=record.step,
        type=event_type,
        node_id=record.node_id,
        edge_id=record.edge_id,
        task_id=record.task_id,
        attempt=record.attempt,
        status=WorkflowRunStatus(record.status),
        payload=record.payload,
        occurred_at=record.occurred_at,
    )
