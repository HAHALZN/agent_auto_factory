from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, cast

import pytest
from agent_contracts import (
    CapabilityPackageLock,
    CapabilityPackageSpec,
    CapabilityPackageStatus,
    CapabilityPlanningSpec,
    CapabilityRiskProfile,
    CapabilitySpec,
    ExecuteWorkflowRunRequest,
    InvokePackagedCapabilityRequest,
    PackagedCapabilityResult,
    RiskDecision,
    WorkflowDataMapping,
    WorkflowEdge,
    WorkflowEntrypoint,
    WorkflowGraph,
    WorkflowNode,
    WorkflowNodeKind,
    WorkflowNodeRef,
    WorkflowReleaseView,
    WorkflowRunStatus,
    content_sha256,
)
from agent_contracts.base import JsonObject
from builtin_capabilities.executors import ExecutorRegistry
from capability_worker.v2 import PackagedCapabilityExecutor
from runtime_api.graph import LangGraphWorkflowCompiler
from runtime_api.v2_runs import (
    CapabilityRuntimeClient,
    WorkflowPaused,
    WorkflowProductionExecutor,
)


def _capability() -> CapabilitySpec:
    return CapabilitySpec(
        id="test.echo",
        version="1.0.0",
        status="stable",
        input_schema={"type": "object", "additionalProperties": True},
        output_schema={
            "type": "object",
            "properties": {"result": {"type": "string"}},
            "required": ["result"],
            "additionalProperties": True,
        },
        planning=CapabilityPlanningSpec(intents=["echo"]),
        risk=CapabilityRiskProfile(side_effect="none"),
        package_id="test.package",
        runtime_entrypoint="test.echo.executor",
        content_sha256="a" * 64,
    )


def _package() -> CapabilityPackageSpec:
    return CapabilityPackageSpec(
        id="test.package",
        version="1.0.0",
        status=CapabilityPackageStatus.STABLE,
        runtime_kind="function",
        artifact_ref="builtin://registry",
        content_sha256="b" * 64,
        capabilities=[_capability()],
    )


def _graph(*, with_mapping: bool = False) -> WorkflowGraph:
    reference = WorkflowNodeRef(
        id="test.echo",
        version="1.0.0",
        content_sha256="a" * 64,
    )
    mappings = (
        [WorkflowDataMapping(source_path="$.source", target_path="$.mapped")]
        if with_mapping
        else []
    )
    return WorkflowGraph(
        id="test-production",
        name="Production test",
        entrypoints=[
            WorkflowEntrypoint(
                id="main",
                start_node="start",
                input_schema={"type": "object"},
                output_schema={
                    "type": "object",
                    "properties": {"result": {"type": "string"}},
                    "required": ["result"],
                },
            )
        ],
        nodes=[
            WorkflowNode(id="start", kind=WorkflowNodeKind.START),
            WorkflowNode(
                id="echo",
                kind=WorkflowNodeKind.CAPABILITY,
                ref=reference,
                input_schema=_capability().input_schema,
                output_schema=_capability().output_schema,
            ),
            WorkflowNode(id="end", kind=WorkflowNodeKind.END),
        ],
        edges=[
            WorkflowEdge(
                id="start_echo",
                source="start",
                target="echo",
                data_mapping=mappings,
            ),
            WorkflowEdge(id="echo_end", source="echo", target="end"),
        ],
    )


@pytest.mark.asyncio
async def test_function_capability_package_executes_registered_entrypoint() -> None:
    registry = ExecutorRegistry()

    async def echo(value: JsonObject) -> JsonObject:
        return {**value, "result": "ok"}

    registry.register("test.echo.executor", echo)
    executor = PackagedCapabilityExecutor(registry)
    result = await executor.invoke(
        InvokePackagedCapabilityRequest(
            workspace_id="00000000-0000-0000-0000-000000000001",
            run_id="run-1",
            node_id="echo",
            invocation_id="00000000-0000-0000-0000-000000000002",
            package=_package(),
            capability_ref=WorkflowNodeRef(
                id="test.echo",
                version="1.0.0",
                content_sha256="a" * 64,
            ),
            input={},
        )
    )
    assert result.status == "SUCCEEDED"
    assert result.output["result"] == "ok"


@pytest.mark.asyncio
async def test_agent_capability_can_request_unassigned_human_task() -> None:
    registry = ExecutorRegistry()

    async def delegate(_: JsonObject) -> JsonObject:
        return {
            "candidate": "C-1",
            "_execution": {
                "type": "DELEGATION_REQUIRED",
                "human_task": {
                    "objective": "确认候选结果",
                    "output_schema": {
                        "type": "object",
                        "properties": {"approved": {"type": "boolean"}},
                        "required": ["approved"],
                    },
                },
            },
        }

    registry.register("test.echo.executor", delegate)
    result = await PackagedCapabilityExecutor(registry).invoke(
        InvokePackagedCapabilityRequest(
            workspace_id="00000000-0000-0000-0000-000000000001",
            run_id="run-1",
            node_id="echo",
            invocation_id="00000000-0000-0000-0000-000000000002",
            package=_package(),
            capability_ref=WorkflowNodeRef(
                id="test.echo",
                version="1.0.0",
                content_sha256="a" * 64,
            ),
            input={},
        )
    )

    assert result.status == "DELEGATION_REQUIRED"
    assert result.output == {"candidate": "C-1"}
    assert result.delegation_request is not None
    assert result.delegation_request.objective == "确认候选结果"
    assert "assignee" not in result.delegation_request.model_dump()


