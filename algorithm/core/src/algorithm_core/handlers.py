from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol, cast

from agent_contracts import (
    AlgorithmArtifactRef,
    BusinessTaskType,
    DesignSolutionPayload,
    EvaluateSolutionPayload,
    PlanSolutionPayload,
    ReviseSolutionPayload,
    RunSolutionPayload,
    SolutionManifest,
    content_sha256,
)
from agent_contracts.base import JsonObject
from agent_contracts.solutions import ManifestNode
from algorithm_runtime_engine import RuntimeGraphCompiler
from builtin_capabilities.catalog import builtin_manifests
from builtin_capabilities.executors import ExecutorRegistry, create_executor_registry
from builtin_capabilities.mronj.pipeline import run_text_consultation
from builtin_capabilities.runtime import (
    CapabilityExecutionContext,
    CapabilityExecutionResult,
    MemoryWorkspaceArtifactStore,
    WorkspaceArtifactStore,
)
from evaluation_engine import EvaluationEngine, EvaluationKind, EvaluationOutcome, Severity

from algorithm_core.adaptive import AdaptiveAgentExecutor, DecisionProvider
from algorithm_core.catalog import CapabilityCatalog
from algorithm_core.customization import CustomerCustomizationEngine
from algorithm_core.delivery import DeliveryClosureResolver, RuntimeClassifier
from algorithm_core.design import (
    DesignSolutionGraph,
    evaluate_requirement_readiness,
)
from algorithm_core.editing import GraphCommandCompiler, commands_from_instruction
from algorithm_core.errors import ApprovalRequired
from algorithm_core.planning import PlanningModel, WorkflowPlanner
from algorithm_core.validation import ManifestValidationError


@dataclass(frozen=True)
class AlgorithmExecutionContext:
    algorithm_task_id: str
    trace_id: str
    workspace_id: str | None = None
    permissions: frozenset[str] = frozenset()
    approved_nodes: frozenset[str] = frozenset()
    observer: AlgorithmExecutionObserver | None = None
    artifact_workspace: WorkspaceArtifactStore | None = None
    model_gateway: object | None = None
    resolved_secrets: dict[str, str] = field(default_factory=dict)


class AlgorithmExecutionObserver(Protocol):
    async def step_started(self, node: ManifestNode, input: JsonObject) -> None: ...

    async def step_succeeded(
        self,
        node: ManifestNode,
        output: JsonObject,
    ) -> None: ...

    async def step_failed(self, node: ManifestNode, error: Exception) -> None: ...


@dataclass(frozen=True)
class AlgorithmTaskResult:
    output: JsonObject
    metrics: dict[str, float] = field(default_factory=dict)
    artifacts: list[AlgorithmArtifactRef] = field(default_factory=list)


class AlgorithmTaskHandler(Protocol):
    task_type: BusinessTaskType

    async def execute(
        self,
        context: AlgorithmExecutionContext,
        payload: object,
    ) -> AlgorithmTaskResult: ...


class PlanSolutionHandler:
    task_type = BusinessTaskType.PLAN_SOLUTION

    def __init__(
        self,
        catalog: CapabilityCatalog,
        *,
        planning_model: PlanningModel | None = None,
    ) -> None:
        self.planner = WorkflowPlanner(catalog, model=planning_model)

    async def execute(
        self,
        context: AlgorithmExecutionContext,
        payload: object,
    ) -> AlgorithmTaskResult:
        request = PlanSolutionPayload.model_validate(payload)
        manifest, intent = await self.planner.build(
            request.requirement,
            solution_version=request.solution_version,
            workspace_id=context.workspace_id,
        )
        return AlgorithmTaskResult(
            output={
                "manifest": manifest.model_dump(mode="json"),
                "intent": intent.model_dump(mode="json"),
            },
        )


