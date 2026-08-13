"""Validation of complete automatic Provider locks before Snapshot publication."""

from __future__ import annotations

from typing import Protocol

from agent_contracts import (
    ExecutionBindingProposal,
    LockedProviderCandidate,
    LockedProviderResources,
    ResolutionOutcome,
    ResourceRefV5,
)


class _VersionedResource(Protocol):
    id: str
    version: int
    content_sha256: str


def locked_candidates_from_proposal(
    proposal: ExecutionBindingProposal,
) -> list[LockedProviderCandidate]:
    """Read the private build handoff and reject every incomplete automatic lock."""

    if proposal.resolution_outcome in {
        ResolutionOutcome.HUMAN_COVERED,
        ResolutionOutcome.GAP,
        ResolutionOutcome.POLICY_BLOCKED,
    }:
        raise ValueError(f"{proposal.resolution_outcome} has no automatic candidate lock")
    payload = proposal.limits.get("locked_candidates")
    if not isinstance(payload, list) or not payload:
        raise ValueError("locked_candidates are required for automatic coverage")
    candidates = [LockedProviderCandidate.model_validate(item) for item in payload]
    ordinals = [item.ordinal for item in candidates]
    if len(ordinals) != len(set(ordinals)):
        raise ValueError("candidate ordinal must be unique")
    if sorted(proposal.fallback_order) != sorted(ordinals):
        raise ValueError("fallback_order must lock every automatic candidate ordinal")
    proposal_bindings = {
        (item.id, item.version, item.content_sha256)
        for item in proposal.capability_binding_refs
    }
    candidate_bindings = {
        (
            item.capability_binding_ref.id,
            item.capability_binding_ref.version,
            item.capability_binding_ref.content_sha256,
        )
        for item in candidates
        if item.capability_binding_ref is not None
    }
    if candidate_bindings != proposal_bindings or len(candidate_bindings) != len(candidates):
        raise ValueError("capability_binding_ref lock mismatch")
    for item in candidates:
        if item.governance_policy_ref != proposal.governance_policy_ref:
            raise ValueError("governance_policy_ref lock mismatch")
        if proposal.resolution_outcome == ResolutionOutcome.ADAPTABLE and (
            item.input_adapter_ref is None or item.output_adapter_ref is None
        ):
            raise ValueError("ADAPTABLE requires input_adapter_ref and output_adapter_ref")
        if proposal.resolution_outcome == ResolutionOutcome.COMPOSABLE and (
            item.prompt_ref is None or item.model_route_ref is None
        ):
            raise ValueError("COMPOSABLE requires prompt_ref and model_route_ref")
    return sorted(candidates, key=lambda item: proposal.fallback_order.index(item.ordinal))


def locked_resources_from_proposal(
    proposal: ExecutionBindingProposal,
) -> list[LockedProviderResources]:
    """Validate the complete Registry definitions copied into the build handoff."""

    candidates = locked_candidates_from_proposal(proposal)
    payload = proposal.limits.get("locked_provider_resources")
    if not isinstance(payload, list) or not payload:
        raise ValueError("locked_provider_resources are required for automatic coverage")
    resources = [LockedProviderResources.model_validate(item) for item in payload]
    by_ordinal = {item.candidate_ordinal: item for item in resources}
    if len(by_ordinal) != len(resources) or set(by_ordinal) != {
        item.ordinal for item in candidates
    }:
        raise ValueError("locked Provider resource ordinal mismatch")
    for candidate in candidates:
        locked = by_ordinal[candidate.ordinal]
        if locked.stage_id != proposal.stage_id or locked.action_id != proposal.action_id:
            raise ValueError("locked Provider resources target a different Action")
        if candidate.provider_ref != _ref(locked.provider):
            raise ValueError("locked Provider resource ref mismatch")
        if candidate.capability_binding_ref != _ref(locked.binding):
            raise ValueError("locked Binding resource ref mismatch")
        if candidate.executor_ref != _ref(locked.executor):
            raise ValueError("locked Executor resource ref mismatch")
    return sorted(resources, key=lambda item: proposal.fallback_order.index(item.candidate_ordinal))


def _ref(resource: _VersionedResource) -> ResourceRefV5:
    return ResourceRefV5(
        id=resource.id,
        version=resource.version,
        content_sha256=resource.content_sha256,
    )
