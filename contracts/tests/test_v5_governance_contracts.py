from datetime import UTC, datetime
from uuid import UUID

import pytest
from agent_contracts import (
    CapabilityGap,
    ProcessCaptureEvent,
    PromotionEvaluation,
    ReferenceDataset,
)
from pydantic import ValidationError


def _ref(identifier: str) -> dict[str, object]:
    return {"id": identifier, "version": 1, "content_sha256": "a" * 64}


def test_policy_blocked_cannot_be_recorded_as_capability_gap() -> None:
    with pytest.raises(ValidationError, match="POLICY_BLOCKED"):
        CapabilityGap.model_validate(
            {
                "id": UUID(int=1),
                "version": 1,
                "dedupe_key": "b" * 64,
                "requirement_ref": _ref("requirement.review"),
                "workflow_revision_ref": _ref("workflow.review"),
                "stage_id": "review",
                "action_id": "default_action",
                "resolution_outcome": "POLICY_BLOCKED",
                "missing_reason": "Denied by policy",
                "expected_contract": {},
                "constraints": {},
                "content_sha256": "c" * 64,
            }
        )


def test_capture_remains_reference_process_data_by_default() -> None:
    assert ProcessCaptureEvent.model_fields["dataset_eligible"].default is False
    assert "dataset_kind" not in ProcessCaptureEvent.model_fields


def test_gold_dataset_requires_governed_review() -> None:
    with pytest.raises(ValidationError, match="Gold Dataset"):
        ReferenceDataset.model_validate(
            {
                "id": UUID(int=2),
                "dataset_key": "review.outputs",
                "version": 1,
                "kind": "GOLD",
                "status": "DRAFT",
                "action_contract_ref": _ref("action.review"),
                "binding_ref": _ref("binding.review"),
                "purpose": "Evaluate review quality",
                "consent_policy_ref": _ref("policy.consent"),
                "redaction_policy_ref": _ref("policy.redaction"),
                "access_policy_ref": _ref("policy.access"),
                "retention_until": datetime(2027, 8, 12, tzinfo=UTC),
                "selection_query_sha256": "d" * 64,
                "item_hashes": ["e" * 64],
                "content_sha256": "f" * 64,
            }
        )


def test_promotion_creates_new_refs_instead_of_mutating_binding() -> None:
    assert "new_binding_ref" in PromotionEvaluation.model_fields
    assert "new_release_ref" in PromotionEvaluation.model_fields
    assert "mutate_binding" not in PromotionEvaluation.model_fields
