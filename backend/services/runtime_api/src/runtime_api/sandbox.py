from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from agent_contracts import (
    CapabilityPackageSpec,
    ExecuteWorkflowSandboxRequest,
    WorkflowNode,
    WorkflowNodeKind,
    WorkflowNodeRef,
    WorkflowSandboxNodeRun,
    WorkflowSandboxRunView,
)
from agent_contracts.base import JsonObject
from algorithm_core import StageProviderResolver
from workflow_core import ExecutionPolicyEvaluator

from runtime_api.graph import LangGraphWorkflowCompiler
from runtime_api.v2_runs import CapabilityRuntimeClient


class SandboxExecutionError(ValueError):
    pass


class WorkflowSandboxExecutor:
    """Execute a Draft through the production compiler with a sandbox resolver."""

    def __init__(self, capability_runtime: CapabilityRuntimeClient | None = None) -> None:
        self.compiler = LangGraphWorkflowCompiler()
        self.capability_runtime = capability_runtime
        self.provider_resolver = StageProviderResolver()

    async def execute(
        self,
        request: ExecuteWorkflowSandboxRequest,
    ) -> WorkflowSandboxRunView:
        if request.mode == "referenced_capabilities" and self.capability_runtime is None:
            raise SandboxExecutionError(
                "referenced_capabilities mode requires a version-pinned sandbox package resolver"
            )
        started_at = datetime.now(UTC)
        run_id = str(uuid4())
        node_runs: list[WorkflowSandboxNodeRun] = []
        draft = request.draft
        entrypoint = draft.graph.entrypoints[0]
        if request.mode == "referenced_capabilities":
            policy = ExecutionPolicyEvaluator().evaluate(
                graph=draft.graph,
                packages=request.packages,
                risk_decisions=draft.risk_decisions,
                actor_permissions=frozenset(request.actor_permissions),
            )
            if not policy.allowed:
                return WorkflowSandboxRunView(
                    id=run_id,
                    draft_id=draft.id,
                    workspace_id=request.workspace_id,
                    mode=request.mode,
                    status="FAILED",
                    input=request.input,
                    validation_errors=policy.errors,
                    started_at=started_at,
                    finished_at=datetime.now(UTC),
                )
        missing_inputs = sorted(
            set(entrypoint.input_schema.get("required") or []) - set(request.input)
        )
        if missing_inputs:
            return WorkflowSandboxRunView(
                id=run_id,
                draft_id=draft.id,
                workspace_id=request.workspace_id,
                mode=request.mode,
                status="FAILED",
                input=request.input,
                validation_errors=[
                    f"sandbox input is missing required fields: {', '.join(missing_inputs)}"
                ],
                started_at=started_at,
                finished_at=datetime.now(UTC),
            )

        async def invoke(node: Any, state: JsonObject) -> JsonObject:
            try:
                output = (
                    _mock_output(node, state)
                    if request.mode == "contract_mock"
                    else await self._invoke_referenced(node, state, request, run_id)
                )
                node_runs.append(
                    WorkflowSandboxNodeRun(
                        node_id=node.id,
                        capability_id=(ref.id if (ref := getattr(node, "ref", None)) else None),
                        status="SUCCEEDED",
                        input_fields=sorted(state),
                        output_fields=sorted(set(output) - set(state)),
                    )
                )
                return output
            except Exception as exc:
                node_runs.append(
                    WorkflowSandboxNodeRun(
                        node_id=node.id,
                        capability_id=(ref.id if (ref := getattr(node, "ref", None)) else None),
                        status="FAILED",
                        input_fields=sorted(state),
                        error=str(exc),
                    )
                )
                raise

        try:
            compiled = self.compiler.compile(
                workflow=draft.graph,
                entrypoint=entrypoint.id,
                invoker=invoke,
                available_fact_keys=frozenset(draft.requirement_bindings.values()),
            )
            output = await compiled.ainvoke(dict(request.input))
            required_outputs = set(entrypoint.output_schema.get("required") or [])
            missing_outputs = sorted(required_outputs - set(output))
            validation_errors = (
                [f"sandbox output is missing required fields: {', '.join(missing_outputs)}"]
                if missing_outputs
                else []
            )
            return WorkflowSandboxRunView(
                id=run_id,
                draft_id=draft.id,
                workspace_id=request.workspace_id,
                mode=request.mode,
                status="FAILED" if validation_errors else "SUCCEEDED",
                input=request.input,
                output=output,
                node_runs=node_runs,
                validation_errors=validation_errors,
                started_at=started_at,
                finished_at=datetime.now(UTC),
            )
        except Exception as exc:
            return WorkflowSandboxRunView(
                id=run_id,
                draft_id=draft.id,
                workspace_id=request.workspace_id,
                mode=request.mode,
                status="FAILED",
                input=request.input,
                node_runs=node_runs,
                validation_errors=[str(exc)],
                started_at=started_at,
                finished_at=datetime.now(UTC),
            )

    async def _invoke_referenced(
        self,
        node: Any,
        state: JsonObject,
        request: ExecuteWorkflowSandboxRequest,
        run_id: str,
    ) -> JsonObject:
        if str(node.kind).upper() == "BUSINESS_STAGE":
            if node.stage is None or self.capability_runtime is None:
                raise SandboxExecutionError("business stage has no executable runtime")
            resolution = self.provider_resolver.resolve(
                stage=node.stage,
                packages=request.packages,
                state=state,
                actor_permissions=frozenset(request.actor_permissions),
            )
            if not resolution.candidates:
                return _mock_output(node, state)
            candidate = resolution.candidates[0]
            package = next(
                item
                for item in request.packages
                if item.id == candidate.package_id and item.version == candidate.package_version
            )
            if candidate.provider_type == "agent":
                return _mock_output(node, state)
            selected = WorkflowNode(
                id=node.id,
                kind=WorkflowNodeKind.CAPABILITY,
                ref=WorkflowNodeRef(
                    id=candidate.capability_id,
                    version=candidate.capability_version,
                    content_sha256=candidate.capability_sha256,
                ),
            )
            result = await self.capability_runtime.invoke(
                workspace_id=request.workspace_id,
                run_id=run_id,
                node=selected,
                package=package,
                value=state,
                sandbox=True,
            )
            if result.status != "SUCCEEDED":
                raise SandboxExecutionError(
                    result.error or f"sandbox business stage {node.id} failed"
                )
            return {**state, **result.output}
        if getattr(node, "ref", None) is None or self.capability_runtime is None:
            return state
        package = _resolve_package(request.packages, node)
        required_permissions = _required_permissions(package, node)
        missing = sorted(required_permissions - set(request.actor_permissions))
        if missing:
            raise PermissionError(
                f"sandbox node {node.id} requires missing permissions: {', '.join(missing)}"
            )
        result = await self.capability_runtime.invoke(
            workspace_id=request.workspace_id,
            run_id=run_id,
            node=node,
            package=package,
            value=state,
            sandbox=True,
        )
        if result.status != "SUCCEEDED":
            raise SandboxExecutionError(result.error or f"sandbox node {node.id} failed")
        return {**state, **result.output}


