import json
from pathlib import Path

from agent_contracts import WorkflowGraphV5
from agent_contracts.base import content_sha256
from workflow_core import validate_workflow_graph

ROOT = Path(__file__).resolve().parents[2] / "tests/fixtures/top_down_v5/p2"
FIXTURES = {
    "single-action-human-workflow.v5.json",
    "multi-action-human-workflow.v5.json",
    "human-gate-workflow.v5.json",
    "invalid-dataflow-workflow.v5.json",
}


def test_p2_manifest_covers_exactly_four_canonical_workflows() -> None:
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    assert {entry["path"] for entry in manifest["files"]} == FIXTURES
    assert manifest["generated_by_plan"] == "P2"
    assert len(manifest["foundation_commit"]) == 40
    for entry in manifest["files"]:
        payload = json.loads((ROOT / entry["path"]).read_text(encoding="utf-8"))
        assert entry["schema_id"] == payload["schema_version"]
        assert entry["content_sha256"] == content_sha256(payload)
        WorkflowGraphV5.model_validate(payload)


def test_only_invalid_dataflow_fixture_fails_semantic_validation() -> None:
    reports = {}
    for filename in sorted(FIXTURES):
        payload = json.loads((ROOT / filename).read_text(encoding="utf-8"))
        reports[filename] = validate_workflow_graph(WorkflowGraphV5.model_validate(payload))
    assert reports["invalid-dataflow-workflow.v5.json"].errors[0].code == (
        "ACTION_INPUT_UNSATISFIED"
    )
    assert all(
        report.valid
        for filename, report in reports.items()
        if not filename.startswith("invalid")
    )
