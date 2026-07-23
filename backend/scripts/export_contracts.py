from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from agent_contracts import (
    AlgorithmArtifactRef,
    AlgorithmTaskCallback,
    AlgorithmTaskError,
    AlgorithmTaskSignal,
    AlgorithmTaskView,
    ApprovalResolution,
    ApprovalView,
    ArtifactView,
    BuildView,
    BusinessTaskEventView,
    BusinessTaskView,
    CancelAlgorithmTaskRequest,
    CancelBusinessTaskRequest,
    CapabilityManifest,
    CapabilityResult,
    CreateBusinessTaskRequest,
    InvocationEnvelope,
    MRONJRecordInput,
    MRONJResult,
    MRONJTextInput,
    RequirementSpec,
    RequirementView,
    ReviewView,
    RunEvent,
    RunView,
    SolutionLock,
    SolutionManifest,
    SubmitAlgorithmTaskRequest,
    SubmitAlgorithmTaskResponse,
    ThreadView,
)
from agent_contracts.runtime import CreateRunRequest
from algorithm_api.main import app as algorithm_app
from builder_api.main import app as builder_app
from capability_worker.main import app as worker_app
from pydantic import BaseModel
from runtime_api.main import app as runtime_app
from task_api.main import app as task_app

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONTRACT_ROOT = PROJECT_ROOT / "contracts"

MODELS: dict[str, type[BaseModel]] = {
    "approval-resolution.v1": ApprovalResolution,
    "approval-view.v1": ApprovalView,
    "artifact-view.v1": ArtifactView,
    "algorithm-task-callback.v1": AlgorithmTaskCallback,
    "algorithm-task-error.v1": AlgorithmTaskError,
    "algorithm-task-signal.v1": AlgorithmTaskSignal,
    "algorithm-task-view.v1": AlgorithmTaskView,
    "algorithm-artifact-ref.v1": AlgorithmArtifactRef,
    "build-view.v1": BuildView,
    "capability-manifest.v1": CapabilityManifest,
    "capability-result.v1": CapabilityResult,
    "business-task-event.v1": BusinessTaskEventView,
    "business-task-view.v1": BusinessTaskView,
    "cancel-algorithm-task-request.v1": CancelAlgorithmTaskRequest,
    "cancel-business-task-request.v1": CancelBusinessTaskRequest,
    "create-business-task-request.v1": CreateBusinessTaskRequest,
    "create-run-request.v1": CreateRunRequest,
    "invocation-envelope.v1": InvocationEnvelope,
    "mronj-record-input.v1": MRONJRecordInput,
    "mronj-result.v1": MRONJResult,
    "mronj-text-input.v1": MRONJTextInput,
    "requirement-spec.v1": RequirementSpec,
    "requirement-view.v1": RequirementView,
    "review-view.v1": ReviewView,
    "run-event.v1": RunEvent,
    "run-view.v1": RunView,
    "solution-lock.v1": SolutionLock,
    "solution-manifest.v1": SolutionManifest,
    "submit-algorithm-task-request.v1": SubmitAlgorithmTaskRequest,
    "submit-algorithm-task-response.v1": SubmitAlgorithmTaskResponse,
    "thread-view.v1": ThreadView,
}


def render() -> dict[Path, str]:
    outputs = {
        CONTRACT_ROOT / "schemas" / f"{name}.json": _json(model.model_json_schema())
        for name, model in MODELS.items()
    }
    outputs.update(
        {
            CONTRACT_ROOT / "openapi" / "builder-api.json": _json(builder_app.openapi()),
            CONTRACT_ROOT / "openapi" / "runtime-api.json": _json(runtime_app.openapi()),
            CONTRACT_ROOT / "openapi" / "capability-worker.json": _json(worker_app.openapi()),
            CONTRACT_ROOT / "openapi" / "task-api.json": _json(task_app.openapi()),
            CONTRACT_ROOT / "openapi" / "algorithm-api.json": _json(algorithm_app.openapi()),
        }
    )
    return outputs


def export(*, check: bool) -> None:
    drift: list[str] = []
    for path, content in render().items():
        if check:
            if not path.exists() or path.read_text(encoding="utf-8") != content:
                drift.append(str(path.relative_to(PROJECT_ROOT)))
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    if drift:
        raise SystemExit("generated contract drift: " + ", ".join(drift))


def _json(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    options = parser.parse_args()
    export(check=options.check)


if __name__ == "__main__":
    main()
