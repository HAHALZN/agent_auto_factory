from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

import httpx
from agent_contracts import (
    AgentRuntimeRequest,
    AgentRuntimeResult,
    CapabilityPackageSpec,
    CapabilitySpec,
    ConstrainedAgentSpec,
    ExecuteWorkflowRunRequest,
    GraphRunEvent,
    GraphRunEventsView,
    HumanTaskRequest,
    InvokePackagedCapabilityRequest,
    PackagedCapabilityResult,
    ProviderResolutionCandidate,
    SkillSpec,
    StageExecutionMode,
    StageExecutionPolicy,
    StageFailureAction,
    StageFailureCategory,
    WorkflowNode,
    WorkflowNodeKind,
    WorkflowNodeRef,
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
from algorithm_core import StageProviderResolver
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from workflow_core import ExecutionPolicyEvaluator

from runtime_api.graph import LangGraphWorkflowCompiler
from runtime_api.human_tasks import validate_contract_object, validate_stage_output

RunEventSink = Callable[
    [str, WorkflowRunStatus, Any | None, JsonObject],
    Awaitable[None],
]
CheckpointSink = Callable[[str, JsonObject], Awaitable[None]]
StageAttemptSink = Callable[[str, JsonObject], Awaitable[None]]
CancellationProbe = Callable[[], Awaitable[bool]]
HumanTaskDispatcher = Callable[[Any, HumanTaskRequest, int], Awaitable[str]]
_SENSITIVE_EVENT_PARTS = (
    "secret",
    "token",
    "password",
    "authorization",
    "api_key",
    "apikey",
)


class WorkflowPaused(RuntimeError):
    def __init__(self, node: Any) -> None:
        self.node = node
        super().__init__(f"workflow is waiting for human input at node {node.id}")


class WorkflowWaitingExternal(RuntimeError):
    def __init__(self, node: Any, task_id: str) -> None:
        self.node = node
        self.task_id = task_id
        super().__init__(f"workflow is waiting for external task {task_id} at node {node.id}")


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
        attempt: int = 1,
        timeout_seconds: int = 120,
    ) -> PackagedCapabilityResult:
        if node.ref is None:
            raise ValueError(f"executable node {node.id} has no versioned reference")
        # Stable per run/node so a reclaimed durable job cannot repeat a side effect
        # merely because the runtime process died after the remote call returned.
        invocation_id = _capability_invocation_id(
            run_id=run_id,
            node=node,
            package=package,
            attempt=attempt,
        )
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
            attempt=attempt,
        )
        timeout = float(timeout_seconds)
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=min(5.0, timeout))
        ) as client:
            response = await client.post(
                f"{self.settings.capability_worker_base_url.rstrip('/')}"
                "/internal/v2/package-invocations",
                headers={"Authorization": f"Bearer {token}"},
                json=request.model_dump(mode="json"),
            )
        response.raise_for_status()
        return PackagedCapabilityResult.model_validate(response.json())


class AgentRuntimeClient:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def invoke(
        self,
        *,
        run_id: str,
        stage: object,
        candidate: ProviderResolutionCandidate,
        value: JsonObject,
        timeout_seconds: int,
    ) -> PackagedCapabilityResult:
        from agent_contracts import BusinessStageSpec

        if candidate.agent_spec is None:
            raise ValueError("agent provider candidate has no constrained Agent spec")
        request = AgentRuntimeRequest(
            run_id=run_id,
            stage=BusinessStageSpec.model_validate(stage),
            agent=ConstrainedAgentSpec.model_validate(candidate.agent_spec),
            input=value,
            production=True,
        )
        async with httpx.AsyncClient(timeout=float(timeout_seconds)) as client:
            response = await client.post(
                f"{self.settings.agent_runtime_base_url.rstrip('/')}"
                "/internal/v4/agent-providers/execute",
                json=request.model_dump(mode="json"),
            )
        response.raise_for_status()
        result = AgentRuntimeResult.model_validate(response.json())
        delegation = (
            HumanTaskRequest(
                objective=request.stage.objective,
                instructions=result.reason or request.stage.objective,
                input=value,
                partial_result=result.partial_result,
                output_schema=request.stage.output_schema,
                acceptance_policy=request.stage.acceptance_policy,
            )
            if result.status == "DELEGATION_REQUIRED"
            else None
        )
        return PackagedCapabilityResult(
            invocation_id=f"{run_id}:{request.stage.id}:agent",
            status=(
                "SUCCEEDED"
                if result.status == "SUCCEEDED"
                else "DELEGATION_REQUIRED"
                if result.status == "DELEGATION_REQUIRED"
                else "FAILED"
            ),
            output=result.output or result.partial_result,
            error=result.reason,
            failure_category=(
                StageFailureCategory.CAPABILITY_FAILURE
                if result.status == "FAILED"
                else None
            ),
            delegation_request=delegation,
        )


