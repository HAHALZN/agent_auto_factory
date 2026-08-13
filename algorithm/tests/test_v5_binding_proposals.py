from __future__ import annotations

from pathlib import Path

from agent_contracts import (
    CapabilityResolutionReport,
    ResourceRefV5,
    WorkflowGraphV5,
)
from algorithm_core import derive_capability_requirement, propose_execution_binding

ROOT = Path(__file__).resolve().parents[2]


def _requirement():
    graph = WorkflowGraphV5.model_validate_json(
        (ROOT / "tests/fixtures/top_down_v5/p2/multi-action-human-workflow.v5.json").read_text()
    )
    stage = next(node.stage for node in graph.nodes if node.kind == "STAGE")
    contract = stage.flow.actions[0].contract
    return derive_capability_requirement(
        contract,
        workflow_revision_ref=ResourceRefV5(
            id="11111111-1111-4111-8111-111111111111",
            version=1,
            content_sha256="a" * 64,
        ),
        stage_id=stage.id,
        non_functional_constraints={},
    )


def test_gap_does_not_replace_human_primary_binding() -> None:
    requirement = _requirement()
    report = CapabilityResolutionReport(
        requirement=requirement,
        outcome="HUMAN_COVERED",
        ordered_candidates=[],
        rejected_candidates=[],
        human_template_ref=ResourceRefV5(
            id="human.template.collect",
            version=1,
            content_sha256="b" * 64,
        ),
        gap_required=True,
        reason_codes=["no_compatible_provider"],
        content_sha256="c" * 64,
    )
    proposal, gap = propose_execution_binding(report)

    assert proposal.strategy == "HUMAN_PRIMARY"
    assert proposal.human_template_ref == report.human_template_ref
    assert proposal.capability_binding_refs == []
    assert proposal.resolution_outcome == "HUMAN_COVERED"
    assert gap is not None
    assert gap.human_covered is True
    assert proposal.capability_gap_ref is not None


def test_policy_blocked_is_non_confirmable_and_never_creates_a_gap() -> None:
    report = CapabilityResolutionReport(
        requirement=_requirement(),
        outcome="POLICY_BLOCKED",
        ordered_candidates=[],
        rejected_candidates=[{"reason_codes": ["policy_permission_denied"]}],
        human_template_ref=None,
        gap_required=False,
        reason_codes=["policy_permission_denied"],
        content_sha256="d" * 64,
    )
    proposal, gap = propose_execution_binding(report)
    assert proposal.resolution_outcome == "POLICY_BLOCKED"
    assert proposal.status == "PROPOSED"
    assert gap is None