class DesignSolutionHandler:
    task_type = BusinessTaskType.DESIGN_SOLUTION

    def __init__(
        self,
        catalog: CapabilityCatalog,
        *,
        planning_model: PlanningModel | None = None,
    ) -> None:
        self.design_graph = DesignSolutionGraph(
            catalog,
            planning_model=planning_model,
        )
        self.customization = CustomerCustomizationEngine(catalog)

    async def execute(
        self,
        context: AlgorithmExecutionContext,
        payload: object,
    ) -> AlgorithmTaskResult:
        request = DesignSolutionPayload.model_validate(payload)
        if request.customization_request is not None:
            if request.manifest is None or request.customization_request_id is None:
                raise ValueError(
                    "customization design tasks require manifest and customization_request_id"
                )
            decision, proposal = self.customization.analyze(
                request_id=request.customization_request_id,
                workspace_id=context.workspace_id or "default",
                request=request.customization_request,
                manifest=request.manifest,
            )
            readiness = evaluate_requirement_readiness(
                request.requirement,
                proposal.manifest,
                self.design_graph.validator,
            )
            return AlgorithmTaskResult(
                output={
                    "assistant_message": decision.rationale,
                    "requirement": request.requirement.model_dump(mode="json"),
                    "questions": [],
                    "readiness": readiness.model_dump(mode="json"),
                    "proposal": proposal.model_dump(mode="json"),
                    "execution_plan": None,
                    "customization_decision": decision.model_dump(mode="json"),
                }
            )
        result = await self.design_graph.execute(request)
        return AlgorithmTaskResult(output=result.model_dump(mode="json"))


class ReviseSolutionHandler:
    task_type = BusinessTaskType.REVISE_SOLUTION

    def __init__(
        self,
        catalog: CapabilityCatalog,
        *,
        planning_model: PlanningModel | None = None,
    ) -> None:
        self.catalog = catalog
        self.planning_model = planning_model
        self.compiler = GraphCommandCompiler(catalog)

    async def execute(
        self,
        context: AlgorithmExecutionContext,
        payload: object,
    ) -> AlgorithmTaskResult:
        request = ReviseSolutionPayload.model_validate(payload)
        candidates = self.catalog.retrieve(
            query=request.instruction,
            workspace_id=context.workspace_id,
        )
        commands = list(request.commands)
        validation_errors: list[str] | None = None
        for attempt in range(3):
            if not commands:
                commands = (
                    await self.planning_model.edit(
                        request.manifest,
                        request.instruction,
                        request.selected_node_ids,
                        candidates,
                        validation_errors,
                    )
                    if self.planning_model is not None
                    else commands_from_instruction(
                        request.manifest,
                        request.instruction,
                        selected_node_ids=request.selected_node_ids,
                    )
                )
            try:
                revised, patch, affected = self.compiler.apply(request.manifest, commands)
                _require_edit_scope(
                    request.manifest,
                    affected,
                    selected_node_ids=request.selected_node_ids,
                    instruction=request.instruction,
                )
                break
            except (ManifestValidationError, ValueError) as exc:
                if self.planning_model is None or attempt >= 2 or request.commands:
                    raise
                validation_errors = (
                    exc.errors if isinstance(exc, ManifestValidationError) else [str(exc)]
                )
                commands = []
        else:
            raise ValueError("graph edit could not be repaired")
        return AlgorithmTaskResult(
            output={
                "base_revision": request.base_revision,
                "manifest": revised.model_dump(mode="json"),
                "commands": [command.model_dump(mode="json") for command in commands],
                "patch": patch,
                "affected_nodes": affected,
                "change_summary": [
                    f"{len(commands)} graph command(s)",
                    f"{len(affected)} node(s) affected",
                ],
                "validation": {
                    "valid": True,
                    "errors": [],
                    "warnings": [],
                },
            }
        )