class WorkflowProductionExecutor:
    """Execute a published V2 graph through the same compiler used by sandbox."""

    def __init__(
        self,
        capability_runtime: CapabilityRuntimeClient,
        agent_runtime: AgentRuntimeClient | None = None,
    ) -> None:
        self.capability_runtime = capability_runtime
        self.agent_runtime = agent_runtime
        self.compiler = LangGraphWorkflowCompiler()
        self.provider_resolver = StageProviderResolver()

    async def execute(
        self,
        *,
        run_id: str,
        request: ExecuteWorkflowRunRequest,
        emit: RunEventSink,
        checkpoint: JsonObject | None = None,
        persist_checkpoint: CheckpointSink | None = None,
        persist_stage_attempt: StageAttemptSink | None = None,
        is_cancelled: CancellationProbe | None = None,
        dispatch_human_task: HumanTaskDispatcher | None = None,
    ) -> JsonObject:
        _validate_execution_request(request)
        fixed_refs = {
            (ref.id, ref.version)
            for node in request.graph.nodes
            if (ref := getattr(node, "ref", None)) is not None
        }
        package_by_ref = _package_index(
            request.packages,
            required_refs=(
                None
                if request.graph.schema_version == "workflow.graph.v2"
                else fixed_refs
            ),
        )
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
        stage_task_ids = dict(checkpoint_state.get("stage_task_ids") or {})
        stage_task_requests = dict(checkpoint_state.get("stage_task_requests") or {})
        human_task_results = dict(checkpoint_state.get("human_task_results") or {})
        stage_attempt_results = dict(
            checkpoint_state.get("stage_attempt_results") or {}
        )

        async def save(node_id: str, output: JsonObject) -> None:
            completed_nodes[node_id] = output
            if persist_checkpoint is not None:
                await persist_checkpoint(node_id, output)

        async def invoke(node: Any, state: JsonObject) -> JsonObject:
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
            kind = str(node.kind).upper()
            if kind in {"ROUTER", "JOIN"}:
                await emit("node.succeeded", WorkflowRunStatus.RUNNING, node, {})
                return state
            if kind in {"HUMAN_TASK", "HUMAN_GATE"}:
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
            if kind == "BUSINESS_STAGE":
                return await self._execute_business_stage(
                    run_id=run_id,
                    request=request,
                    node=node,
                    state=state,
                    packages=request.packages,
                    emit=emit,
                    save=save,
                    stage_task_ids=stage_task_ids,
                    stage_task_requests=stage_task_requests,
                    human_task_results=human_task_results,
                    stage_attempt_results=stage_attempt_results,
                    dispatch_human_task=dispatch_human_task,
                    persist_stage_attempt=persist_stage_attempt,
                    is_cancelled=is_cancelled,
                )
            ref = getattr(node, "ref", None)
            if ref is None:
                raise ValueError(f"node {node.id} has no package reference")
            package = package_by_ref.get((ref.id, ref.version))
            if package is None:
                raise KeyError(f"no package resolves {ref.id}@{ref.version}")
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

    async def _execute_business_stage(
        self,
        *,
        run_id: str,
        request: ExecuteWorkflowRunRequest,
        node: Any,
        state: JsonObject,
        packages: list[CapabilityPackageSpec],
        emit: RunEventSink,
        save: CheckpointSink,
        stage_task_ids: dict[str, object],
        stage_task_requests: dict[str, object],
        human_task_results: dict[str, object],
        stage_attempt_results: dict[str, object],
        dispatch_human_task: HumanTaskDispatcher | None,
        persist_stage_attempt: StageAttemptSink | None,
        is_cancelled: CancellationProbe | None,
    ) -> JsonObject:
        stage = node.stage
        if stage is None:
            raise ValueError(f"business stage {node.id} has no stage contract")
        raw_overrides = request.graph.metadata.get("stage_policy_overrides")
        if isinstance(raw_overrides, dict):
            raw_override = raw_overrides.get(stage.id)
            if isinstance(raw_override, dict) and isinstance(raw_override.get("policy"), dict):
                stage = stage.model_copy(
                    update={
                        "execution_policy": StageExecutionPolicy.model_validate(
                            raw_override["policy"]
                        )
                    }
                )
                node = node.model_copy(update={"stage": stage})
        input_errors = validate_contract_object(state, schema=stage.input_schema)
        if input_errors:
            raise ValueError(
                f"business stage {stage.id} input is invalid: "
                + "; ".join(input_errors)
            )
        task_id = stage_task_ids.get(node.id)
        if isinstance(task_id, str):
            submitted = human_task_results.get(task_id)
            if isinstance(submitted, dict):
                raw_task_request = stage_task_requests.get(node.id)
                task_request = (
                    HumanTaskRequest.model_validate(raw_task_request)
                    if isinstance(raw_task_request, dict)
                    else None
                )
                if task_request is not None and task_request.delegation_depth > 0:
                    return await self._resume_delegated_agent(
                        run_id=run_id,
                        request=request,
                        node=node,
                        state=state,
                        submitted=submitted,
                        delegated=task_request,
                        packages=packages,
                        emit=emit,
                        save=save,
                        dispatch_human_task=dispatch_human_task,
                        stage_attempt_results=stage_attempt_results,
                        persist_stage_attempt=persist_stage_attempt,
                    )
                standard_output = _normalize_stage_output(submitted)
                errors = validate_stage_output(
                    standard_output,
                    output_schema=stage.output_schema,
                    acceptance_policy=stage.acceptance_policy,
                )
                if errors:
                    raise ValueError(
                        "completed human task has invalid output: " + "; ".join(errors)
                    )
                await emit(
                    "stage.succeeded",
                    WorkflowRunStatus.RUNNING,
                    node,
                    {
                        "task_id": task_id,
                        "provider_type": "human",
                        "raw_output": submitted,
                        "output": standard_output,
                    },
                )
                await save(node.id, standard_output)
                return {**state, **standard_output}
            raise WorkflowWaitingExternal(node, task_id)

        policy = stage.execution_policy
        if policy.mode is StageExecutionMode.HUMAN:
            return await self._dispatch_stage_task(
                node=node,
                state=state,
                partial_result={},
                sequence=0,
                dispatcher=dispatch_human_task,
            )

        resolution = self.provider_resolver.resolve(
            stage=stage,
            packages=packages,
            state=state,
            actor_permissions=frozenset(request.actor_permissions),
        )
        await emit(
            "stage.providers_resolved",
            WorkflowRunStatus.RUNNING,
            node,
            {"resolution": resolution.model_dump(mode="json")},
        )
        package_by_id = {(item.id, item.version): item for item in packages}
        attempt = 0
        candidate_index = 0
        total_estimated_cost = 0.0
        partial_result: JsonObject = {}
        last_error = "no eligible automation provider"
        if not resolution.candidates:
            policy_rejections = _policy_blocking_rejections(resolution.rejected)
            if policy_rejections:
                reasons = sorted(
                    {
                        str(reason)
                        for item in policy_rejections
                        for reason in item.get("reasons", [])
                    }
                )
                last_error = "provider rejected by Stage policy: " + ", ".join(reasons)
                await emit(
                    "stage.provider_failed",
                    WorkflowRunStatus.RUNNING,
                    node,
                    {
                        "attempt": 1,
                        "failure_category": StageFailureCategory.POLICY_FAILURE.value,
                        "error": last_error,
                        "rejected_candidates": policy_rejections,
                    },
                )
                raise PermissionError(last_error)
            no_capability_action = policy.failure_actions.get(
                StageFailureCategory.NO_CAPABILITY,
                StageFailureAction.DISPATCH_HUMAN_TASK,
            )
            if (
                no_capability_action is StageFailureAction.DISPATCH_HUMAN_TASK
                and _allows_human_dispatch(policy.mode)
            ):
                return await self._dispatch_stage_task(
                    node=node,
                    state=state,
                    partial_result={},
                    sequence=0,
                    dispatcher=dispatch_human_task,
                    failure_reason=last_error,
                )
            raise RuntimeError(f"business stage {stage.id} failed: {last_error}")
        while (
            candidate_index < len(resolution.candidates)
            and attempt < policy.max_automation_attempts
        ):
            if is_cancelled is not None and await is_cancelled():
                raise WorkflowCancelled("workflow run was cancelled")
            candidate = resolution.candidates[candidate_index]
            package = (
                package_by_id[(candidate.package_id, candidate.package_version)]
                if candidate.provider_type != "agent"
                else None
            )
            capability = (
                _package_member(
                    package,
                    member_id=candidate.capability_id,
                    version=candidate.capability_version,
                )
                if package is not None
                else None
            )
            attempt += 1
            projected_cost = total_estimated_cost + (
                capability.risk.estimated_cost if capability is not None else 0
            )
            if policy.max_total_cost is not None and projected_cost > policy.max_total_cost:
                last_error = "stage automation cost budget was exhausted"
                await emit(
                    "stage.provider_failed",
                    WorkflowRunStatus.RUNNING,
                    node,
                    {
                        "attempt": attempt,
                        "provider": candidate.model_dump(mode="json"),
                        "failure_category": StageFailureCategory.POLICY_FAILURE.value,
                        "error": last_error,
                    },
                )
                raise PermissionError(last_error)
            total_estimated_cost = projected_cost
            selected_node = WorkflowNode(
                id=node.id,
                kind=WorkflowNodeKind.CAPABILITY,
                ref=WorkflowNodeRef(
                    id=candidate.capability_id,
                    version=candidate.capability_version,
                    content_sha256=candidate.capability_sha256,
                ),
            )
            await emit(
                "stage.provider_selected",
                WorkflowRunStatus.RUNNING,
                node,
                {
                    "attempt": attempt,
                    "runtime_dependency_snapshot": candidate.model_dump(mode="json"),
                    "rejected_candidates": resolution.rejected,
                },
            )
            result = _cached_stage_attempt(
                stage_attempt_results,
                node_id=node.id,
                attempt=attempt,
                provider=candidate,
            )
            if result is None:
                try:
                    if candidate.provider_type == "agent":
                        if self.agent_runtime is None:
                            raise RuntimeError("agent-runtime client is not configured")
                        result = await self.agent_runtime.invoke(
                            run_id=run_id,
                            stage=stage,
                            candidate=candidate,
                            value=state,
                            timeout_seconds=policy.provider_timeout_seconds,
                        )
                    else:
                        if package is None:
                            raise RuntimeError("direct provider package is missing")
                        result = await self.capability_runtime.invoke(
                            workspace_id=request.workspace_id,
                            run_id=run_id,
                            node=selected_node,
                            package=package,
                            value=state,
                            attempt=attempt,
                            timeout_seconds=policy.provider_timeout_seconds,
                        )
                except (httpx.HTTPStatusError, httpx.RequestError) as exc:
                    result = _transport_failure_result(
                        exc,
                        invocation_id=f"{run_id}:{node.id}:{attempt}",
                    )
                await _cache_stage_attempt(
                    stage_attempt_results,
                    node_id=node.id,
                    attempt=attempt,
                    provider=candidate,
                    result=result,
                    persist=persist_stage_attempt,
                )
            if result.status == "DELEGATION_REQUIRED":
                if not policy.allow_agent_delegation:
                    raise PermissionError("stage policy forbids agent human delegation")
                delegated = HumanTaskRequest.model_validate(result.delegation_request or {})
                if delegated.delegation_depth >= policy.max_delegation_depth:
                    raise PermissionError("stage delegation depth limit was reached")
                await emit(
                    "stage.delegation_required",
                    WorkflowRunStatus.RUNNING,
                    node,
                    {
                        "attempt": attempt,
                        "provider": candidate.model_dump(mode="json"),
                        "raw_output": result.output,
                    },
                )
                return await self._dispatch_stage_task(
                    node=node,
                    state=state,
                    partial_result=result.output,
                    sequence=delegated.delegation_depth + 1,
                    dispatcher=dispatch_human_task,
                    delegated=delegated,
                    resume_context={
                        "provider": candidate.model_dump(mode="json"),
                        "attempt": attempt,
                    },
                )
            if result.status == "SUCCEEDED":
                partial_result = result.output
                standard_output = _normalize_stage_output(result.output)
                errors = validate_stage_output(
                    standard_output,
                    output_schema=stage.output_schema,
                    acceptance_policy=stage.acceptance_policy,
                )
                if not errors and policy.mode is not StageExecutionMode.ASSISTED:
                    await emit(
                        "stage.succeeded",
                        WorkflowRunStatus.RUNNING,
                        node,
                        {
                            "attempt": attempt,
                            "provider": candidate.model_dump(mode="json"),
                            "metrics": result.metrics,
                            "raw_output": result.output,
                            "output": standard_output,
                        },
                    )
                    await save(node.id, standard_output)
                    return {**state, **standard_output}
                last_error = "; ".join(errors) or "assisted execution requires human completion"
                category = StageFailureCategory.QUALITY_FAILURE
            else:
                last_error = result.error or "capability invocation failed"
                try:
                    category = StageFailureCategory(
                        result.failure_category or StageFailureCategory.CAPABILITY_FAILURE.value
                    )
                except ValueError:
                    category = StageFailureCategory.CAPABILITY_FAILURE
            await emit(
                "stage.provider_failed",
                WorkflowRunStatus.RUNNING,
                node,
                {
                    "attempt": attempt,
                    "provider": candidate.model_dump(mode="json"),
                    "failure_category": category.value,
                    "error": last_error,
                    "raw_output": partial_result,
                },
            )
            action = policy.failure_actions.get(
                category,
                StageFailureAction.FAIL_STAGE,
            )
            if action is StageFailureAction.FAIL_STAGE:
                error_type = (
                    PermissionError
                    if category is StageFailureCategory.POLICY_FAILURE
                    else RuntimeError
                )
                raise error_type(
                    f"business stage {stage.id} provider failed: {last_error}"
                )
            if action is StageFailureAction.DISPATCH_HUMAN_TASK:
                if _allows_human_dispatch(policy.mode):
                    return await self._dispatch_stage_task(
                        node=node,
                        state=state,
                        partial_result=partial_result,
                        sequence=0,
                        dispatcher=dispatch_human_task,
                        failure_reason=last_error,
                    )
                raise RuntimeError(
                    f"business stage {stage.id} does not allow human fallback: {last_error}"
                )
            if action is StageFailureAction.TRY_NEXT_PROVIDER:
                candidate_index += 1

        if policy.mode in {
            StageExecutionMode.ASSISTED,
            StageExecutionMode.AUTO_WITH_HUMAN_FALLBACK,
        }:
            return await self._dispatch_stage_task(
                node=node,
                state=state,
                partial_result=partial_result,
                sequence=0,
                dispatcher=dispatch_human_task,
                failure_reason=last_error,
            )
        raise RuntimeError(f"business stage {stage.id} failed: {last_error}")

    async def _resume_delegated_agent(
        self,
        *,
        run_id: str,
        request: ExecuteWorkflowRunRequest,
        node: Any,
        state: JsonObject,
        submitted: JsonObject,
        delegated: HumanTaskRequest,
        packages: list[CapabilityPackageSpec],
        emit: RunEventSink,
        save: CheckpointSink,
        dispatch_human_task: HumanTaskDispatcher | None,
        stage_attempt_results: dict[str, object],
        persist_stage_attempt: StageAttemptSink | None,
    ) -> JsonObject:
        if node.stage is None:
            raise ValueError("delegated Agent resume requires a Business Stage")
        raw_provider = delegated.resume_context.get("provider")
        if not isinstance(raw_provider, dict):
            raise ValueError("delegated Agent resume has no Provider snapshot")
        provider = ProviderResolutionCandidate.model_validate(raw_provider)
        package = next(
            item
            for item in packages
            if item.id == provider.package_id and item.version == provider.package_version
        )
        member = _package_member(
            package,
            member_id=provider.capability_id,
            version=provider.capability_version,
        )
        selected_node = node.model_copy(
            update={
                "ref": WorkflowNodeRef(
                    id=provider.capability_id,
                    version=provider.capability_version,
                    content_sha256=provider.capability_sha256,
                ),
                "stage": None,
            }
        )
        attempt = int(delegated.resume_context.get("attempt") or 1) + delegated.delegation_depth
        result = _cached_stage_attempt(
            stage_attempt_results,
            node_id=node.id,
            attempt=attempt,
            provider=provider,
        )
        if result is None:
            spent_cost = _cached_stage_estimated_cost(
                stage_attempt_results,
                node_id=node.id,
            )
            projected_cost = spent_cost + member.risk.estimated_cost
            max_cost = node.stage.execution_policy.max_total_cost
            if max_cost is not None and projected_cost > max_cost:
                raise PermissionError("stage automation cost budget was exhausted")
            try:
                result = await self.capability_runtime.invoke(
                    workspace_id=request.workspace_id,
                    run_id=run_id,
                    node=selected_node,
                    package=package,
                    value={**state, "delegation_result": submitted},
                    attempt=attempt,
                    timeout_seconds=node.stage.execution_policy.provider_timeout_seconds,
                )
            except (httpx.HTTPStatusError, httpx.RequestError) as exc:
                result = _transport_failure_result(
                    exc,
                    invocation_id=f"{run_id}:{node.id}:{attempt}",
                )
            await _cache_stage_attempt(
                stage_attempt_results,
                node_id=node.id,
                attempt=attempt,
                provider=provider,
                result=result,
                persist=persist_stage_attempt,
            )
        if result.status == "DELEGATION_REQUIRED":
            next_request = HumanTaskRequest.model_validate(result.delegation_request or {})
            next_depth = delegated.delegation_depth + 1
            if next_depth > node.stage.execution_policy.max_delegation_depth:
                raise PermissionError("stage delegation depth limit was reached")
            await emit(
                "stage.delegation_required",
                WorkflowRunStatus.RUNNING,
                node,
                {
                    "attempt": attempt,
                    "provider": provider.model_dump(mode="json"),
                    "raw_output": result.output,
                },
            )
            return await self._dispatch_stage_task(
            node=node,
                state=state,
                partial_result=result.output,
                sequence=next_depth,
                dispatcher=dispatch_human_task,
                delegated=next_request,
                resume_context={
                    "provider": provider.model_dump(mode="json"),
                    "attempt": attempt,
                },
            )
        standard_output = _normalize_stage_output(result.output)
        errors = (
            validate_stage_output(
                standard_output,
                output_schema=node.stage.output_schema,
                acceptance_policy=node.stage.acceptance_policy,
            )
            if result.status == "SUCCEEDED"
            else [result.error or "delegated Agent failed after Human Task"]
        )
        if errors:
            if node.stage.execution_policy.mode in {
                StageExecutionMode.ASSISTED,
                StageExecutionMode.AUTO_WITH_HUMAN_FALLBACK,
            }:
                return await self._dispatch_stage_task(
                    node=node,
                    state=state,
                    partial_result={**result.output, "agent_errors": errors},
                    sequence=delegated.delegation_depth + 1,
                    dispatcher=dispatch_human_task,
                )
            raise RuntimeError("delegated Agent failed: " + "; ".join(errors))
        await emit(
            "stage.succeeded",
            WorkflowRunStatus.RUNNING,
            node,
            {
                "attempt": attempt,
                "provider": provider.model_dump(mode="json"),
                "raw_output": result.output,
                "output": standard_output,
                "delegation_completed": True,
            },
        )
        await save(node.id, standard_output)
        return {**state, **standard_output}

    @staticmethod
    async def _dispatch_stage_task(
        *,
        node: Any,
        state: JsonObject,
        partial_result: JsonObject,
        sequence: int,
        dispatcher: HumanTaskDispatcher | None,
        delegated: HumanTaskRequest | None = None,
        resume_context: JsonObject | None = None,
        failure_reason: str | None = None,
    ) -> JsonObject:
        if dispatcher is None or node.stage is None:
            raise RuntimeError("business stage requires a configured Human Task dispatcher")
        stage = node.stage
        template = stage.human_task_template
        task_request = (
            delegated.model_copy(
                update={
                    "delegation_depth": sequence,
                    "resume_context": resume_context or delegated.resume_context,
                    "partial_result": {**delegated.partial_result, **partial_result},
                }
            )
            if delegated is not None
            else HumanTaskRequest(
                objective=stage.objective,
                instructions=(template.instructions if template else stage.objective),
                input=state,
                partial_result={
                    **partial_result,
                    **({"automation_failure": failure_reason} if failure_reason else {}),
                },
                output_schema=stage.output_schema,
                acceptance_policy=stage.acceptance_policy,
                deadline_seconds=template.deadline_seconds if template else None,
                # A non-delegated task completes the Stage directly. Its durable
                # dispatch sequence may be non-zero after an Agent fallback, but
                # it must not trigger the Agent resume protocol.
                delegation_depth=0,
                resume_context=resume_context or {},
            )
        )
        task_id = await dispatcher(node, task_request, sequence)
        raise WorkflowWaitingExternal(node, task_id)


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
            payload=_redact_event_payload(payload),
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
            waiting_task_id=str(run.waiting_task_id) if run.waiting_task_id else None,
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
        (ref.id, ref.version, ref.content_sha256)
        for node in request.graph.nodes
        if (ref := getattr(node, "ref", None)) is not None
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
    if request.graph.schema_version == "workflow.graph.v2":
        if package_refs != package_lock:
            raise ValueError("release package lock does not match resolved Capability Packages")
    else:
        resolved = set(package_refs)
        missing_locked = sorted(set(package_lock) - resolved)
        if missing_locked:
            raise ValueError("runtime Catalog Snapshot is missing a locked Capability Package")
        invalid_dynamic = sorted(
            f"{item.id}@{item.version}"
            for item in request.packages
            if item.status.value not in {"verified", "stable"}
        )
        if invalid_dynamic:
            raise PermissionError(
                "runtime Catalog Snapshot contains non-executable packages: "
                + ", ".join(invalid_dynamic)
            )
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
    *,
    required_refs: set[tuple[str, str]] | None = None,
) -> dict[tuple[str, str], CapabilityPackageSpec]:
    index: dict[tuple[str, str], CapabilityPackageSpec] = {}
    for package in packages:
        if package.status.value not in {"verified", "stable"}:
            continue
        for member in package.capabilities:
            key = (member.id, member.version)
            if required_refs is not None and key not in required_refs:
                continue
            if key in index:
                raise ValueError(f"multiple packages resolve {member.id}@{member.version}")
            index[key] = package
        for skill in package.skills:
            key = (skill.id, skill.version)
            if required_refs is not None and key not in required_refs:
                continue
            if key in index:
                raise ValueError(f"multiple packages resolve {skill.id}@{skill.version}")
            index[key] = package
    return index


