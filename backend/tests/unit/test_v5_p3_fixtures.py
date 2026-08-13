import json
from pathlib import Path

from agent_contracts import (
    ExecutionPlanSnapshot,
    WorkflowBuildCandidate,
    WorkflowReleaseV5,
)
from agent_contracts.base import content_sha256

ROOT = Path(__file__).resolve().parents[3] / "tests/fixtures/top_down_v5/p3"
EXPECTED = {
    "single-action-human-build-candidate.v5.json",
    "multi-action-human-build-candidate.v5.json",
    "human-gate-build-candidate.v5.json",
    "multi-action-human-snapshot.v5.json",
    "multi-action-human-release.v5.json",
}


def test_p3_manifest_and_contract_hashes_are_complete() -> None:
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["generated_by_plan"] == "P3"
    assert {entry["path"] for entry in manifest["files"]} == EXPECTED
    for entry in manifest["files"]:
        payload = json.loads((ROOT / entry["path"]).read_text(encoding="utf-8"))
        assert entry["schema_id"] == payload["schema_version"]
        assert entry["content_sha256"] == content_sha256(payload)
        if payload["schema_version"] == "workflow.build-candidate.v5":
            WorkflowBuildCandidate.model_validate(payload)
        elif payload["schema_version"] == "execution-plan.snapshot.v5":
            ExecutionPlanSnapshot.model_validate(payload)
        else:
            WorkflowReleaseV5.model_validate(payload)


def test_gate_candidate_and_snapshot_keep_gate_out_of_action_plans() -> None:
    gate = WorkflowBuildCandidate.model_validate_json(
        (ROOT / "human-gate-build-candidate.v5.json").read_text(encoding="utf-8")
    )
    snapshot = ExecutionPlanSnapshot.model_validate_json(
        (ROOT / "multi-action-human-snapshot.v5.json").read_text(encoding="utf-8")
    )
    assert gate.human_gate_ids == ["gate_approve_release"]
    assert "gate_approve_release" not in {item.action_id for item in gate.actions}
    assert all(item.strategy == "HUMAN_PRIMARY" for item in snapshot.action_plans)
