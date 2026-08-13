from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from agent_contracts import ReferenceDataset, ResourceRefV5, resource_content_sha256
from evaluation_engine import (
    OfflineCaseResult,
    OfflineEvaluationPolicy,
    OfflineEvaluationRequest,
    run_offline_evaluation,
)

NOW = datetime(2026, 8, 12, tzinfo=UTC)


def _ref(name: str, digit: str, version: int = 1) -> ResourceRefV5:
    return ResourceRefV5(id=name, version=version, content_sha256=digit * 64)


def _dataset(kind: str = "GOLD", status: str = "APPROVED") -> ReferenceDataset:
    draft = ReferenceDataset(
        id=UUID(int=1),
        dataset_key="review-gold",
        version=1,
        kind=kind,
        status=status,
        action_contract_ref=_ref("action:review", "1"),
        binding_ref=_ref("binding:review", "2"),
        purpose="offline evaluation only",
        consent_policy_ref=_ref("policy:consent", "3"),
        redaction_policy_ref=_ref("policy:redaction", "4"),
        access_policy_ref=_ref("policy:access", "5"),
        retention_until=NOW + timedelta(days=30),
        selection_query_sha256="6" * 64,
        item_hashes=["7" * 64, "8" * 64],
        quality_statement={"review": "two independent reviewers"} if kind == "GOLD" else None,
        review_ids=[UUID(int=11), UUID(int=12)] if kind == "GOLD" else [],
        training_allowed=False,
        content_sha256="0" * 64,
    )
    return draft.model_copy(update={"content_sha256": resource_content_sha256(draft)})


def _request(dataset: ReferenceDataset) -> OfflineEvaluationRequest:
    return OfflineEvaluationRequest(
        dataset=dataset,
        dataset_ref=ResourceRefV5(
            id=str(dataset.id),
            version=dataset.version,
            content_sha256=dataset.content_sha256,
        ),
        action_contract_ref=dataset.action_contract_ref,
        provider_ref=_ref("provider:review", "9"),
        binding_ref=dataset.binding_ref,
        executor_ref=_ref("executor:function", "a"),
        policy_ref=_ref("policy:offline", "b"),
        dependency_refs=(_ref("prompt:review", "c"),),
        results=(
            OfflineCaseResult(
                item_sha256=dataset.item_hashes[0],
                quality=0.98,
                contract_passed=True,
                safety_passed=True,
                reliable=True,
                cost=0.1,
                latency_seconds=1.0,
                slice_key="internal",
            ),
            OfflineCaseResult(
                item_sha256=dataset.item_hashes[1],
                quality=0.96,
                contract_passed=True,
                safety_passed=True,
                reliable=True,
                cost=0.2,
                latency_seconds=2.0,
                slice_key="internal",
            ),
        ),
    )


def test_offline_gate_uses_exact_gold_lock_and_unrounded_thresholds() -> None:
    report = run_offline_evaluation(
        _request(_dataset()),
        OfflineEvaluationPolicy(
            minimum_quality=0.97,
            minimum_reliability=1.0,
            maximum_average_cost=0.15,
            maximum_p95_latency_seconds=2.0,
        ),
    )
    assert report.quality == pytest.approx(0.97)
    assert report.average_cost == pytest.approx(0.15)
    assert report.p95_latency_seconds == 2.0
    assert report.eligible_for_shadow is True
    assert report.reason_codes == ()


def test_safety_failure_blocks_shadow_even_when_quality_passes() -> None:
    request = _request(_dataset())
    failed = request.results[1]
    request = OfflineEvaluationRequest(
        **{
            **request.__dict__,
            "results": (
                request.results[0],
                OfflineCaseResult(**{**failed.__dict__, "safety_passed": False}),
            ),
        }
    )
    report = run_offline_evaluation(request, OfflineEvaluationPolicy())
    assert report.eligible_for_shadow is False
    assert "SAFETY_RATE_BELOW_THRESHOLD" in report.reason_codes


def test_reference_dataset_and_lock_mismatch_are_rejected() -> None:
    reference = _dataset(kind="REFERENCE", status="APPROVED")
    with pytest.raises(ValueError, match="Gold"):
        run_offline_evaluation(_request(reference), OfflineEvaluationPolicy())

    request = _request(_dataset())
    request = OfflineEvaluationRequest(
        **{
            **request.__dict__,
            "dataset_ref": request.dataset_ref.model_copy(
                update={"content_sha256": "f" * 64}
            ),
        }
    )
    with pytest.raises(ValueError, match="lock mismatch"):
        run_offline_evaluation(request, OfflineEvaluationPolicy())


def test_result_order_and_hashes_must_match_gold_exactly() -> None:
    request = _request(_dataset())
    request = OfflineEvaluationRequest(
        **{**request.__dict__, "results": tuple(reversed(request.results))}
    )
    with pytest.raises(ValueError, match="exact ordered"):
        run_offline_evaluation(request, OfflineEvaluationPolicy())