def _cached_stage_attempt(
    stage_attempt_results: dict[str, object],
    *,
    node_id: str,
    attempt: int,
    provider: ProviderResolutionCandidate,
) -> PackagedCapabilityResult | None:
    raw_node = stage_attempt_results.get(node_id)
    if not isinstance(raw_node, dict):
        return None
    raw_attempt = raw_node.get(str(attempt))
    if not isinstance(raw_attempt, dict):
        return None
    raw_provider = raw_attempt.get("provider")
    raw_result = raw_attempt.get("result")
    if not isinstance(raw_provider, dict) or not isinstance(raw_result, dict):
        return None
    cached_provider = ProviderResolutionCandidate.model_validate(raw_provider)
    if (
        cached_provider.capability_id != provider.capability_id
        or cached_provider.capability_version != provider.capability_version
        or cached_provider.capability_sha256 != provider.capability_sha256
        or cached_provider.package_id != provider.package_id
        or cached_provider.package_version != provider.package_version
        or cached_provider.package_sha256 != provider.package_sha256
    ):
        return None
    return PackagedCapabilityResult.model_validate(raw_result)


def _policy_blocking_rejections(
    rejected: list[JsonObject],
) -> list[JsonObject]:
    policy_reasons = {
        "missing_permissions",
        "side_effect",
        "data_classes",
        "external_transfer",
        "approval_required",
        "failure_impact",
    }
    blockers: list[JsonObject] = []
    for item in rejected:
        raw_reasons = item.get("reasons")
        reasons = (
            {str(reason) for reason in raw_reasons}
            if isinstance(raw_reasons, list)
            else set()
        )
        if reasons and reasons.issubset(policy_reasons):
            blockers.append(item)
    return blockers


