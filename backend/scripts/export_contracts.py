from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from agent_contracts import (
    AgentSessionView,
    CapabilityCatalogView,
    CapabilityPackageSpec,
    CapabilitySpec,
    ExecuteWorkflowRunRequest,
    ExecuteWorkflowSandboxRequest,
    GraphCheckpointListView,
    GraphCheckpointStateView,
    GraphRunEvent,
    GraphRunSnapshotView,
    GraphTopologyView,
    InvokePackagedCapabilityRequest,
    PackagedCapabilityResult,
    PlanningFeedback,
    RequirementContextRevision,
    ResumeGraphRunRequest,
    RiskDecision,
    SkillSpec,
    WorkflowDraft,
    WorkflowGraph,
    WorkflowReleaseView,
    WorkflowRunView,
    WorkflowSandboxRunView,
    WorkflowTemplateSpec,
)
from algorithm_api.main import app as algorithm_app
from capability_worker.main import app as worker_app
from control_api.main import app as control_app
from pydantic import BaseModel
from runtime_api.main import app as runtime_app

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONTRACT_ROOT = PROJECT_ROOT / "contracts"

MODELS: dict[str, type[BaseModel]] = {
    "agent-session.v2": AgentSessionView,
    "capability-catalog.v2": CapabilityCatalogView,
    "capability-package.v2": CapabilityPackageSpec,
    "capability-spec.v2": CapabilitySpec,
    "execute-workflow-run.v2": ExecuteWorkflowRunRequest,
    "execute-workflow-sandbox.v2": ExecuteWorkflowSandboxRequest,
    "graph-checkpoint-list.v3": GraphCheckpointListView,
    "graph-checkpoint-state.v3": GraphCheckpointStateView,
    "graph-run-event.v3": GraphRunEvent,
    "graph-run-snapshot.v3": GraphRunSnapshotView,
    "graph-topology.v3": GraphTopologyView,
    "invoke-packaged-capability.v2": InvokePackagedCapabilityRequest,
    "packaged-capability-result.v2": PackagedCapabilityResult,
    "planning-feedback.v2": PlanningFeedback,
    "requirement-context.v2": RequirementContextRevision,
    "risk-decision.v2": RiskDecision,
    "resume-graph-run.v3": ResumeGraphRunRequest,
    "skill-spec.v2": SkillSpec,
    "workflow-draft.v2": WorkflowDraft,
    "workflow-graph.v2": WorkflowGraph,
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
