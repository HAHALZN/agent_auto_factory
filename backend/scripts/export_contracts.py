from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from agent_contracts import (
    AgentRuntimeRequest,
    AgentRuntimeResult,
    AgentSessionView,
    CapabilityCatalogView,
    CapabilityPackageSpec,
    CapabilitySpec,
    DecisionBundle,
    ExecuteWorkflowRunRequest,
    ExecuteWorkflowSandboxRequest,
    GraphCandidateView,
    GraphCheckpointListView,
    GraphCheckpointStateView,
    GraphPatch,
    GraphRunEvent,
    GraphRunSnapshotView,
    GraphTopologyView,
    HumanTaskListView,
    HumanTaskSubmission,
    HumanTaskView,
    InvokePackagedCapabilityRequest,
    PackagedCapabilityResult,
    PlanningFeedback,
    RequirementContextRevision,
    ResumeGraphRunRequest,
    RiskDecision,
    SkillSpec,
    StageExecutionResult,
    SubmitDecisionBundleRequest,
    WorkflowDraft,
    WorkflowGraph,
    WorkflowGraphV3,
    WorkflowGraphV4,
    WorkflowReleaseView,
    WorkflowRunView,
    WorkflowSandboxRunView,
    WorkflowTemplateSpec,
)
from agent_runtime_service.main import app as agent_runtime_app
from algorithm_api.main import app as algorithm_app
from capability_worker.main import app as worker_app
from control_api.main import app as control_app
from pydantic import BaseModel
from runtime_api.main import app as runtime_app

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONTRACT_ROOT = PROJECT_ROOT / "contracts"

MODELS: dict[str, type[BaseModel]] = {
    "agent-runtime-request.v4": AgentRuntimeRequest,
    "agent-runtime-result.v4": AgentRuntimeResult,
    "agent-session.v2": AgentSessionView,
    "capability-catalog.v2": CapabilityCatalogView,
    "capability-package.v2": CapabilityPackageSpec,
    "capability-spec.v2": CapabilitySpec,
    "decision-bundle.v4": DecisionBundle,
    "decision-bundle-answer.v4": SubmitDecisionBundleRequest,
    "execute-workflow-run.v2": ExecuteWorkflowRunRequest,
    "execute-workflow-sandbox.v2": ExecuteWorkflowSandboxRequest,
    "graph-checkpoint-list.v3": GraphCheckpointListView,
    "graph-checkpoint-state.v3": GraphCheckpointStateView,
    "graph-candidate.v4": GraphCandidateView,
    "graph-patch.v4": GraphPatch,
    "graph-run-event.v3": GraphRunEvent,
    "graph-run-snapshot.v3": GraphRunSnapshotView,
    "graph-topology.v3": GraphTopologyView,
    "human-task-list.v1": HumanTaskListView,
    "human-task-submission.v1": HumanTaskSubmission,
    "human-task.v1": HumanTaskView,
    "stage-execution-result.v1": StageExecutionResult,
    "invoke-packaged-capability.v2": InvokePackagedCapabilityRequest,
    "packaged-capability-result.v2": PackagedCapabilityResult,
    "planning-feedback.v2": PlanningFeedback,
    "requirement-context.v2": RequirementContextRevision,
    "risk-decision.v2": RiskDecision,
    "resume-graph-run.v3": ResumeGraphRunRequest,
    "skill-spec.v2": SkillSpec,
    "workflow-draft.v2": WorkflowDraft,
    "workflow-graph.v2": WorkflowGraph,
    "workflow-graph.v3": WorkflowGraphV3,
    "workflow-graph.v4": WorkflowGraphV4,
    "workflow-release.v2": WorkflowReleaseView,
    "workflow-run.v2": WorkflowRunView,
    "workflow-sandbox-run.v2": WorkflowSandboxRunView,
    "workflow-template.v2": WorkflowTemplateSpec,
}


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
            CONTRACT_ROOT / "openapi" / "agent-runtime.json": _json(
                agent_runtime_app.openapi()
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


def _json(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    options = parser.parse_args()
    export(check=options.check)


if __name__ == "__main__":
    main()