def _cached_stage_estimated_cost(
    stage_attempt_results: dict[str, object],
    *,
    node_id: str,
) -> float:
    raw_node = stage_attempt_results.get(node_id)
    if not isinstance(raw_node, dict):
        return 0.0
    total = 0.0
    for raw_attempt in raw_node.values():
        if not isinstance(raw_attempt, dict):
            continue
        raw_provider = raw_attempt.get("provider")
        if not isinstance(raw_provider, dict):
            continue
        raw_risk = raw_provider.get("risk")
        profile = raw_risk.get("profile") if isinstance(raw_risk, dict) else None
        estimated = profile.get("estimated_cost") if isinstance(profile, dict) else None
        if isinstance(estimated, (int, float)) and not isinstance(estimated, bool):
            total += float(estimated)
    return total


def _normalize_stage_output(raw_output: JsonObject) -> JsonObject:
    """Create an isolated standard-output value before validation/checkpointing."""
    return dict(raw_output)


async def _cache_stage_attempt(
    stage_attempt_results: dict[str, object],
    *,
    node_id: str,
    attempt: int,
    provider: ProviderResolutionCandidate,
    result: PackagedCapabilityResult,
    persist: StageAttemptSink | None,
) -> None:
    raw_node = stage_attempt_results.get(node_id)
    node_attempts = dict(raw_node) if isinstance(raw_node, dict) else {}
    node_attempts[str(attempt)] = {
        "provider": provider.model_dump(mode="json"),
        "result": result.model_dump(mode="json"),
    }
    stage_attempt_results[node_id] = node_attempts
    if persist is not None:
        await persist(node_id, node_attempts)