class EvaluateSolutionHandler:
    task_type = BusinessTaskType.EVALUATE_SOLUTION

    def __init__(self, catalog: CapabilityCatalog) -> None:
        self.classifier = RuntimeClassifier(catalog)
        self.delivery = DeliveryClosureResolver(catalog)

    async def execute(
        self,
        context: AlgorithmExecutionContext,
        payload: object,
    ) -> AlgorithmTaskResult:
        del context
        request = EvaluateSolutionPayload.model_validate(payload)
        outcomes = [
            EvaluationOutcome(
                case_id="manifest.contract",
                kind=EvaluationKind.CONTRACT,
                passed=True,
                severity=Severity.CRITICAL,
                message="manifest passed deterministic algorithm validation",
            )
        ]
        sample_result: JsonObject = {}
        if any(node.capability.id.startswith("mronj.") for node in request.manifest.nodes):
            result = run_text_consultation(
                message=(
                    "lung cancer patient taking bevacizumab, recently had a tooth extraction "
                    "that failed to heal and revealed bone exposure."
                ),
                manifest_sha256=content_sha256(request.manifest),
                solution_version=request.manifest.version,
            )
            sample_result = result.model_dump(mode="json")
            outcomes.append(
                EvaluationOutcome(
                    case_id="mronj.reference-case",
                    kind=EvaluationKind.DETERMINISTIC_REGRESSION,
                    passed=result.risk_assessment.overall_risk_level in {"high", "very_high"},
                    severity=Severity.HIGH,
                    message="reference case must identify elevated MRONJ risk",
                    actual=result.model_dump(mode="json"),
                )
            )
        report = EvaluationEngine().build_report(outcomes)
        execution_plan = self.classifier.classify(request.manifest)
        solution_lock, delivery_manifest = self.delivery.resolve(request.manifest)
        return AlgorithmTaskResult(
            output={
                "evaluation_report": report.model_dump(mode="json"),
                "sample_result": sample_result,
                "execution_plan": execution_plan.model_dump(mode="json"),
                "solution_lock": solution_lock.model_dump(mode="json"),
                "delivery_manifest": delivery_manifest.model_dump(mode="json"),
            }
        )


