from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, cast

import pytest
from agent_contracts import (
    BusinessStageSpec,
    CapabilityPackageSpec,
    CapabilityPackageStatus,
    CapabilityPlanningSpec,
    CapabilityRiskProfile,
    CapabilitySpec,
    ExecuteWorkflowRunRequest,
    HumanTaskRequest,
    PackagedCapabilityResult,
    StageAcceptancePolicy,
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
from runtime_api.human_tasks import validate_stage_output
from runtime_api.v2_runs import (
    CapabilityRuntimeClient,
    WorkflowProductionExecutor,
    WorkflowWaitingExternal,
    _capability_invocation_id,
    _redact_event_payload,
)


def _package() -> CapabilityPackageSpec:
    capability = CapabilitySpec(
        id="contract.match",
        version="1.0.0",
        status="stable",
        input_schema={"type": "object", "required": ["invoice"]},
        output_schema={
            "type": "object",
            "properties": {
                "contract_id": {"type": "string"},
                "confidence": {"type": "number"},
            },
            "required": ["contract_id", "confidence"],
        },
        requires=["invoice"],
        provides=["contract_id", "confidence"],
        planning=CapabilityPlanningSpec(intents=["匹配合同"]),
        risk=CapabilityRiskProfile(side_effect="read", reliability=0.95),
        package_id="contracts.package",
        runtime_entrypoint="contract.match",
        content_sha256="a" * 64,
    )
    return CapabilityPackageSpec(
        id="contracts.package",
        version="1.0.0",
        status=CapabilityPackageStatus.STABLE,
        runtime_kind="function",
        artifact_ref="builtin://registry",
        content_sha256="b" * 64,
        capabilities=[capability],
    )


def _graph() -> WorkflowGraph:
    output_schema = _package().capabilities[0].output_schema
    stage = BusinessStageSpec(
        id="contract_match",
        name="合同匹配",
        objective="为发票匹配合同",
        input_schema={"type": "object", "required": ["invoice"]},
        output_schema=output_schema,
        acceptance_policy=StageAcceptancePolicy(min_confidence=0.9),
    )
    return WorkflowGraph(
        schema_version="workflow.graph.v3",
        id="contract-workflow",
        name="Contract workflow",
        entrypoints=[
            WorkflowEntrypoint(
                id="main",
                start_node="start",
                input_schema={"type": "object", "required": ["invoice"]},
                output_schema=output_schema,
            )
        ],
        nodes=[
            WorkflowNode(id="start", kind=WorkflowNodeKind.START),
            WorkflowNode(
                id="contract_match",
                kind=WorkflowNodeKind.BUSINESS_STAGE,
                input_schema=stage.input_schema,
                output_schema=stage.output_schema,
                stage=stage,
            ),
            WorkflowNode(id="end", kind=WorkflowNodeKind.END),
        ],
        edges=[
            WorkflowEdge(id="start_stage", source="start", target="contract_match"),
            WorkflowEdge(id="stage_end", source="contract_match", target="end"),
        ],
    )


def _request(graph: WorkflowGraph) -> ExecuteWorkflowRunRequest:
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
        published_at=datetime.now(UTC),
    )
    return ExecuteWorkflowRunRequest(
        workspace_id=release.workspace_id,
        release=release,
        graph=graph,
        packages=[_package()],
        input={"invoice": {"id": "INV-1"}},
    )


@pytest.mark.asyncio
async def test_stage_resolves_provider_and_emits_dependency_snapshot() -> None:
    class FakeRuntime:
        async def invoke(self, **_: Any) -> PackagedCapabilityResult:
            return PackagedCapabilityResult(
                invocation_id="invocation-1",
                status="SUCCEEDED",
                output={"contract_id": "C-1", "confidence": 0.98},
            )

    events: list[tuple[str, JsonObject]] = []

    async def emit(
        event_type: str,
        _: WorkflowRunStatus,
        __: WorkflowNode | None,
        payload: JsonObject,
    ) -> None:
        events.append((event_type, payload))

    output = await WorkflowProductionExecutor(
        cast(CapabilityRuntimeClient, FakeRuntime())
    ).execute(run_id="run-1", request=_request(_graph()), emit=emit)

    assert output["contract_id"] == "C-1"
    snapshot = next(payload for event, payload in events if event == "stage.provider_selected")
    assert snapshot["runtime_dependency_snapshot"]["package_sha256"] == "b" * 64