def _capability_invocation_id(
    *,
    run_id: str,
    node: WorkflowNode,
    package: CapabilityPackageSpec,
    attempt: int,
) -> UUID:
    if node.ref is None:
        raise ValueError(f"executable node {node.id} has no versioned reference")
    return uuid5(
        NAMESPACE_URL,
        ":".join(
            [
                "agent-factory",
                run_id,
                node.id,
                package.id,
                package.version,
                package.content_sha256,
                node.ref.id,
                node.ref.version,
                str(attempt),
            ]
        ),
    )


def _package_member(
    package: CapabilityPackageSpec,
    *,
    member_id: str,
    version: str,
) -> CapabilitySpec | SkillSpec:
    capability = next(
        (
            item
            for item in package.capabilities
            if item.id == member_id and item.version == version
        ),
        None,
    )
    if capability is not None:
        return capability
    skill = next(
        (
            item
            for item in package.skills
            if item.id == member_id and item.version == version
        ),
        None,
    )
    if skill is not None:
        return skill
    raise KeyError(f"package member disappeared: {member_id}@{version}")


def _allows_human_dispatch(mode: StageExecutionMode) -> bool:
    return mode in {
        StageExecutionMode.HUMAN,
        StageExecutionMode.ASSISTED,
        StageExecutionMode.AUTO_WITH_HUMAN_FALLBACK,
    }


