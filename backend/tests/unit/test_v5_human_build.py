from uuid import UUID

import pytest
from agent_contracts import ConfirmWorkflowBuildCandidateRequest
from control_api.v5_human_build import BuildConflict, HumanFirstBuildService

from backend.tests.unit.v5_p3_helpers import ACTOR, NOW, build_request, workflow_revision


def test_candidate_defaults_every_action_to_human_primary() -> None:
    revision = workflow_revision("multi-action-human-workflow.v5.json")
    candidate = HumanFirstBuildService().create_candidate(revision, build_request(revision))
    assert [(item.stage_id, item.action_id) for item in candidate.actions] == [
        ("stage_research", "collect_sources"),
        ("stage_research", "synthesize_findings"),
        ("stage_review", "default_action"),
    ]
    assert {item.proposal.strategy for item in candidate.actions} == {"HUMAN_PRIMARY"}
    assert len(candidate.human_provider_templates) == 3


def test_human_gate_never_receives_template_or_binding() -> None:
    revision = workflow_revision("human-gate-workflow.v5.json")
    candidate = HumanFirstBuildService().create_candidate(revision, build_request(revision))
    assert candidate.human_gate_ids == ["gate_approve_release"]
    assert "gate_approve_release" not in {item.action_id for item in candidate.actions}
    assert all("gate_approve_release" not in item.id for item in candidate.human_provider_templates)


def test_template_references_contract_without_copying_contract_schemas() -> None:
    revision = workflow_revision("single-action-human-workflow.v5.json")
    candidate = HumanFirstBuildService().create_candidate(revision, build_request(revision))
    template = candidate.human_provider_templates[0]
    payload = template.model_dump(mode="json")
    assert template.action_contract_ref == candidate.actions[0].action_contract_ref
    assert "input_schema" not in payload
    assert "standard_output_schema" not in payload
    assert "acceptance" not in payload


def test_candidate_is_deterministic_and_content_addressed() -> None:
    revision = workflow_revision("multi-action-human-workflow.v5.json")
    service = HumanFirstBuildService()
    assert service.create_candidate(revision, build_request(revision)) == service.create_candidate(
        revision, build_request(revision)
    )


def test_candidate_rejects_wrong_revision_hash() -> None:
    revision = workflow_revision("single-action-human-workflow.v5.json")
    request = build_request(revision).model_copy(update={"workflow_revision_hash": "f" * 64})
    with pytest.raises(BuildConflict, match="CONTENT_HASH_MISMATCH"):
        HumanFirstBuildService().create_candidate(revision, request)


def test_review_is_human_only_and_has_no_blockers() -> None:
    revision = workflow_revision("human-gate-workflow.v5.json")
    service = HumanFirstBuildService()
    candidate = service.create_candidate(revision, build_request(revision))
    review = service.review(candidate)
    assert review.execution_coverage == "HUMAN_ONLY"
    assert review.human_gate_ids == ["gate_approve_release"]
    assert review.blocking_errors == []


def test_confirmation_requires_all_candidate_and_source_hashes() -> None:
    revision = workflow_revision("single-action-human-workflow.v5.json")
    service = HumanFirstBuildService()
    candidate = service.create_candidate(revision, build_request(revision))
    request = ConfirmWorkflowBuildCandidateRequest(
        candidate_id=candidate.id,
        candidate_content_hash=candidate.content_hash,
        workflow_revision_id=revision.id,
        workflow_revision_hash=revision.content_hash,
    )
    confirmed = service.confirm(candidate, request, actor_id=ACTOR, confirmed_at=NOW)
    assert confirmed.status == "CONFIRMED"
    assert confirmed.confirmed_by == ACTOR
    assert candidate.status == "VALIDATED"
    for update in (
        {"candidate_id": UUID(int=4)},
        {"candidate_content_hash": "f" * 64},
        {"workflow_revision_id": UUID(int=5)},
        {"workflow_revision_hash": "e" * 64},
    ):
        with pytest.raises(BuildConflict, match="CONTENT_HASH_MISMATCH"):
            service.confirm(
                candidate,
                request.model_copy(update=update),
                actor_id=ACTOR,
                confirmed_at=NOW,
            )