@pytest.mark.asyncio
async def test_quality_failure_dispatches_unassigned_human_task() -> None:
    invocation_count = 0

    class FakeRuntime:
        async def invoke(self, **_: Any) -> PackagedCapabilityResult:
            nonlocal invocation_count
            invocation_count += 1
            return PackagedCapabilityResult(
                invocation_id="invocation-1",
                status="SUCCEEDED",
                output={"contract_id": "C-1", "confidence": 0.4},
            )

    dispatched: list[HumanTaskRequest] = []

    async def dispatch(
        _: WorkflowNode,
        request: HumanTaskRequest,
        __: int,
    ) -> str:
        dispatched.append(request)
        return "00000000-0000-0000-0000-000000000010"

    async def emit(*_: Any) -> None:
        return None

    executor = WorkflowProductionExecutor(cast(CapabilityRuntimeClient, FakeRuntime()))
    with pytest.raises(WorkflowWaitingExternal):
        await executor.execute(
            run_id="run-1",
            request=_request(_graph()),
            emit=emit,
            dispatch_human_task=dispatch,
        )

    assert dispatched[0].partial_result["contract_id"] == "C-1"
    assert "assignee" not in dispatched[0].model_dump()
    assert invocation_count == 1


@pytest.mark.asyncio
async def test_transient_failure_retries_same_provider() -> None:
    invocation_count = 0

    class FakeRuntime:
        async def invoke(self, **_: Any) -> PackagedCapabilityResult:
            nonlocal invocation_count
            invocation_count += 1
            if invocation_count == 1:
                return PackagedCapabilityResult(
                    invocation_id="invocation-1",
                    status="FAILED",
                    error="temporary outage",
                    failure_category="TRANSIENT_FAILURE",
                )
            return PackagedCapabilityResult(
                invocation_id="invocation-2",
                status="SUCCEEDED",
                output={"contract_id": "C-1", "confidence": 0.98},
            )

    async def emit(*_: Any) -> None:
        return None

    output = await WorkflowProductionExecutor(
        cast(CapabilityRuntimeClient, FakeRuntime())
    ).execute(run_id="run-1", request=_request(_graph()), emit=emit)

    assert output["contract_id"] == "C-1"
    assert invocation_count == 2


@pytest.mark.asyncio
async def test_checkpointed_stage_attempt_is_replayed_without_provider_call() -> None:
    class FailIfInvoked:
        async def invoke(self, **_: Any) -> PackagedCapabilityResult:
            raise AssertionError("checkpointed provider attempt must not run again")

    request = _request(_graph())
    executor = WorkflowProductionExecutor(
        cast(CapabilityRuntimeClient, FailIfInvoked())
    )
    stage = request.graph.nodes[1].stage
    assert stage is not None
    candidate = executor.provider_resolver.resolve(
        stage=stage,
        packages=request.packages,
        state=request.input,
        actor_permissions=frozenset(),
    ).candidates[0]
    cached_result = PackagedCapabilityResult(
        invocation_id="invocation-1",
        status="SUCCEEDED",
        output={"contract_id": "C-1", "confidence": 0.98},
    )

    async def emit(*_: Any) -> None:
        return None

    output = await executor.execute(
        run_id="run-1",
        request=request,
        emit=emit,
        checkpoint={
            "stage_attempt_results": {
                "contract_match": {
                    "1": {
                        "provider": candidate.model_dump(mode="json"),
                        "result": cached_result.model_dump(mode="json"),
                    }
                }
            }
        },
    )

    assert output["contract_id"] == "C-1"


@pytest.mark.asyncio
async def test_capability_failure_switches_to_next_provider() -> None:
    first = _package()
    second_capability = first.capabilities[0].model_copy(
        update={
            "id": "contract.match.alternative",
            "package_id": "contracts.alternative",
            "content_sha256": "c" * 64,
            "risk": first.capabilities[0].risk.model_copy(
                update={"reliability": 0.8}
            ),
        }
    )
    second = CapabilityPackageSpec(
        id="contracts.alternative",
        version="1.0.0",
        status=CapabilityPackageStatus.STABLE,
        runtime_kind="function",
        artifact_ref="builtin://registry",
        content_sha256="d" * 64,
        capabilities=[second_capability],
    )
    selected: list[str] = []

    class FakeRuntime:
        async def invoke(self, **kwargs: Any) -> PackagedCapabilityResult:
            selected.append(kwargs["node"].ref.id)
            if len(selected) == 1:
                return PackagedCapabilityResult(
                    invocation_id="invocation-1",
                    status="FAILED",
                    error="unsupported invoice",
                    failure_category="CAPABILITY_FAILURE",
                )
            return PackagedCapabilityResult(
                invocation_id="invocation-2",
                status="SUCCEEDED",
                output={"contract_id": "C-2", "confidence": 0.96},
            )

    async def emit(*_: Any) -> None:
        return None

    request = _request(_graph()).model_copy(update={"packages": [first, second]})
    output = await WorkflowProductionExecutor(
        cast(CapabilityRuntimeClient, FakeRuntime())
    ).execute(run_id="run-1", request=request, emit=emit)

    assert selected == ["contract.match", "contract.match.alternative"]
    assert output["contract_id"] == "C-2"


