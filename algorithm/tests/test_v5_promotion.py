from uuid import UUID

import pytest
from agent_contracts import ResourceRefV5, resource_content_sha256
from algorithm_api.v5_automation_lifecycle import AutomationLifecycleService
from algorithm_core import (
    DriftPolicy,
    DriftWindow,
    PromotionEvidence,
    PromotionPolicy,
    evaluate_drift,
    evaluate_promotion,
)


def _ref(name: str, version: int, digit: str) -> ResourceRefV5:
    return ResourceRefV5(id=name, version=version, content_sha256=digit * 64)


PROVIDER = _ref("provider:review", 1, "1")
BINDING = _ref("binding:review", 1, "2")
DATASET = _ref("dataset:review-gold", 1, "3")
POLICY_REF = _ref("policy:promotion", 1, "4")
METRIC = _ref("process-metric:window-1", 1, "5")
POLICY = PromotionPolicy(
    minimum_sample_count=10,
    minimum_consecutive_windows=2,
    minimum_window_duration_seconds=100,
    minimum_quality=0.95,
    minimum_reliability=0.99,
    minimum_safety=1.0,
    maximum_cost=1.0,
    maximum_latency_seconds=10.0,
)


def _evidence(mode: str) -> PromotionEvidence:
    return PromotionEvidence(
        provider_ref=PROVIDER,
        current_binding_ref=BINDING,
        dataset_ref=DATASET,
        policy_ref=POLICY_REF,
        from_mode=mode,  # type: ignore[arg-type]
        metric_refs=(METRIC,),
        metrics={
            "quality": 0.98,
            "reliability": 0.995,
            "safety": 1.0,
            "cost": 0.2,
            "latency_seconds": 2.0,
        },
        sample_count=50,
        consecutive_eligible_windows=3,
        duration_seconds=1_000,
    )


@pytest.mark.parametrize(
    ("current", "target"),
    [("OFFLINE", "SHADOW"), ("SHADOW", "ASSISTED"), ("ASSISTED", "ACTIVE")],
)
def test_promotion_only_proposes_next_mode(current: str, target: str) -> None:
    evaluation = evaluate_promotion(_evidence(current), POLICY)
    assert evaluation.proposed_mode == target
    assert evaluation.decision == "PENDING"
    assert evaluation.new_binding_ref is None
    assert evaluation.new_release_ref is None
    assert evaluation.content_sha256 == resource_content_sha256(evaluation)


def test_approval_locks_new_binding_and_release_without_mutating_current_ref() -> None:
    new_binding = _ref("binding:review", 2, "6")
    new_release = _ref("release:review", 2, "7")
    evaluation = evaluate_promotion(
        _evidence("ASSISTED"),
        POLICY,
        approve=True,
        new_binding_ref=new_binding,
        new_release_ref=new_release,
    )
    assert evaluation.decision == "APPROVED"
    assert evaluation.current_binding_ref == BINDING
    assert evaluation.new_binding_ref == new_binding
    assert evaluation.new_release_ref == new_release


def test_threshold_or_policy_failure_is_rejected_without_fallback() -> None:
    evidence = _evidence("SHADOW")
    evidence = PromotionEvidence(
        **{
            **evidence.__dict__,
            "metrics": {**evidence.metrics, "quality": 0.8},
            "unresolved_policy_failure": True,
        }
    )
    evaluation = evaluate_promotion(evidence, POLICY)
    assert evaluation.decision == "REJECTED"
    assert "POLICY_BLOCKED" in evaluation.reason_codes
    assert evaluation.allow_fallback is False


def _window(
    *,
    metric_id: int,
    metrics: dict[str, float],
    breaches: int = 0,
    policy_blocked: bool = False,
) -> DriftWindow:
    return DriftWindow(
        provider_ref=PROVIDER,
        binding_ref=BINDING,
        dataset_ref=DATASET,
        policy_ref=POLICY_REF,
        metric_refs=(
            ResourceRefV5(
                id=f"process-metric:{UUID(int=metric_id)}",
                version=1,
                content_sha256=f"{metric_id:x}"[-1] * 64,
            ),
        ),
        metrics=metrics,
        sample_count=100,
        consecutive_breach_windows=breaches,
        policy_blocked=policy_blocked,
    )


def test_quality_drift_proposes_human_assisted_degradation() -> None:
    baseline = _window(
        metric_id=8,
        metrics={"quality": 0.99, "reliability": 0.999, "cost": 1, "latency_seconds": 2},
    )
    current = _window(
        metric_id=9,
        metrics={"quality": 0.88, "reliability": 0.999, "cost": 1, "latency_seconds": 2},
        breaches=2,
    )
    evaluation = evaluate_drift(baseline, current, DriftPolicy())
    assert evaluation.proposed_mode == "DEGRADED"
    assert evaluation.drift_action == "DEMOTE"
    assert evaluation.target_strategy == "HUMAN_ASSISTED"
    assert evaluation.decision == "PENDING"


def test_policy_change_suspends_immediately_without_fallback() -> None:
    baseline = _window(metric_id=10, metrics={"quality": 0.99})
    current = _window(
        metric_id=11, metrics={"quality": 0.99}, policy_blocked=True
    )
    evaluation = evaluate_drift(baseline, current, DriftPolicy())
    assert evaluation.proposed_mode == "SUSPENDED"
    assert evaluation.drift_action == "SUSPEND"
    assert evaluation.allow_fallback is False
    assert "POLICY_BLOCKED" in evaluation.reason_codes


def test_drift_rejects_mixed_binding_versions() -> None:
    baseline = _window(metric_id=12, metrics={"quality": 0.99})
    current = _window(metric_id=13, metrics={"quality": 0.8})
    current = DriftWindow(
        **{
            **current.__dict__,
            "binding_ref": _ref("binding:review", 2, "e"),
        }
    )
    with pytest.raises(ValueError, match="binding_ref"):
        evaluate_drift(baseline, current, DriftPolicy())


class _Publisher:
    def __init__(self) -> None:
        self.binding = _ref("binding:review", 2, "6")
        self.release = _ref("release:review", 2, "7")

    async def create_binding(self, evaluation):  # type: ignore[no-untyped-def]
        assert evaluation.decision == "PENDING"
        return self.binding

    async def compile_release(
        self, *, current_release_ref, new_binding_ref, evaluation  # type: ignore[no-untyped-def]
    ):
        assert new_binding_ref == self.binding
        assert evaluation.decision == "PENDING"
        assert current_release_ref != self.release
        return self.release


@pytest.mark.asyncio
async def test_lifecycle_approval_creates_new_resources_without_mutating_active_snapshot() -> None:
    current_release = _ref("release:review", 1, "8")
    active_snapshot = _ref("snapshot:active-run", 1, "9")
    publisher = _Publisher()
    change = await AutomationLifecycleService(publisher).approve_promotion(
        _evidence("SHADOW"),
        POLICY,
        current_release_ref=current_release,
        active_run_snapshot_ref=active_snapshot,
    )
    assert change.evaluation.decision == "APPROVED"
    assert change.evaluation.new_binding_ref == publisher.binding
    assert change.evaluation.new_release_ref == publisher.release
    assert change.previous_release_ref == current_release
    assert change.active_run_snapshot_ref == active_snapshot
