from __future__ import annotations

from types import SimpleNamespace
from typing import Any, cast

from agent_contracts import (
    CapabilityResolutionReport,
    ResourceRefV5,
    WorkflowGraphV5,
)
from algorithm_core import derive_capability_requirement, propose_execution_binding
from control_api.v5_resolution.gap_repository import CapabilityGapRepository

from backend.tests.unit.v5_p3_helpers import P2


def test_gap_projection_round_trips_the_frozen_contract() -> None:
    graph = WorkflowGraphV5.model_validate_json(
        (P2 / "multi-action-human-workflow.v5.json").read_text()
    )
    stage = next(node.stage for node in graph.nodes if node.kind == "STAGE")
    requirement = derive_capability_requirement(
        stage.flow.actions[0].contract,
        workflow_revision_ref=ResourceRefV5(
            id="11111111-1111-4111-8111-111111111111",
            version=1,
            content_sha256="a" * 64,
        ),
        stage_id=stage.id,
        non_functional_constraints={},
    )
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
    _, gap = propose_execution_binding(report)
    assert gap is not None
    row = cast(
        Any,
        SimpleNamespace(
            id=gap.id,
            dedupe_key=gap.dedupe_key,
            stage_id=gap.stage_id,
            action_id=gap.action_id,
            resolution_outcome=gap.resolution_outcome,
            human_covered=gap.human_covered,
            missing_reason=gap.missing_reason,
            expected_contract=gap.expected_contract,
            constraints=gap.constraints,
            priority=gap.priority,
            owner_id=gap.owner_id,
            version=gap.version,
            status=gap.status,
            resolution=gap.resolution,
        ),
    )
    projected = CapabilityGapRepository._contract(row, requirement)
    assert projected == gap