@pytest.mark.asyncio
async def test_no_capability_dispatches_human_without_attempt() -> None:
    dispatched: list[HumanTaskRequest] = []

    async def dispatch(
        _: WorkflowNode,
        task_request: HumanTaskRequest,
        __: int,
    ) -> str:
        dispatched.append(task_request)
        return "task-1"

    async def emit(*_: Any) -> None:
        return None

    request = _request(_graph()).model_copy(update={"packages": []})
    with pytest.raises(WorkflowWaitingExternal):
        await WorkflowProductionExecutor(
            cast(CapabilityRuntimeClient, object())
        ).execute(
            run_id="run-1",
            request=request,
            emit=emit,
            dispatch_human_task=dispatch,
        )

    assert len(dispatched) == 1
    assert dispatched[0].partial_result["automation_failure"] == (
        "no eligible automation provider"
    )


@pytest.mark.asyncio
async def test_policy_rejection_cannot_fall_back_to_human() -> None:
    package = _package()
    restricted = package.capabilities[0].model_copy(
        update={
            "risk": package.capabilities[0].risk.model_copy(
                update={"required_permissions": ["contract.restricted.read"]}
            )
        }
    )
    package = package.model_copy(update={"capabilities": [restricted]})
    dispatched: list[HumanTaskRequest] = []

    async def dispatch(
        _: WorkflowNode,
        task_request: HumanTaskRequest,
        __: int,
    ) -> str:
        dispatched.append(task_request)
        return "task-1"

    async def emit(*_: Any) -> None:
        return None

    request = _request(_graph()).model_copy(update={"packages": [package]})
    with pytest.raises(PermissionError, match="missing_permissions"):
        await WorkflowProductionExecutor(
            cast(CapabilityRuntimeClient, object())
        ).execute(
            run_id="run-1",
            request=request,
            emit=emit,
            dispatch_human_task=dispatch,
        )

    assert not dispatched


@pytest.mark.asyncio
async def test_agent_delegation_resumes_same_provider_with_human_result() -> None:
    invocation_inputs: list[JsonObject] = []

    class FakeRuntime:
        async def invoke(self, **kwargs: Any) -> PackagedCapabilityResult:
            invocation_inputs.append(kwargs["value"])
            if len(invocation_inputs) == 1:
                return PackagedCapabilityResult(
                    invocation_id="invocation-1",
                    status="DELEGATION_REQUIRED",
                    output={"candidate_contract_id": "C-1"},
                    delegation_request={
                        "objective": "确认候选合同",
                        "input": {"candidate_contract_id": "C-1"},
                        "output_schema": {
                            "type": "object",
                            "properties": {"approved": {"type": "boolean"}},
                            "required": ["approved"],
                        },
                    },
                )
            return PackagedCapabilityResult(
                invocation_id="invocation-2",
                status="SUCCEEDED",
                output={"contract_id": "C-1", "confidence": 0.99},
            )

    dispatched: list[HumanTaskRequest] = []

    async def dispatch(
        _: WorkflowNode,
        task_request: HumanTaskRequest,
        __: int,
    ) -> str:
        dispatched.append(task_request)
        return "task-1"

    async def emit(*_: Any) -> None:
        return None

    executor = WorkflowProductionExecutor(cast(CapabilityRuntimeClient, FakeRuntime()))
    with pytest.raises(WorkflowWaitingExternal):
        await executor.execute(
            run_id="run-1",
            request=_request(_graph()),
            emit=emit,
            dispatch_human_task=dispatch,
        )

    delegated = dispatched[0]
    output = await executor.execute(
        run_id="run-1",
        request=_request(_graph()),
        emit=emit,
        checkpoint={
            "stage_task_ids": {"contract_match": "task-1"},
            "stage_task_requests": {
                "contract_match": delegated.model_dump(mode="json")
            },
            "human_task_results": {"task-1": {"approved": True}},
        },
        dispatch_human_task=dispatch,
    )

    assert delegated.delegation_depth == 1
    assert invocation_inputs[1]["delegation_result"] == {"approved": True}
    assert output["contract_id"] == "C-1"


