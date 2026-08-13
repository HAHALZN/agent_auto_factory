from __future__ import annotations

import json
from pathlib import Path

import pytest
from agent_contracts import (
    ActionExecutionStrategy,
    LockedProviderExecutionRequest,
    LockedProviderResources,
    ResolutionOutcome,
    ResourceRefV5,
    resource_content_sha256,
)
from control_api.v5_automatic_snapshot import locked_candidates_from_proposal
from control_api.v5_release_compiler import compile_execution_snapshot

from backend.tests.unit.v5_p3_helpers import confirmed_candidate, workflow_revision

MULTI = "multi-action-human-workflow.v5.json"
ROOT = Path(__file__).resolve().parents[3]


def _automatic_proposal(*, outcome: str = "EXACT_MATCH", assisted: bool = False):
    human = confirmed_candidate(MULTI).actions[0].proposal
    envelope = json.loads(
        (
            ROOT
            / "contracts/fixtures/v5/foundation/locked-provider-execution.v5.json"
        ).read_text()
    )
    request = LockedProviderExecutionRequest.model_validate(envelope["request"])
    policy_ref = ResourceRefV5(
        id="governance.automatic", version=1, content_sha256="1" * 64
    )
    binding_ref = request.candidate.capability_binding_ref
    assert binding_ref is not None
    candidate = request.candidate.model_copy(
        update={
            "ordinal": 0,
            "governance_policy_ref": policy_ref,
            "input_adapter_ref": (
                ResourceRefV5(id="adapter.input", version=1, content_sha256="5" * 64)
                if outcome == "ADAPTABLE"
                else None
            ),
            "output_adapter_ref": (
                ResourceRefV5(id="adapter.output", version=1, content_sha256="6" * 64)
                if outcome == "ADAPTABLE"
                else None
            ),
            "prompt_ref": (
                ResourceRefV5(id="prompt.collect", version=1, content_sha256="7" * 64)
                if outcome == "COMPOSABLE"
                else None
            ),
            "model_route_ref": (
                ResourceRefV5(id="model.route", version=1, content_sha256="8" * 64)
                if outcome == "COMPOSABLE"
                else None
            ),
            "timeout_seconds": 30,
            "max_attempts": 2,
            "max_cost": 1,
        }
    )
    resources = LockedProviderResources(
        stage_id=human.stage_id,
        action_id=human.action_id,
        candidate_ordinal=0,
        capability=request.capability,
        provider=request.provider,
        binding=request.binding,
        executor=request.executor,
    )
    proposal = human.model_copy(
        update={
            "strategy": ActionExecutionStrategy(
                "AGENT_WITH_HUMAN_FALLBACK"
                if outcome == "COMPOSABLE"
                else "HUMAN_ASSISTED"
                if assisted
                else "AUTO_WITH_HUMAN_FALLBACK"
            ),
            "capability_binding_refs": [binding_ref],
            "fallback_order": [0],
            "limits": {
                "locked_candidates": [candidate.model_dump(mode="json")],
                "locked_provider_resources": [resources.model_dump(mode="json")],
            },
            "governance_policy_ref": policy_ref,
            "resolution_outcome": ResolutionOutcome(outcome),
            "content_hash": "0" * 64,
        }
    )
    return proposal.model_copy(
        update={"content_hash": resource_content_sha256(proposal)}
    )


@pytest.mark.parametrize("outcome", ["EXACT_MATCH", "ADAPTABLE", "COMPOSABLE"])
def test_complete_automatic_lock_is_accepted(outcome: str) -> None:
    proposal = _automatic_proposal(outcome=outcome)
    locked = locked_candidates_from_proposal(proposal)
    assert [item.ordinal for item in locked] == [0]


def test_compiler_publishes_exact_automatic_locks_without_a_catalog() -> None:
    candidate = confirmed_candidate(MULTI)
    proposal = _automatic_proposal()
    action = candidate.actions[0].model_copy(
        update={
            "proposal": proposal,
            "coverage": ResolutionOutcome.EXACT_MATCH,
        }
    )
    automatic = candidate.model_copy(
        update={"actions": [action, *candidate.actions[1:]], "content_hash": "0" * 64}
    )
    automatic = automatic.model_copy(
        update={"content_hash": resource_content_sha256(automatic)}
    )

    snapshot = compile_execution_snapshot(
        workflow_revision(MULTI), automatic, compiler_version="5.0.0"
    )
    plan = snapshot.action_plans[0]
    assert plan.strategy == "AUTO_WITH_HUMAN_FALLBACK"
    assert (
        plan.candidates[0].provider_ref.id
        == proposal.limits["locked_candidates"][0]["provider_ref"]["id"]
    )
    assert plan.human_template_ref is not None
    assert "catalog" not in snapshot.model_dump_json().casefold()


def test_compiler_can_publish_human_responsible_assisted_strategy() -> None:
    candidate = confirmed_candidate(MULTI)
    proposal = _automatic_proposal(assisted=True)
    action = candidate.actions[0].model_copy(
        update={"proposal": proposal, "coverage": ResolutionOutcome.EXACT_MATCH}
    )
    assisted = candidate.model_copy(
        update={"actions": [action, *candidate.actions[1:]], "content_hash": "0" * 64}
    )
    assisted = assisted.model_copy(
        update={"content_hash": resource_content_sha256(assisted)}
    )
    snapshot = compile_execution_snapshot(
        workflow_revision(MULTI), assisted, compiler_version="5.0.0"
    )
    assert snapshot.action_plans[0].strategy == "HUMAN_ASSISTED"
    assert snapshot.action_plans[0].human_template_ref is not None
    assert snapshot.locked_provider_resources


@pytest.mark.parametrize(
    ("outcome", "field", "message"),
    [
        ("ADAPTABLE", "input_adapter_ref", "input_adapter_ref"),
        ("ADAPTABLE", "output_adapter_ref", "output_adapter_ref"),
        ("COMPOSABLE", "prompt_ref", "prompt_ref"),
        ("COMPOSABLE", "model_route_ref", "model_route_ref"),
    ],
)
def test_incomplete_specialized_lock_is_rejected(
    outcome: str, field: str, message: str
) -> None:
    proposal = _automatic_proposal(outcome=outcome)
    payload = dict(proposal.limits["locked_candidates"][0])
    payload[field] = None
    broken = proposal.model_copy(
        update={"limits": {"locked_candidates": [payload]}}
    )
    with pytest.raises(ValueError, match=message):
        locked_candidates_from_proposal(broken)