def _transport_failure_result(
    exc: httpx.HTTPStatusError | httpx.RequestError,
    *,
    invocation_id: str,
) -> PackagedCapabilityResult:
    if isinstance(exc, httpx.HTTPStatusError):
        status_code = exc.response.status_code
        if status_code in {401, 403}:
            category = StageFailureCategory.POLICY_FAILURE
        elif status_code >= 500 or status_code == 429:
            category = StageFailureCategory.TRANSIENT_FAILURE
        else:
            category = StageFailureCategory.CAPABILITY_FAILURE
    else:
        category = StageFailureCategory.TRANSIENT_FAILURE
    return PackagedCapabilityResult(
        invocation_id=invocation_id,
        status="FAILED",
        error=str(exc)[:2_000] or type(exc).__name__,
        failure_category=category.value,
    )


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


def _redact_event_payload(payload: JsonObject) -> JsonObject:
    def visit(value: object, key: str = "") -> object:
        if any(part in key.casefold() for part in _SENSITIVE_EVENT_PARTS):
            return "[REDACTED]"
        if isinstance(value, dict):
            return {str(name): visit(item, str(name)) for name, item in value.items()}
        if isinstance(value, list):
            return [visit(item) for item in value]
        return value

    return {str(key): visit(value, str(key)) for key, value in payload.items()}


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
        "run.waiting_external",
        "stage.providers_resolved",
        "stage.provider_selected",
        "stage.provider_failed",
        "stage.delegation_required",
        "stage.succeeded",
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
