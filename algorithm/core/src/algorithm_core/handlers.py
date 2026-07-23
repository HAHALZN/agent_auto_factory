from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol

import jsonpatch  # type: ignore[import-untyped]
from agent_contracts import (
    BusinessTaskType,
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
from builtin_capabilities.executors import ExecutorRegistry, create_executor_registry
from builtin_capabilities.mronj.pipeline import run_text_consultation
from evaluation_engine import EvaluationEngine, EvaluationKind, EvaluationOutcome, Severity

from algorithm_core.manifest import build_mronj_manifest


@dataclass(frozen=True)
class AlgorithmExecutionContext:
    algorithm_task_id: str
    trace_id: str
    approved_nodes: frozenset[str] = frozenset()
    observer: AlgorithmExecutionObserver | None = None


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


class AlgorithmTaskHandler(Protocol):
    task_type: BusinessTaskType

    async def execute(
        self,
        context: AlgorithmExecutionContext,
        payload: object,
    ) -> AlgorithmTaskResult: ...


class ApprovalRequired(RuntimeError):
    def __init__(self, node_id: str, required_role: str) -> None:
        super().__init__(f"approval required for node {node_id}")
        self.node_id = node_id
        self.required_role = required_role


class PlanSolutionHandler:
    task_type = BusinessTaskType.PLAN_SOLUTION

    async def execute(
        self,
        context: AlgorithmExecutionContext,
        payload: object,
    ) -> AlgorithmTaskResult:
        del context
        request = PlanSolutionPayload.model_validate(payload)
        manifest = build_mronj_manifest(version=request.solution_version)
        return AlgorithmTaskResult(
            output={"manifest": manifest.model_dump(mode="json")},
        )


class ReviseSolutionHandler:
    task_type = BusinessTaskType.REVISE_SOLUTION

    async def execute(
        self,
        context: AlgorithmExecutionContext,
        payload: object,
    ) -> AlgorithmTaskResult:
        del context
        request = ReviseSolutionPayload.model_validate(payload)
        patch = _natural_language_patch(request.manifest, request.instruction)
        revised = SolutionManifest.model_validate(
            jsonpatch.JsonPatch(patch).apply(
                request.manifest.model_dump(mode="json"),
                in_place=False,
            )
        )
        return AlgorithmTaskResult(
            output={
                "manifest": revised.model_dump(mode="json"),
                "patch": patch,
            }
        )


class EvaluateSolutionHandler:
    task_type = BusinessTaskType.EVALUATE_SOLUTION

    async def execute(
        self,
        context: AlgorithmExecutionContext,
        payload: object,
    ) -> AlgorithmTaskResult:
        del context
        request = EvaluateSolutionPayload.model_validate(payload)
        result = run_text_consultation(
            message=(
                "lung cancer patient taking bevacizumab, recently had a tooth extraction "
                "that failed to heal and revealed bone exposure."
            ),
            manifest_sha256=content_sha256(request.manifest),
            solution_version=request.manifest.version,
        )
        report = EvaluationEngine().build_report(
            [
                EvaluationOutcome(
                    case_id="mronj.reference-case",
                    kind=EvaluationKind.DETERMINISTIC_REGRESSION,
                    passed=result.risk_assessment.overall_risk_level in {"high", "very_high"},
                    severity=Severity.HIGH,
                    message="reference case must identify elevated MRONJ risk",
                    actual=result.model_dump(mode="json"),
                )
            ]
        )
        return AlgorithmTaskResult(
            output={
                "evaluation_report": report.model_dump(mode="json"),
                "sample_result": result.model_dump(mode="json"),
            }
        )


class RunSolutionHandler:
    task_type = BusinessTaskType.RUN_SOLUTION

    def __init__(self, executors: ExecutorRegistry | None = None) -> None:
        self.executors = executors or create_executor_registry()
        self.compiler = RuntimeGraphCompiler()

    async def execute(
        self,
        context: AlgorithmExecutionContext,
        payload: object,
    ) -> AlgorithmTaskResult:
        request = RunSolutionPayload.model_validate(payload)

        async def invoke(node: ManifestNode, state: JsonObject) -> JsonObject:
            if node.approval.required and node.id not in context.approved_nodes:
                raise ApprovalRequired(node.id, node.approval.role)
            if context.observer is not None:
                await context.observer.step_started(node, state)
            executor = self.executors.require(node.capability.id)
            try:
                output = await executor(state)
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
        return AlgorithmTaskResult(output=public_result)


def create_handler_registry() -> Mapping[BusinessTaskType, AlgorithmTaskHandler]:
    handlers: list[AlgorithmTaskHandler] = [
        PlanSolutionHandler(),
        ReviseSolutionHandler(),
        EvaluateSolutionHandler(),
        RunSolutionHandler(),
    ]
    return {handler.task_type: handler for handler in handlers}


def _natural_language_patch(
    manifest: SolutionManifest,
    instruction: str,
) -> list[dict[str, object]]:
    for index, node in enumerate(manifest.nodes):
        if node.id in instruction and ("超时" in instruction or "timeout" in instruction.lower()):
            match = re.search(r"(\d{1,4})\s*(?:秒|seconds?|s)?", instruction)
            if match:
                timeout = int(match.group(1))
                if not 1 <= timeout <= 3600:
                    raise ValueError("node timeout must be between 1 and 3600 seconds")
                return [
                    {
                        "op": "replace",
                        "path": f"/nodes/{index}/timeout_seconds",
                        "value": timeout,
                    }
                ]
    description = re.search(r"(?:描述|description)\s*[:：]\s*(.+)", instruction, re.I)
    if description:
        return [
            {
                "op": "replace",
                "path": "/description",
                "value": description.group(1).strip(),
            }
        ]
    raise ValueError("instruction cannot be mapped to a constrained manifest edit")