@pytest.mark.asyncio
async def test_production_run_uses_release_and_package_locks() -> None:
    graph = _graph()
    package = _package()

    class FakeRuntime:
        async def invoke(self, **_: Any) -> PackagedCapabilityResult:
            return PackagedCapabilityResult(
                invocation_id="invocation-1",
                status="SUCCEEDED",
                output={"result": "executed"},
            )

    executor = WorkflowProductionExecutor(
        cast(CapabilityRuntimeClient, FakeRuntime())
    )
    release = WorkflowReleaseView(
        id="00000000-0000-0000-0000-000000000003",
        draft_id="draft-1",
        session_id="session-1",
        workspace_id="00000000-0000-0000-0000-000000000001",
        graph_id=graph.id,
        version="1.0.0",
        graph_sha256=content_sha256(graph),
        package_sha256="c" * 64,
        object_key="release.zip",
        capability_lock=[graph.nodes[1].ref],
        package_lock=[
            CapabilityPackageLock(
                id=package.id,
                version=package.version,
                content_sha256=package.content_sha256,
            )
        ],
        risk_decisions=[
            RiskDecision(
                subject_id="test.echo",
                decision="allowed",
                level="low",
                score=0.0,
            )
        ],
        published_at=datetime.now(UTC),
    )
    events: list[str] = []

    async def emit(
        event_type: str,
        _: WorkflowRunStatus,
        __: WorkflowNode | None,
        ___: JsonObject,
    ) -> None:
        events.append(event_type)

    output = await executor.execute(
        run_id="run-1",
        request=ExecuteWorkflowRunRequest(
            workspace_id=release.workspace_id,
            release=release,
            graph=graph,
            packages=[package],
            input={},
        ),
        emit=emit,
    )
    assert output["result"] == "executed"
    assert events == ["node.started", "node.succeeded", "edge.traversed"]


@pytest.mark.asyncio
async def test_runtime_compiler_applies_data_mapping_before_invocation() -> None:
    graph = _graph(with_mapping=True)
    seen: dict[str, object] = {}

    async def invoke(_: WorkflowNode, value: JsonObject) -> JsonObject:
        seen.update(value)
        return {**value, "result": "mapped"}

    compiled = LangGraphWorkflowCompiler().compile(
        workflow=graph,
        entrypoint="main",
        invoker=invoke,
    )
    await compiled.ainvoke({"source": "value"})
    assert seen["mapped"] == "value"


def test_stable_package_requires_explicit_runtime_entrypoint() -> None:
    capability = _capability().model_copy(update={"runtime_entrypoint": None})
    with pytest.raises(ValueError, match="runtime_entrypoint"):
        CapabilityPackageSpec(
            id="test.package",
            version="1.0.0",
            status=CapabilityPackageStatus.STABLE,
            runtime_kind="function",
            artifact_ref="builtin://registry",
            content_sha256="b" * 64,
            capabilities=[capability],
        )


@pytest.mark.asyncio
async def test_human_task_pauses_and_resumes_without_repeating_capability() -> None:
    graph = _graph().model_copy(
        update={
            "nodes": [
                *_graph().nodes[:-1],
                WorkflowNode(id="approval", kind=WorkflowNodeKind.HUMAN_TASK),
                WorkflowNode(id="end", kind=WorkflowNodeKind.END),
            ],
            "edges": [
                WorkflowEdge(id="start_echo", source="start", target="echo"),
                WorkflowEdge(id="echo_approval", source="echo", target="approval"),
                WorkflowEdge(id="approval_end", source="approval", target="end"),
            ],
        }
    )
    package = _package()
    calls = 0

    class FakeRuntime:
        async def invoke(self, **_: Any) -> PackagedCapabilityResult:
            nonlocal calls
            calls += 1
            return PackagedCapabilityResult(
                invocation_id="invocation-1",
                status="SUCCEEDED",
                output={"result": "executed"},
            )

    release = WorkflowReleaseView(
        id="00000000-0000-0000-0000-000000000003",
        draft_id="draft-1",
        session_id="session-1",
        workspace_id="00000000-0000-0000-0000-000000000001",
        graph_id=graph.id,
        version="1.0.0",
        graph_sha256=content_sha256(graph),
        package_sha256="c" * 64,
        object_key="release.zip",
        capability_lock=[graph.nodes[1].ref],
        package_lock=[
            CapabilityPackageLock(
                id=package.id,
                version=package.version,
                content_sha256=package.content_sha256,
            )
        ],
        risk_decisions=[
            RiskDecision(
                subject_id="test.echo",
                decision="allowed",
                level="low",
                score=0.0,
            )
        ],
        published_at=datetime.now(UTC),
    )
    request = ExecuteWorkflowRunRequest(
        workspace_id=release.workspace_id,
        release=release,
        graph=graph,
        packages=[package],
        input={},
    )
    checkpoint: JsonObject = {}

    async def persist(node_id: str, output: JsonObject) -> None:
        completed = checkpoint.setdefault("completed_nodes", {})
        assert isinstance(completed, dict)
        completed[node_id] = output

    async def emit(
        _: str,
        __: WorkflowRunStatus,
        ___: WorkflowNode | None,
        ____: JsonObject,
    ) -> None:
        return None

    executor = WorkflowProductionExecutor(cast(CapabilityRuntimeClient, FakeRuntime()))
    with pytest.raises(WorkflowPaused, match="approval"):
        await executor.execute(
            run_id="run-1",
            request=request,
            emit=emit,
            checkpoint=checkpoint,
            persist_checkpoint=persist,
        )
    checkpoint["human_decisions"] = {"approval": {"approved": True}}
    output = await executor.execute(
        run_id="run-1",
        request=request,
        emit=emit,
        checkpoint=checkpoint,
        persist_checkpoint=persist,
    )

    assert output["approved"] is True
    assert output["result"] == "executed"
    assert calls == 1
