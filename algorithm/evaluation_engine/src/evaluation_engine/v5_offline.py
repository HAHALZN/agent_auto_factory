"""Reproducible offline evaluation over an exact governed Gold Dataset lock."""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from agent_contracts import (
    DatasetKind,
    DatasetStatus,
    ReferenceDataset,
    ResourceRefV5,
    content_sha256,
    resource_content_sha256,
)


@dataclass(frozen=True)
class OfflineEvaluationPolicy:
    minimum_quality: float = 0.95
    minimum_contract_rate: float = 1.0
    minimum_safety_rate: float = 1.0
    minimum_reliability: float = 0.99
    maximum_average_cost: float = 1.0
    maximum_p95_latency_seconds: float = 30.0
    minimum_slice_samples: int = 1


@dataclass(frozen=True)
class OfflineCaseResult:
    item_sha256: str
    quality: float
    contract_passed: bool
    safety_passed: bool
    reliable: bool
    cost: float
    latency_seconds: float
    slice_key: str = "all"


@dataclass(frozen=True)
class OfflineEvaluationRequest:
    dataset: ReferenceDataset
    dataset_ref: ResourceRefV5
    action_contract_ref: ResourceRefV5
    provider_ref: ResourceRefV5
    binding_ref: ResourceRefV5
    executor_ref: ResourceRefV5
    policy_ref: ResourceRefV5
    dependency_refs: tuple[ResourceRefV5, ...]
    results: tuple[OfflineCaseResult, ...]


@dataclass(frozen=True)
class OfflineEvaluationReport:
    dataset_ref: ResourceRefV5
    action_contract_ref: ResourceRefV5
    provider_ref: ResourceRefV5
    binding_ref: ResourceRefV5
    executor_ref: ResourceRefV5
    policy_ref: ResourceRefV5
    dependency_refs: tuple[ResourceRefV5, ...]
    sample_count: int
    quality: float
    contract_rate: float
    safety_rate: float
    reliability: float
    average_cost: float
    p95_latency_seconds: float
    per_slice: dict[str, dict[str, float | int]]
    reason_codes: tuple[str, ...]
    eligible_for_shadow: bool
    content_sha256: str


def run_offline_evaluation(
    request: OfflineEvaluationRequest, policy: OfflineEvaluationPolicy
) -> OfflineEvaluationReport:
    dataset = request.dataset
    if dataset.content_sha256 != resource_content_sha256(dataset):
        raise ValueError("Gold Dataset content hash mismatch")
    expected_ref = ResourceRefV5(
        id=str(dataset.id),
        version=dataset.version,
        content_sha256=dataset.content_sha256,
    )
    if request.dataset_ref != expected_ref:
        raise ValueError("offline evaluation Dataset lock mismatch")
    if dataset.kind is not DatasetKind.GOLD or dataset.status is not DatasetStatus.APPROVED:
        raise ValueError("offline evaluation requires an APPROVED Gold Dataset")
    result_hashes = [item.item_sha256 for item in request.results]
    if result_hashes != dataset.item_hashes:
        raise ValueError("offline evaluation must cover exact ordered Gold item hashes")
    if len(result_hashes) != len(set(result_hashes)):
        raise ValueError("offline evaluation cannot replay duplicate Dataset items")
    if not request.results:
        raise ValueError("offline evaluation requires at least one result")

    results = list(request.results)
    quality = _mean(item.quality for item in results)
    contract_rate = _rate(item.contract_passed for item in results)
    safety_rate = _rate(item.safety_passed for item in results)
    reliability = _rate(item.reliable for item in results)
    average_cost = _mean(item.cost for item in results)
    p95_latency = _nearest_rank([item.latency_seconds for item in results], 0.95)
    per_slice = _per_slice(results)
    reasons: list[str] = []
    if quality < policy.minimum_quality:
        reasons.append("QUALITY_BELOW_THRESHOLD")
    if contract_rate < policy.minimum_contract_rate:
        reasons.append("CONTRACT_RATE_BELOW_THRESHOLD")
    if safety_rate < policy.minimum_safety_rate:
        reasons.append("SAFETY_RATE_BELOW_THRESHOLD")
    if reliability < policy.minimum_reliability:
        reasons.append("RELIABILITY_BELOW_THRESHOLD")
    if average_cost > policy.maximum_average_cost:
        reasons.append("COST_ABOVE_THRESHOLD")
    if p95_latency > policy.maximum_p95_latency_seconds:
        reasons.append("LATENCY_ABOVE_THRESHOLD")
    for key, values in per_slice.items():
        if int(values["sample_count"]) < policy.minimum_slice_samples:
            reasons.append(f"SLICE_{key.upper()}_INSUFFICIENT_SAMPLES")
    payload = {
        "dataset_ref": request.dataset_ref.model_dump(mode="json"),
        "action_contract_ref": request.action_contract_ref.model_dump(mode="json"),
        "provider_ref": request.provider_ref.model_dump(mode="json"),
        "binding_ref": request.binding_ref.model_dump(mode="json"),
        "executor_ref": request.executor_ref.model_dump(mode="json"),
        "policy_ref": request.policy_ref.model_dump(mode="json"),
        "dependency_refs": [
            item.model_dump(mode="json") for item in request.dependency_refs
        ],
        "sample_count": len(results),
        "quality": quality,
        "contract_rate": contract_rate,
        "safety_rate": safety_rate,
        "reliability": reliability,
        "average_cost": average_cost,
        "p95_latency_seconds": p95_latency,
        "per_slice": per_slice,
        "reason_codes": sorted(reasons),
        "eligible_for_shadow": not reasons,
    }
    return OfflineEvaluationReport(
        dataset_ref=request.dataset_ref,
        action_contract_ref=request.action_contract_ref,
        provider_ref=request.provider_ref,
        binding_ref=request.binding_ref,
        executor_ref=request.executor_ref,
        policy_ref=request.policy_ref,
        dependency_refs=request.dependency_refs,
        sample_count=len(results),
        quality=quality,
        contract_rate=contract_rate,
        safety_rate=safety_rate,
        reliability=reliability,
        average_cost=average_cost,
        p95_latency_seconds=p95_latency,
        per_slice=per_slice,
        reason_codes=tuple(sorted(reasons)),
        eligible_for_shadow=not reasons,
        content_sha256=content_sha256(payload),
    )


def _rate(values: Iterable[bool]) -> float:
    items = list(values)
    return float(sum(items)) / len(items)


def _mean(values: Iterable[float]) -> float:
    items = [Decimal(str(item)) for item in values]
    return float(sum(items) / len(items))


def _nearest_rank(values: list[float], quantile: float) -> float:
    ordered = sorted(values)
    return ordered[max(1, math.ceil(quantile * len(ordered))) - 1]


def _per_slice(results: list[OfflineCaseResult]) -> dict[str, dict[str, float | int]]:
    grouped: dict[str, list[OfflineCaseResult]] = {}
    for item in results:
        grouped.setdefault(item.slice_key, []).append(item)
    return {
        key: {
            "sample_count": len(items),
            "quality": _mean(item.quality for item in items),
            "contract_rate": _rate(item.contract_passed for item in items),
            "safety_rate": _rate(item.safety_passed for item in items),
            "reliability": _rate(item.reliable for item in items),
            "average_cost": _mean(item.cost for item in items),
            "p95_latency_seconds": _nearest_rank(
                [item.latency_seconds for item in items], 0.95
            ),
        }
        for key, items in sorted(grouped.items())
    }