class RunSolutionHandler:
    task_type = BusinessTaskType.RUN_SOLUTION

    def __init__(
        self,
        executors: ExecutorRegistry | None = None,
        *,
        catalog: CapabilityCatalog | None = None,
        decision_provider: DecisionProvider | None = None,
    ) -> None:
        self.executors = executors or create_executor_registry()
        self.catalog = catalog or CapabilityCatalog(builtin_manifests())
        self.adaptive = AdaptiveAgentExecutor(
            catalog=self.catalog,
            executors=self.executors,
            decision_provider=decision_provider,
        )
        self.compiler = RuntimeGraphCompiler()

    async def execute(
        self,
        context: AlgorithmExecutionContext,
        payload: object,
    ) -> AlgorithmTaskResult:
        request = RunSolutionPayload.model_validate(payload)
        artifact_workspace = context.artifact_workspace or MemoryWorkspaceArtifactStore(
            context.workspace_id or "default",
            context.algorithm_task_id,
        )
        capability_context = CapabilityExecutionContext(
            workspace_id=context.workspace_id or "default",
            run_id=context.algorithm_task_id,
            invocation_id=context.trace_id,
            artifact_workspace=artifact_workspace,
            model_gateway=context.model_gateway,
            resolved_secrets=context.resolved_secrets,
        )
        produced_artifacts: list[AlgorithmArtifactRef] = []
        capability_metrics: dict[str, float] = {}
        capability_warnings: list[str] = []

        async def invoke(node: ManifestNode, state: JsonObject) -> JsonObject:
            if node.approval.required and node.id not in context.approved_nodes:
                raise ApprovalRequired(node.id, node.approval.role)
            if node.capability.id == "control.dynamic-agent":
                return await self.adaptive.execute(
                    parent_node=node,
                    state=state,
                    approved_nodes=context.approved_nodes,
                    observer=context.observer,
                    capability_context=capability_context,
                )
            if context.observer is not None:
                await context.observer.step_started(node, state)
            capability = self.catalog.require(node.capability.id, node.capability.version)
            executor = self.executors.require(capability.executor_ref)
            try:
                execution_state = dict(state)
                if node.config:
                    execution_state["config"] = node.config
                if node.resource_bindings:
                    execution_state["_resource_bindings"] = {
                        slot: resource.model_dump(mode="json")
                        for slot, resource in node.resource_bindings.items()
                    }
                execution = cast(
                    CapabilityExecutionResult,
                    await executor(capability_context, execution_state),
                )
                output = execution.output
                produced_artifacts.extend(execution.artifacts)
                capability_warnings.extend(execution.warnings)
                for metric, value in execution.metrics.items():
                    capability_metrics[metric] = capability_metrics.get(metric, 0.0) + value
            except Exception as exc:
                if context.observer is not None:
                    await context.observer.step_failed(node, exc)
                raise
            if context.observer is not None:
                await context.observer.step_succeeded(node, output)
            return output

        graph = self.compiler.compile(
            manifest=request.manifest,
            entrypoint=request.entrypoint,
            invoker=invoke,
        )
        initial_state = dict(request.input)
        initial_state["_resolved_resources"] = dict(request.resolved_resources)
        initial_state.setdefault(
            "provenance",
            {
                "manifest_sha256": content_sha256(request.manifest),
                "solution_version": request.manifest.version,
                "ruleset_version": "1.0.0",
                "prompt_versions": [
                    f"{item.id}@{item.version}" for item in request.manifest.prompt_refs
                ],
                "model_profile": (
                    f"{request.manifest.model_profile_refs[0].id}@"
                    f"{request.manifest.model_profile_refs[0].version}"
                    if request.manifest.model_profile_refs
                    else None
                ),
            },
        )
        result = await graph.ainvoke(initial_state)
        public_result = result.get("result", result)
        if not isinstance(public_result, dict):
            raise ValueError("algorithm graph output must be an object")
        if capability_warnings and "deterministic_digest" not in public_result:
            public_result.setdefault("warnings", [])
            if isinstance(public_result["warnings"], list):
                public_result["warnings"].extend(capability_warnings)
        return AlgorithmTaskResult(
            output=public_result,
            metrics=capability_metrics,
            artifacts=produced_artifacts,
        )


def create_handler_registry(
    *,
    planning_model: PlanningModel | None = None,
    decision_provider: DecisionProvider | None = None,
    executors: ExecutorRegistry | None = None,
) -> Mapping[BusinessTaskType, AlgorithmTaskHandler]:
    catalog = CapabilityCatalog(builtin_manifests())
    executor_registry = executors or create_executor_registry()
    handlers: list[AlgorithmTaskHandler] = [
        DesignSolutionHandler(catalog, planning_model=planning_model),
        PlanSolutionHandler(catalog, planning_model=planning_model),
        ReviseSolutionHandler(catalog, planning_model=planning_model),
        EvaluateSolutionHandler(catalog),
        RunSolutionHandler(
            executor_registry,
            catalog=catalog,
            decision_provider=decision_provider,
        ),
    ]
    return {handler.task_type: handler for handler in handlers}


def _require_edit_scope(
    manifest: SolutionManifest,
    affected_nodes: list[str],
    *,
    selected_node_ids: list[str],
    instruction: str,
) -> None:
    if not selected_node_ids or any(
        marker in instruction.lower() for marker in ("全局", "整个流程", "global", "whole workflow")
    ):
        return
    allowed = set(selected_node_ids)
    for edge in manifest.edges:
        if edge.source in allowed:
            allowed.add(edge.target)
        if edge.target in allowed:
            allowed.add(edge.source)
    existing = {node.id for node in manifest.nodes}
    outside = set(affected_nodes) & existing - allowed
    if outside:
        raise ValueError(f"edit exceeds selected-node scope: {sorted(outside)}")
