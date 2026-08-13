"""Deterministically export the public V5 contracts and service OpenAPI files."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from agent_contracts import (
    ActionContract,
    ActionExecution,
    CapabilityDefinition,
    CapabilityGap,
    CapabilityProviderBinding,
    CapabilityRequirement,
    CapabilityResolutionReport,
    CreateReferenceDatasetV5Request,
    DatasetAdjudication,
    DatasetItem,
    DatasetReview,
    ExecutionBinding,
    ExecutionBindingProposal,
    ExecutionPlanSnapshot,
    HumanProviderTemplate,
    HumanTaskSubmissionV5,
    HumanTaskV5,
    Invocation,
    LockedProviderExecutionRequest,
    LockedProviderExecutionResult,
    ProcessCaptureEvent,
    ProcessMetricObservation,
    PromotionEvaluation,
    ProviderDefinition,
    ProviderExecutor,
    ReferenceDataset,
    ReferenceDatasetExportV5,
    RegistryImportRequest,
    RegistryItemV5,
    RegistryVersionV5,
    RuntimeDebuggerV5View,
    RuntimeEventV5,
    StageCheckpoint,
    StageFlowPatch,
    StageFlowSpec,
    WorkflowBuildCandidate,
    WorkflowBuildReview,
    WorkflowCandidateView,
    WorkflowCompileJobViewV5,
    WorkflowGraphV5,
    WorkflowPatch,
    WorkflowRevision,
)
from algorithm_api.main import app as algorithm_app
from capability_worker.main import app as worker_app
from control_api.main import app as control_app
from pydantic import BaseModel
from runtime_api.main import app as runtime_app

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONTRACT_ROOT = PROJECT_ROOT / "contracts"

MODELS: dict[str, type[BaseModel]] = {
    "action-contract.v5": ActionContract,
    "action-execution.v5": ActionExecution,
    "capability-definition.v5": CapabilityDefinition,
    "capability-gap.v5": CapabilityGap,
    "capability-provider-binding.v5": CapabilityProviderBinding,
    "capability-requirement.v5": CapabilityRequirement,
    "capability-resolution-report.v5": CapabilityResolutionReport,
    "create-reference-dataset.v5": CreateReferenceDatasetV5Request,
    "dataset-adjudication.v5": DatasetAdjudication,
    "dataset-item.v5": DatasetItem,
    "dataset-review.v5": DatasetReview,
    "execution-binding-proposal.v5": ExecutionBindingProposal,
    "execution-binding.v5": ExecutionBinding,
    "execution-plan-snapshot.v5": ExecutionPlanSnapshot,
    "human-provider-template.v5": HumanProviderTemplate,
    "human-task-submission.v5": HumanTaskSubmissionV5,
    "human-task.v5": HumanTaskV5,
    "invocation.v5": Invocation,
    "locked-provider-execution-request.v5": LockedProviderExecutionRequest,
    "locked-provider-execution-result.v5": LockedProviderExecutionResult,
    "process-capture-event.v5": ProcessCaptureEvent,
    "process-metric-observation.v5": ProcessMetricObservation,
    "promotion-evaluation.v5": PromotionEvaluation,
    "provider-definition.v5": ProviderDefinition,
    "provider-executor.v5": ProviderExecutor,
    "reference-dataset-export.v5": ReferenceDatasetExportV5,
    "reference-dataset.v5": ReferenceDataset,
    "registry-import.v5": RegistryImportRequest,
    "registry-item.v5": RegistryItemV5,
    "registry-version.v5": RegistryVersionV5,
    "runtime-debugger.v5": RuntimeDebuggerV5View,
    "runtime-event.v5": RuntimeEventV5,
    "stage-checkpoint.v5": StageCheckpoint,
    "stage-flow-patch.v5": StageFlowPatch,
    "stage-flow.v5": StageFlowSpec,
    "workflow-build-candidate.v5": WorkflowBuildCandidate,
    "workflow-build-review.v5": WorkflowBuildReview,
    "workflow-candidate-view.v5": WorkflowCandidateView,
    "workflow-compile-job.v5": WorkflowCompileJobViewV5,
    "workflow-graph.v5": WorkflowGraphV5,
    "workflow-patch.v5": WorkflowPatch,
    "workflow-revision.v5": WorkflowRevision,
}


def _json(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def render() -> dict[Path, str]:
    outputs = {
        CONTRACT_ROOT / "schemas" / f"{name}.json": _json(model.model_json_schema())
        for name, model in MODELS.items()
    }
    outputs.update(
        {
            CONTRACT_ROOT / "openapi" / "algorithm-api.json": _json(
                algorithm_app.openapi()
            ),
            CONTRACT_ROOT / "openapi" / "capability-worker.json": _json(
                worker_app.openapi()
            ),
            CONTRACT_ROOT / "openapi" / "control-api.json": _json(control_app.openapi()),
            CONTRACT_ROOT / "openapi" / "runtime-api.json": _json(runtime_app.openapi()),
        }
    )
    return outputs


def export(*, check: bool) -> None:
    expected = render()
    generated_roots = (CONTRACT_ROOT / "schemas", CONTRACT_ROOT / "openapi")
    actual = {
        path
        for root in generated_roots
        if root.exists()
        for path in root.glob("*.json")
    }
    stale = sorted(actual - set(expected))
    if check:
        drift = [
            path
            for path, content in expected.items()
            if not path.exists() or path.read_text(encoding="utf-8") != content
        ]
        drift.extend(stale)
        if drift:
            names = ", ".join(str(path.relative_to(PROJECT_ROOT)) for path in drift)
            raise SystemExit(f"generated contract drift: {names}")
        return
    for path in stale:
        path.unlink()
    for path, content in expected.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    options = parser.parse_args()
    export(check=options.check)


if __name__ == "__main__":
    main()