@pytest.mark.asyncio
async def test_failed_delegated_agent_dispatches_final_non_resuming_task() -> None:
    invocation_count = 0

    class FakeRuntime:
        async def invoke(self, **_: Any) -> PackagedCapabilityResult:
            nonlocal invocation_count
            invocation_count += 1
            if invocation_count == 1:
                return PackagedCapabilityResult(
                    invocation_id="invocation-1",
                    status="DELEGATION_REQUIRED",
                    delegation_request={"objective": "补充人工判断"},
                )
            return PackagedCapabilityResult(
                invocation_id="invocation-2",
                status="FAILED",
                error="Agent cannot finish",
            )

    dispatched: list[tuple[HumanTaskRequest, int]] = []

    async def dispatch(
        _: WorkflowNode,
        task_request: HumanTaskRequest,
        sequence: int,
    ) -> str:
        dispatched.append((task_request, sequence))
        return f"task-{len(dispatched)}"

    async def emit(*_: Any) -> None:
        return None

    executor = WorkflowProductionExecutor(cast(CapabilityRuntimeClient, FakeRuntime()))
    with pytest.raises(WorkflowWaitingExternal):
        await executor.execute(
            run_id="run-1",
            request=_request(_graph()),
            emit=emit,
            dispatch_human_task=dispatch,
        )
    delegated = dispatched[0][0]

    with pytest.raises(WorkflowWaitingExternal):
        await executor.execute(
            run_id="run-1",
            request=_request(_graph()),
            emit=emit,
            checkpoint={
                "stage_task_ids": {"contract_match": "task-1"},
                "stage_task_requests": {
                    "contract_match": delegated.model_dump(mode="json")
                },
                "human_task_results": {"task-1": {"approved": True}},
            },
            dispatch_human_task=dispatch,
        )

    final_task, sequence = dispatched[1]
    assert sequence == 2
    assert final_task.delegation_depth == 0
    assert not final_task.resume_context


def test_stage_output_validator_reports_schema_and_quality_errors() -> None:
    errors = validate_stage_output(
        {"contract_id": "C-1", "confidence": 0.4},
        output_schema=_graph().nodes[1].stage.output_schema,  # type: ignore[union-attr]
        acceptance_policy=StageAcceptancePolicy(min_confidence=0.9),
    )

    assert errors == ["confidence: must be at least 0.9"]


def test_provider_invocation_id_includes_package_identity() -> None:
    graph = _graph()
    node = graph.nodes[1].model_copy(
        update={
            "ref": WorkflowNodeRef(
                id="contract.match",
                version="1.0.0",
                content_sha256="a" * 64,
            ),
            "stage": None,
        }
    )
    first = _package()
    second = first.model_copy(
        update={"id": "contracts.alternative", "content_sha256": "c" * 64}
    )

    first_id = _capability_invocation_id(
        run_id="run-1", node=node, package=first, attempt=1
    )
    second_id = _capability_invocation_id(
        run_id="run-1", node=node, package=second, attempt=1
    )

    assert first_id != second_id


def test_stage_event_payload_redacts_sensitive_fields() -> None:
    assert _redact_event_payload(
        {
            "output": {
                "result": "ok",
                "api_token": "must-not-leak",
                "nested": {"password": "must-not-leak"},
            }
        }
    ) == {
        "output": {
            "result": "ok",
            "api_token": "[REDACTED]",
            "nested": {"password": "[REDACTED]"},
        }
    }


@pytest.mark.asyncio
async def test_stage_rejects_input_that_violates_business_contract() -> None:
    graph = _graph()
    stage = graph.nodes[1].stage
    assert stage is not None
    stage.input_schema = {
        "type": "object",
        "properties": {"invoice": {"type": "object"}},
        "required": ["invoice"],
    }

    async def emit(*_: Any) -> None:
        return None

    with pytest.raises(ValueError, match="input is invalid"):
        await WorkflowProductionExecutor(
            cast(CapabilityRuntimeClient, object())
        ).execute(
            run_id="run-1",
            request=_request(graph).model_copy(update={"input": {"invoice": "bad"}}),
            emit=emit,
        )
