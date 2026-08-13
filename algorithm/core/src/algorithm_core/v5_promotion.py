"""Pure staged promotion decisions for progressive V5 automation."""

from __future__ import annotations

from dataclasses import dataclass, field
from uuid import NAMESPACE_URL, UUID, uuid5

from agent_contracts import (
    PromotionEvaluation,
    PromotionMode,
    ResourceRefV5,
    resource_content_sha256,
)


@dataclass(frozen=True)
class PromotionPolicy:
    minimum_sample_count: int = 30
    minimum_consecutive_windows: int = 2
    minimum_window_duration_seconds: int = 86_400
    minimum_quality: float = 0.95
    minimum_reliability: float = 0.99
    minimum_safety: float = 1.0
    maximum_cost: float = 1.0
    maximum_latency_seconds: float = 30.0


@dataclass(frozen=True)
class PromotionEvidence:
    provider_ref: ResourceRefV5
    current_binding_ref: ResourceRefV5
    dataset_ref: ResourceRefV5
    policy_ref: ResourceRefV5
    from_mode: PromotionMode
    metric_refs: tuple[ResourceRefV5, ...]
    metrics: dict[str, float | int | bool]
    sample_count: int
    consecutive_eligible_windows: int
    duration_seconds: int
    contract_scope_matches: bool = True
    unresolved_policy_failure: bool = False
    unresolved_safety_failure: bool = False
    agentic_dynamic_behavior_required: bool = False
    metadata: dict[str, object] = field(default_factory=dict)


def evaluate_promotion(
    evidence: PromotionEvidence,
    policy: PromotionPolicy,
    *,
    approve: bool = False,
    new_binding_ref: ResourceRefV5 | None = None,
    new_release_ref: ResourceRefV5 | None = None,
) -> PromotionEvaluation:
    """Evaluate one allowed lifecycle hop; approval locks new immutable resources."""
    from_mode = PromotionMode(evidence.from_mode)
    next_mode = {
        PromotionMode.OFFLINE: PromotionMode.SHADOW,
        PromotionMode.SHADOW: PromotionMode.ASSISTED,
        PromotionMode.ASSISTED: PromotionMode.ACTIVE,
    }.get(from_mode)
    if next_mode is None:
        raise ValueError("ACTIVE, DEGRADED, and SUSPENDED cannot be promoted in-place")

    reasons: list[str] = []
    if not evidence.contract_scope_matches:
        reasons.append("CONTRACT_SCOPE_MISMATCH")
    if evidence.unresolved_policy_failure:
        reasons.append("POLICY_BLOCKED")
    if evidence.unresolved_safety_failure:
        reasons.append("SAFETY_FAILURE")
    if evidence.sample_count < policy.minimum_sample_count:
        reasons.append("INSUFFICIENT_SAMPLES")
    if evidence.consecutive_eligible_windows < policy.minimum_consecutive_windows:
        reasons.append("INSUFFICIENT_CONSECUTIVE_WINDOWS")
    if evidence.duration_seconds < policy.minimum_window_duration_seconds:
        reasons.append("INSUFFICIENT_EVALUATION_DURATION")
    _minimum(reasons, evidence.metrics, "quality", policy.minimum_quality)
    _minimum(reasons, evidence.metrics, "reliability", policy.minimum_reliability)
    _minimum(reasons, evidence.metrics, "safety", policy.minimum_safety)
    _maximum(reasons, evidence.metrics, "cost", policy.maximum_cost)
    _maximum(reasons, evidence.metrics, "latency_seconds", policy.maximum_latency_seconds)

    eligible = not reasons
    if approve and not eligible:
        raise ValueError("ineligible promotion cannot be approved")
    if approve and (new_binding_ref is None or new_release_ref is None):
        raise ValueError("approved promotion requires new Binding and Release refs")
    if not approve and (new_binding_ref is not None or new_release_ref is not None):
        raise ValueError("unapproved promotion cannot allocate Binding or Release refs")
    decision = "APPROVED" if approve else "PENDING" if eligible else "REJECTED"
    target_strategy = (
        "HUMAN_ASSISTED"
        if next_mode is PromotionMode.ASSISTED
        else "AUTO_WITH_HUMAN_FALLBACK"
        if next_mode is PromotionMode.ACTIVE
        else None
    )
    reason_codes = sorted(reasons or ["ELIGIBLE_FOR_NEXT_MODE"])
    criteria = {
        "minimum_sample_count": policy.minimum_sample_count,
        "minimum_consecutive_windows": policy.minimum_consecutive_windows,
        "minimum_window_duration_seconds": policy.minimum_window_duration_seconds,
        "minimum_quality": policy.minimum_quality,
        "minimum_reliability": policy.minimum_reliability,
        "minimum_safety": policy.minimum_safety,
        "maximum_cost": policy.maximum_cost,
        "maximum_latency_seconds": policy.maximum_latency_seconds,
        "contract_scope_matches": evidence.contract_scope_matches,
        "agentic_dynamic_behavior_required": evidence.agentic_dynamic_behavior_required,
    }
    identifier = _evaluation_id(
        evidence.provider_ref,
        evidence.current_binding_ref,
        evidence.dataset_ref,
        from_mode,
        next_mode,
        evidence.metric_refs,
    )
    draft = PromotionEvaluation(
        id=identifier,
        provider_ref=evidence.provider_ref,
        current_binding_ref=evidence.current_binding_ref,
        dataset_ref=evidence.dataset_ref,
        policy_ref=evidence.policy_ref,
        current_metric_refs=list(evidence.metric_refs),
        from_mode=from_mode,
        proposed_mode=next_mode,
        criteria=criteria,
        metrics={
            **evidence.metrics,
            "sample_count": evidence.sample_count,
            "consecutive_eligible_windows": evidence.consecutive_eligible_windows,
            "duration_seconds": evidence.duration_seconds,
            **evidence.metadata,
        },
        decision=decision,
        reason_codes=reason_codes,
        target_strategy=target_strategy,
        allow_fallback=(
            eligible and next_mode in {PromotionMode.ASSISTED, PromotionMode.ACTIVE}
        ),
        new_binding_ref=new_binding_ref,
        new_release_ref=new_release_ref,
        content_sha256="0" * 64,
    )
    return draft.model_copy(update={"content_sha256": resource_content_sha256(draft)})


def _minimum(
    reasons: list[str], metrics: dict[str, float | int | bool], name: str, minimum: float
) -> None:
    value = metrics.get(name)
    if not isinstance(value, (float, int)) or isinstance(value, bool) or value < minimum:
        reasons.append(f"{name.upper()}_BELOW_THRESHOLD")


def _maximum(
    reasons: list[str], metrics: dict[str, float | int | bool], name: str, maximum: float
) -> None:
    value = metrics.get(name)
    if not isinstance(value, (float, int)) or isinstance(value, bool) or value > maximum:
        reasons.append(f"{name.upper()}_ABOVE_THRESHOLD")


def _evaluation_id(
    provider_ref: ResourceRefV5,
    binding_ref: ResourceRefV5,
    dataset_ref: ResourceRefV5,
    from_mode: PromotionMode,
    proposed_mode: PromotionMode,
    metric_refs: tuple[ResourceRefV5, ...],
) -> UUID:
    return uuid5(
        NAMESPACE_URL,
        (
            f"v5:promotion:{provider_ref.content_sha256}:"
            f"{binding_ref.content_sha256}:{dataset_ref.content_sha256}:"
            f"{from_mode.value}:{proposed_mode.value}:"
            f"{','.join(sorted(item.content_sha256 for item in metric_refs))}"
        ),
    )