def _mock_output(node: Any, state: JsonObject) -> JsonObject:
    stage = getattr(node, "stage", None)
    output_schema = stage.output_schema if stage is not None else node.output_schema
    properties = output_schema.get("properties") or {}
    if not isinstance(properties, dict):
        raise SandboxExecutionError(f"node {node.id} has an invalid output schema")
    update: JsonObject = {}
    for name, raw_schema in properties.items():
        schema = raw_schema if isinstance(raw_schema, dict) else {}
        update[str(name)] = _example_value(schema, field_name=str(name))
    return {**state, **update}


def _example_value(schema: JsonObject, *, field_name: str) -> object:
    if "const" in schema:
        return schema["const"]
    examples = schema.get("examples")
    if isinstance(examples, list) and examples:
        return examples[0]
    if "default" in schema:
        return schema["default"]
    value_type = schema.get("type")
    if value_type == "boolean":
        return True
    if value_type in {"number", "integer"}:
        return 1
    if value_type == "array":
        return []
    if value_type == "object":
        return {}
    return f"sandbox:{field_name}"


def _resolve_package(
    packages: list[CapabilityPackageSpec],
    node: WorkflowNode,
) -> CapabilityPackageSpec:
    assert node.ref is not None
    matches = [
        package
        for package in packages
        if any(
            item.id == node.ref.id and item.version == node.ref.version
            for item in package.capabilities
        )
        or any(
            item.id == node.ref.id and item.version == node.ref.version
            for item in package.skills
        )
    ]
    if len(matches) != 1:
        raise SandboxExecutionError(
            f"sandbox node {node.id} must resolve to exactly one Capability Package"
        )
    return matches[0]


def _required_permissions(
    package: CapabilityPackageSpec,
    node: WorkflowNode,
) -> set[str]:
    assert node.ref is not None
    for capability in package.capabilities:
        if capability.id == node.ref.id and capability.version == node.ref.version:
            return set(capability.risk.required_permissions)
    for skill in package.skills:
        if skill.id == node.ref.id and skill.version == node.ref.version:
            return set(skill.risk.required_permissions)
    raise SandboxExecutionError(f"package member disappeared for node {node.id}")
