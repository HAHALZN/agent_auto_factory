"""Pure, deterministic build-time Provider compatibility and resolution."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

from agent_contracts import (
    CapabilityDefinitionView,
    CapabilityProviderBindingView,
    CapabilityRequirement,
    CapabilityResolutionReport,
    LockedProviderCandidate,
    ProviderDefinitionView,
    ProviderExecutorView,
    ProviderKind,
    RegistryStatus,
    ResolutionOutcome,
    ResourceRefV5,
    resource_content_sha256,
)
from agent_contracts.base import JsonObject

CompatibilityClass = Literal["EXACT_MATCH", "ADAPTABLE", "COMPOSABLE"]
_SEMANTIC_ACTIVE_STATUSES = {RegistryStatus.VERIFIED}
_OPERATIONAL_ACTIVE_STATUSES = {RegistryStatus.APPROVED, RegistryStatus.ACTIVE}
_CLASS_ORDER: dict[CompatibilityClass, int] = {
    "EXACT_MATCH": 0,
    "ADAPTABLE": 1,
    "COMPOSABLE": 2,
}


@dataclass(frozen=True, slots=True)
class RegistryCandidate:
    capability: CapabilityDefinitionView
    provider: ProviderDefinitionView
    binding: CapabilityProviderBindingView
    executor: ProviderExecutorView
    input_adapter_ref: ResourceRefV5 | None = None
    output_adapter_ref: ResourceRefV5 | None = None
    prompt_ref: ResourceRefV5 | None = None
    model_route_ref: ResourceRefV5 | None = None
    reliability: float = 0.0
    estimated_cost: float = 0.0
    estimated_latency_seconds: float = 0.0


@dataclass(frozen=True, slots=True)
class CandidateAssessment:
    capability_ref: ResourceRefV5
    provider_ref: ResourceRefV5
    binding_ref: ResourceRefV5
    executor_ref: ResourceRefV5
    input_adapter_ref: ResourceRefV5 | None
    output_adapter_ref: ResourceRefV5 | None
    prompt_ref: ResourceRefV5 | None
    model_route_ref: ResourceRefV5 | None
    compatibility_class: CompatibilityClass | None
    compatible: bool
    policy_blocked: bool
    reasons: tuple[str, ...]
    reliability: float
    estimated_cost: float
    estimated_latency_seconds: float


@dataclass(frozen=True, slots=True)
class ResolutionRequest:
    requirement: CapabilityRequirement
    assessments: tuple[CandidateAssessment, ...]
    governance_policy_ref: ResourceRefV5
    human_template_ref: ResourceRefV5 | None = None
    human_policy_blocked: bool = False
    timeout_seconds: int = 60
    max_attempts: int = 1
    max_cost: float | None = None


class _VersionedResource(Protocol):
    id: str
    version: int
    content_sha256: str


def evaluate_candidate(
    requirement: CapabilityRequirement,
    candidate: RegistryCandidate,
    policy: JsonObject,
) -> CandidateAssessment:
    """Assess exact frozen Registry versions; never use an Action display name."""

    reasons: set[str] = set()
    policy_reasons: set[str] = set()
    capability = candidate.capability.resource
    provider = candidate.provider.resource
    binding = candidate.binding.resource
    executor = candidate.executor.resource

    if (
        candidate.capability.status not in _SEMANTIC_ACTIVE_STATUSES
        or candidate.binding.status not in _SEMANTIC_ACTIVE_STATUSES
        or candidate.provider.status not in _OPERATIONAL_ACTIVE_STATUSES
        or candidate.executor.status not in _OPERATIONAL_ACTIVE_STATUSES
    ):
        reasons.add("registry_resource_inactive")
    if binding.capability_ref != _ref(capability):
        reasons.add("binding_capability_mismatch")
    if binding.provider_ref != _ref(provider):
        reasons.add("binding_provider_mismatch")
    if provider.required_executor_kind != executor.kind:
        reasons.add("executor_kind_mismatch")
    if executor.kind not in binding.allowed_executor_kinds:
        reasons.add("binding_executor_not_allowed")
    if provider.kind not in executor.supported_provider_kinds:
        reasons.add("executor_provider_kind_unsupported")
    entrypoint = provider.implementation.get("entrypoint")
    if not isinstance(entrypoint, str) or entrypoint not in executor.deployment_allowlist:
        reasons.add("executor_deployment_not_approved")

    provided_semantics = {
        _normalized_semantic(item)
        for item in capability.constraints.get("semantics", [])
        if isinstance(item, str)
    }
    required_semantics = {_normalized_semantic(item) for item in requirement.required_semantics}
    if not required_semantics.issubset(provided_semantics):
        reasons.add("semantic_contract_incompatible")

    expected_input = requirement.compatibility.get("input_schema")
    expected_output = requirement.compatibility.get("standard_output_schema")
    input_exact = capability.semantic_input_schema == expected_input
    output_exact = capability.semantic_output_schema == expected_output
    adapters_present = (
        candidate.input_adapter_ref is not None and candidate.output_adapter_ref is not None
    )
    approved_adapters = set(_string_list(policy.get("approved_adapter_refs")))
    adapters_approved = adapters_present and {
        _ref_key(candidate.input_adapter_ref),
        _ref_key(candidate.output_adapter_ref),
    }.issubset(approved_adapters)

    compatibility_class: CompatibilityClass | None = None
    if provider.kind is ProviderKind.AGENT and _agent_is_constrained(candidate):
        compatibility_class = "COMPOSABLE"
        reasons.add("approved_constrained_agent")
    elif input_exact and output_exact:
        compatibility_class = "EXACT_MATCH"
        reasons.add("contract_exact")
    elif adapters_approved:
        compatibility_class = "ADAPTABLE"
        reasons.add("approved_adapter")
    else:
        if not input_exact:
            reasons.add("input_schema_incompatible")
        if not output_exact:
            reasons.add("output_schema_incompatible")
        if adapters_present and not adapters_approved:
            reasons.add("adapter_not_approved")

    if policy.get("permission_granted") is False:
        policy_reasons.add("policy_permission_denied")
    allowed_classes = set(_string_list(policy.get("allowed_data_classifications")))
    data_class = str(requirement.risk_constraints.get("data_classification", ""))
    if allowed_classes and data_class not in allowed_classes:
        policy_reasons.add("policy_data_classification_denied")
    max_cost = policy.get("remaining_budget")
    if isinstance(max_cost, (int, float)) and candidate.estimated_cost > float(max_cost):
        policy_reasons.add("policy_budget_exceeded")
    max_latency = requirement.non_functional_constraints.get("timeout_seconds")
    if (
        isinstance(max_latency, (int, float))
        and candidate.estimated_latency_seconds > float(max_latency)
    ):
        reasons.add("latency_constraint_exceeded")
    minimum_reliability = requirement.non_functional_constraints.get("minimum_reliability")
    if (
        isinstance(minimum_reliability, (int, float))
        and candidate.reliability < float(minimum_reliability)
    ):
        reasons.add("reliability_constraint_not_met")
    if policy.get("emergency_suspended") is True:
        policy_reasons.add("policy_emergency_suspended")

    reasons.update(policy_reasons)
    policy_blocked = bool(policy_reasons)
    blocking_compatibility_reasons = {
        "registry_resource_inactive",
        "binding_capability_mismatch",
        "binding_provider_mismatch",
        "executor_kind_mismatch",
        "binding_executor_not_allowed",
        "executor_provider_kind_unsupported",
        "executor_deployment_not_approved",
        "semantic_contract_incompatible",
        "input_schema_incompatible",
        "output_schema_incompatible",
        "adapter_not_approved",
        "latency_constraint_exceeded",
        "reliability_constraint_not_met",
    }
    compatible = compatibility_class is not None and not policy_blocked and not (
        reasons & blocking_compatibility_reasons
    )
    return CandidateAssessment(
        capability_ref=_ref(capability),
        provider_ref=_ref(provider),
        binding_ref=_ref(binding),
        executor_ref=_ref(executor),
        input_adapter_ref=candidate.input_adapter_ref,
        output_adapter_ref=candidate.output_adapter_ref,
        prompt_ref=candidate.prompt_ref,
        model_route_ref=candidate.model_route_ref,
        compatibility_class=compatibility_class,
        compatible=compatible,
        policy_blocked=policy_blocked,
        reasons=tuple(sorted(reasons)),
        reliability=candidate.reliability,
        estimated_cost=candidate.estimated_cost,
        estimated_latency_seconds=candidate.estimated_latency_seconds,
    )


def resolve_requirement(request: ResolutionRequest) -> CapabilityResolutionReport:
    """Classify exactly one of the six frozen outcomes with stable candidate ordering."""

    compatible = sorted(
        (item for item in request.assessments if item.compatible),
        key=_assessment_key,
    )
    all_paths_policy_blocked = request.human_policy_blocked and not compatible
    if (
        not compatible
        and request.assessments
        and all(item.policy_blocked for item in request.assessments)
        and request.human_template_ref is None
    ):
        all_paths_policy_blocked = True

    if all_paths_policy_blocked:
        outcome = ResolutionOutcome.POLICY_BLOCKED
    elif compatible:
        compatibility_class = compatible[0].compatibility_class
        assert compatibility_class is not None
        outcome = ResolutionOutcome(compatibility_class)
    elif request.human_template_ref is not None:
        outcome = ResolutionOutcome.HUMAN_COVERED
    else:
        outcome = ResolutionOutcome.GAP

    candidates = [
        _locked_candidate(item, ordinal=index, request=request)
        for index, item in enumerate(compatible)
    ]
    rejected = [
        {
            "provider_ref": item.provider_ref.model_dump(mode="json"),
            "policy_blocked": item.policy_blocked,
            "reason_codes": list(item.reasons),
        }
        for item in sorted(
            (item for item in request.assessments if not item.compatible),
            key=lambda item: (_ref_key(item.provider_ref), item.reasons),
        )
    ]
    reason_codes = sorted({reason for item in request.assessments for reason in item.reasons})
    if not reason_codes:
        reason_codes = [
            "human_coverage_only"
            if outcome is ResolutionOutcome.HUMAN_COVERED
            else "no_compatible_provider"
        ]
    report = CapabilityResolutionReport(
        requirement=request.requirement,
        outcome=outcome,
        ordered_candidates=candidates,
        rejected_candidates=rejected,
        human_template_ref=(
            None if outcome is ResolutionOutcome.POLICY_BLOCKED else request.human_template_ref
        ),
        gap_required=outcome in {ResolutionOutcome.HUMAN_COVERED, ResolutionOutcome.GAP},
        reason_codes=reason_codes,
        content_sha256="0" * 64,
    )
    return report.model_copy(update={"content_sha256": resource_content_sha256(report)})


def _locked_candidate(
    assessment: CandidateAssessment,
    *,
    ordinal: int,
    request: ResolutionRequest,
) -> LockedProviderCandidate:
    return LockedProviderCandidate(
        ordinal=ordinal,
        provider_ref=assessment.provider_ref,
        capability_binding_ref=assessment.binding_ref,
        executor_ref=assessment.executor_ref,
        input_adapter_ref=assessment.input_adapter_ref,
        output_adapter_ref=assessment.output_adapter_ref,
        prompt_ref=assessment.prompt_ref,
        model_route_ref=assessment.model_route_ref,
        governance_policy_ref=request.governance_policy_ref,
        timeout_seconds=request.timeout_seconds,
        max_attempts=request.max_attempts,
        max_cost=request.max_cost,
    )


def _assessment_key(item: CandidateAssessment) -> tuple[object, ...]:
    assert item.compatibility_class is not None
    return (
        _CLASS_ORDER[item.compatibility_class],
        -item.reliability,
        item.estimated_cost,
        item.estimated_latency_seconds,
        _ref_key(item.provider_ref),
        _ref_key(item.binding_ref),
    )


def _ref(resource: _VersionedResource) -> ResourceRefV5:
    return ResourceRefV5(
        id=resource.id,
        version=resource.version,
        content_sha256=resource.content_sha256,
    )


def _ref_key(ref: ResourceRefV5 | None) -> str:
    return "" if ref is None else f"{ref.id}@{ref.version}:{ref.content_sha256}"


def _string_list(value: object) -> list[str]:
    return [str(item) for item in value] if isinstance(value, list) else []


def _normalized_semantic(value: str) -> str:
    return " ".join(value.casefold().split())


def _agent_is_constrained(candidate: RegistryCandidate) -> bool:
    implementation = candidate.provider.resource.implementation
    return bool(
        candidate.prompt_ref
        and candidate.model_route_ref
        and implementation.get("approved") is True
        and isinstance(implementation.get("tool_allowlist"), list)
        and implementation.get("allow_nested_agents") is False
        and isinstance(implementation.get("max_depth"), int)
        and int(implementation["max_depth"]) >= 1
    )
