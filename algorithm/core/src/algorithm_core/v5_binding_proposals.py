"""Convert deterministic resolution reports into reviewable, immutable proposals."""

from __future__ import annotations

from typing import Literal
from uuid import NAMESPACE_URL, uuid5

from agent_contracts import (
    ActionExecutionStrategy,
    CapabilityGap,
    CapabilityResolutionReport,
    ExecutionBindingProposal,
    GapStatus,
    ResolutionOutcome,
    ResourceRefV5,
    content_sha256,
    resource_content_sha256,
)

_HUMAN_POLICY_REF = ResourceRefV5(
    id="governance.human-primary",
    version=1,
    content_sha256="b" * 64,
)


def propose_execution_binding(
    report: CapabilityResolutionReport,
) -> tuple[ExecutionBindingProposal, CapabilityGap | None]:
    """Build a proposal without confirming it or mutating any Registry resource."""

    gap = _gap(report) if report.gap_required else None
    policy_ref = (
        report.ordered_candidates[0].governance_policy_ref
        if report.ordered_candidates
        else _HUMAN_POLICY_REF
    )
    validators = _validator_refs(report)
    strategy = _strategy(report.outcome)
    binding_refs = _unique_refs(
        [
            candidate.capability_binding_ref
            for candidate in report.ordered_candidates
            if candidate.capability_binding_ref is not None
        ]
    )
    limits = _limits(report)
    fallback_order = (
        [candidate.ordinal for candidate in report.ordered_candidates]
        if report.ordered_candidates
        else [0]
    )
    proposal = ExecutionBindingProposal(
        id=uuid5(NAMESPACE_URL, f"v5:proposal:{report.content_sha256}"),
        version=1,
        stage_id=report.requirement.stage_id,
        action_id=report.requirement.action_id,
        action_contract_ref=report.requirement.action_contract_ref,
        strategy=strategy,
        human_template_ref=report.human_template_ref,
        capability_binding_refs=binding_refs,
        fallback_order=fallback_order,
        limits=limits,
        governance_policy_ref=policy_ref,
        action_validator_refs=validators,
        stage_validator_refs=validators,
        resolution_outcome=report.outcome,
        capability_gap_ref=(
            ResourceRefV5(id=str(gap.id), version=gap.version, content_sha256=gap.content_sha256)
            if gap is not None
            else None
        ),
        status="PROPOSED",
        content_hash="0" * 64,
    )
    return (
        proposal.model_copy(update={"content_hash": resource_content_sha256(proposal)}),
        gap,
    )


def _gap(report: CapabilityResolutionReport) -> CapabilityGap:
    if report.outcome is ResolutionOutcome.POLICY_BLOCKED:
        raise ValueError("POLICY_BLOCKED cannot produce a Capability Gap")
    requirement = report.requirement
    dedupe_key = content_sha256(
        {
            "requirement_id": requirement.id,
            "workflow_revision_ref": requirement.workflow_revision_ref.model_dump(mode="json"),
            "stage_id": requirement.stage_id,
            "action_id": requirement.action_id,
            "expected_contract": requirement.compatibility,
            "constraints": {
                "risk": requirement.risk_constraints,
                "non_functional": requirement.non_functional_constraints,
            },
        }
    )
    gap = CapabilityGap(
        id=uuid5(NAMESPACE_URL, f"v5:capability-gap:{dedupe_key}"),
        dedupe_key=dedupe_key,
        requirement_ref=ResourceRefV5(
            id=requirement.id,
            version=requirement.version,
            content_sha256=requirement.content_sha256,
        ),
        workflow_revision_ref=requirement.workflow_revision_ref,
        stage_id=requirement.stage_id,
        action_id=requirement.action_id,
        resolution_outcome=report.outcome,
        human_covered=report.outcome is ResolutionOutcome.HUMAN_COVERED,
        missing_reason=", ".join(report.reason_codes) or "no compatible Provider",
        expected_contract=requirement.compatibility,
        constraints={
            "risk": requirement.risk_constraints,
            "non_functional": requirement.non_functional_constraints,
        },
        priority=_priority(requirement.risk_constraints),
        owner_id=None,
        version=1,
        status=GapStatus.OPEN,
        resolution=None,
        content_sha256="0" * 64,
    )
    return gap.model_copy(update={"content_sha256": resource_content_sha256(gap)})


def _validator_refs(report: CapabilityResolutionReport) -> list[ResourceRefV5]:
    acceptance = report.requirement.compatibility.get("acceptance", [])
    refs = []
    if isinstance(acceptance, list):
        for item in acceptance:
            if isinstance(item, dict) and isinstance(item.get("validator_ref"), dict):
                refs.append(ResourceRefV5.model_validate(item["validator_ref"]))
    if not refs:
        raise ValueError("Action requirement has no locked validator")
    return _unique_refs(refs)


def _strategy(outcome: ResolutionOutcome) -> ActionExecutionStrategy:
    if outcome is ResolutionOutcome.COMPOSABLE:
        return ActionExecutionStrategy.AGENT_WITH_HUMAN_FALLBACK
    if outcome in {
        ResolutionOutcome.EXACT_MATCH,
        ResolutionOutcome.ADAPTABLE,
    }:
        return ActionExecutionStrategy.AUTO_WITH_HUMAN_FALLBACK
    return ActionExecutionStrategy.HUMAN_PRIMARY


def _limits(report: CapabilityResolutionReport) -> dict[str, object]:
    if report.ordered_candidates:
        return {
            "timeout_seconds": max(item.timeout_seconds for item in report.ordered_candidates),
            "max_attempts": max(item.max_attempts for item in report.ordered_candidates),
            "max_cost": sum(item.max_cost or 0 for item in report.ordered_candidates),
            "locked_candidates": [
                item.model_dump(mode="json") for item in report.ordered_candidates
            ],
        }
    return {"timeout_seconds": 3600, "max_attempts": 1, "max_cost": None}


def _priority(risk: dict[str, object]) -> Literal["MEDIUM", "HIGH", "CRITICAL"]:
    raw_tags = risk.get("risk_tags", [])
    tags = (
        {str(item).casefold() for item in raw_tags}
        if isinstance(raw_tags, list)
        else set()
    )
    data_class = str(risk.get("data_classification", ""))
    if data_class == "RESTRICTED" or "safety-critical" in tags:
        return "CRITICAL"
    if data_class == "CONFIDENTIAL" or tags:
        return "HIGH"
    return "MEDIUM"


def _unique_refs(refs: list[ResourceRefV5]) -> list[ResourceRefV5]:
    seen: set[tuple[str, int, str]] = set()
    result: list[ResourceRefV5] = []
    for ref in refs:
        key = (ref.id, ref.version, ref.content_sha256)
        if key not in seen:
            seen.add(key)
            result.append(ref)
    return result
