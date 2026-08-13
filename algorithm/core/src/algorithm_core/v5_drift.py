"""Version-safe drift detection producing governed demotion proposals."""

from __future__ import annotations

from dataclasses import dataclass

from agent_contracts import (
    PromotionEvaluation,
    PromotionMode,
    ResourceRefV5,
    resource_content_sha256,
)

from algorithm_core.v5_promotion import _evaluation_id


@dataclass(frozen=True)
class DriftPolicy:
    minimum_sample_count: int = 30
    minimum_consecutive_windows: int = 2
    maximum_quality_drop: float = 0.05
    maximum_reliability_drop: float = 0.02
    maximum_fallback_rate: float = 0.1
    maximum_exception_rate: float = 0.05
    maximum_disagreement_rate: float = 0.1
    maximum_cost_increase_rate: float = 0.5
    maximum_latency_increase_rate: float = 0.5


@dataclass(frozen=True)
class DriftWindow:
    provider_ref: ResourceRefV5
    binding_ref: ResourceRefV5
    dataset_ref: ResourceRefV5
    policy_ref: ResourceRefV5
    metric_refs: tuple[ResourceRefV5, ...]
    metrics: dict[str, float]
    sample_count: int
    consecutive_breach_windows: int = 0
    policy_blocked: bool = False
    safety_failed: bool = False
    provider_healthy: bool = True
    dataset_valid: bool = True


def evaluate_drift(
    baseline: DriftWindow,
    current: DriftWindow,
    policy: DriftPolicy,
    *,
    approve: bool = False,
    new_binding_ref: ResourceRefV5 | None = None,
    new_release_ref: ResourceRefV5 | None = None,
) -> PromotionEvaluation:
    _require_same_scope(baseline, current)
    reasons: list[str] = []
    emergency = False
    if current.policy_blocked:
        reasons.append("POLICY_BLOCKED")
        emergency = True
    if current.safety_failed:
        reasons.append("SAFETY_FAILURE")
        emergency = True
    if not current.provider_healthy:
        reasons.append("PROVIDER_UNHEALTHY")
        emergency = True
    if not current.dataset_valid:
        reasons.append("DATASET_INVALIDATED")
        emergency = True
    if current.sample_count < policy.minimum_sample_count:
        reasons.append("INSUFFICIENT_SAMPLES")

    _drop(reasons, baseline, current, "quality", policy.maximum_quality_drop)
    _drop(
        reasons,
        baseline,
        current,
        "reliability",
        policy.maximum_reliability_drop,
    )
    _above(reasons, current, "fallback_rate", policy.maximum_fallback_rate)
    _above(reasons, current, "exception_rate", policy.maximum_exception_rate)
    _above(reasons, current, "disagreement_rate", policy.maximum_disagreement_rate)
    _increase(
        reasons,
        baseline,
        current,
        "cost",
        policy.maximum_cost_increase_rate,
    )
    _increase(
        reasons,
        baseline,
        current,
        "latency_seconds",
        policy.maximum_latency_increase_rate,
    )
    threshold_reasons = [
        item
        for item in reasons
        if item not in {"INSUFFICIENT_SAMPLES"}
        and not item.startswith(("POLICY_", "SAFETY_", "PROVIDER_", "DATASET_"))
    ]
    if (
        threshold_reasons
        and current.consecutive_breach_windows < policy.minimum_consecutive_windows
    ):
        reasons.append("HYSTERESIS_NOT_MET")
    actionable = emergency or (
        threshold_reasons
        and current.sample_count >= policy.minimum_sample_count
        and current.consecutive_breach_windows >= policy.minimum_consecutive_windows
    )
    if approve and not actionable:
        raise ValueError("non-actionable drift cannot be approved")
    if approve and (new_binding_ref is None or new_release_ref is None):
        raise ValueError("approved demotion requires new Binding and Release refs")
    if not approve and (new_binding_ref is not None or new_release_ref is not None):
        raise ValueError("pending drift cannot allocate Binding or Release refs")

    proposed_mode = PromotionMode.SUSPENDED if emergency else PromotionMode.DEGRADED
    drift_action = "SUSPEND" if emergency else "DEMOTE"
    decision = "APPROVED" if approve else "PENDING" if actionable else "REJECTED"
    reason_codes = sorted(reasons or ["NO_DRIFT_DETECTED"])
    identifier = _evaluation_id(
        current.provider_ref,
        current.binding_ref,
        current.dataset_ref,
        PromotionMode.ACTIVE,
        proposed_mode,
        current.metric_refs,
    )
    draft = PromotionEvaluation(
        id=identifier,
        provider_ref=current.provider_ref,
        current_binding_ref=current.binding_ref,
        dataset_ref=current.dataset_ref,
        policy_ref=current.policy_ref,
        baseline_metric_refs=list(baseline.metric_refs),
        current_metric_refs=list(current.metric_refs),
        from_mode=PromotionMode.ACTIVE,
        proposed_mode=proposed_mode,
        criteria={
            "minimum_sample_count": policy.minimum_sample_count,
            "minimum_consecutive_windows": policy.minimum_consecutive_windows,
            "maximum_quality_drop": policy.maximum_quality_drop,
            "maximum_reliability_drop": policy.maximum_reliability_drop,
            "maximum_fallback_rate": policy.maximum_fallback_rate,
            "maximum_exception_rate": policy.maximum_exception_rate,
            "maximum_disagreement_rate": policy.maximum_disagreement_rate,
            "maximum_cost_increase_rate": policy.maximum_cost_increase_rate,
            "maximum_latency_increase_rate": policy.maximum_latency_increase_rate,
        },
        metrics={
            "baseline": baseline.metrics,
            "current": current.metrics,
            "sample_count": current.sample_count,
            "consecutive_breach_windows": current.consecutive_breach_windows,
        },
        decision=decision,
        reason_codes=reason_codes,
        drift_action=drift_action,
        target_strategy="HUMAN_PRIMARY" if emergency else "HUMAN_ASSISTED",
        allow_fallback=False if emergency else True,
        new_binding_ref=new_binding_ref,
        new_release_ref=new_release_ref,
        content_sha256="0" * 64,
    )
    return draft.model_copy(update={"content_sha256": resource_content_sha256(draft)})


def _require_same_scope(baseline: DriftWindow, current: DriftWindow) -> None:
    for name in ("provider_ref", "binding_ref", "dataset_ref", "policy_ref"):
        if getattr(baseline, name) != getattr(current, name):
            raise ValueError(f"drift windows mix incompatible {name} versions")


def _drop(
    reasons: list[str],
    baseline: DriftWindow,
    current: DriftWindow,
    name: str,
    maximum: float,
) -> None:
    if baseline.metrics.get(name, 0) - current.metrics.get(name, 0) > maximum:
        reasons.append(f"{name.upper()}_DRIFT")


def _above(reasons: list[str], current: DriftWindow, name: str, maximum: float) -> None:
    if current.metrics.get(name, 0) > maximum:
        reasons.append(f"{name.upper()}_BREACH")


def _increase(
    reasons: list[str],
    baseline: DriftWindow,
    current: DriftWindow,
    name: str,
    maximum_rate: float,
) -> None:
    old = baseline.metrics.get(name, 0)
    new = current.metrics.get(name, 0)
    if old > 0 and (new - old) / old > maximum_rate:
        reasons.append(f"{name.upper()}_DRIFT")
