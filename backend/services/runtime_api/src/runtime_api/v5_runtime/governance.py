"""Non-bypassable governance over one exact Snapshot-locked candidate."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import NAMESPACE_URL, UUID, uuid5

from agent_contracts import (
    DataClassification,
    GovernanceDecision,
    LockedProviderCandidate,
    ResolutionOutcome,
    V5ErrorCode,
    V5ErrorDetail,
    content_sha256,
    resource_content_sha256,
)


class GovernanceBlocked(ValueError):
    def __init__(self, error: V5ErrorDetail) -> None:
        super().__init__(error.message)
        self.error = error


@dataclass(frozen=True, slots=True)
class GovernanceContext:
    workspace_id: UUID
    run_id: UUID
    action_execution_id: UUID
    actor_permissions: frozenset[str]
    required_permission: str
    data_classification: DataClassification
    external_transfer: bool
    external_transfer_allowed: bool
    risk_tags: frozenset[str]
    prohibited_risk_tags: frozenset[str]
    estimated_cost: float
    remaining_budget: float
    provider_healthy: bool
    provider_health_version: str
    tenant_policy_allowed: bool
    tenant_policy_version: str
    emergency_suspended: bool
    input_fields: tuple[str, ...]
    decided_at: datetime


class GovernanceEvaluator:
    def evaluate(
        self,
        candidate: LockedProviderCandidate,
        context: GovernanceContext,
    ) -> GovernanceDecision:
        reasons: set[str] = set()
        if context.required_permission not in context.actor_permissions:
            reasons.add("permission")
        if context.external_transfer and not context.external_transfer_allowed:
            reasons.add("data")
        if context.risk_tags & context.prohibited_risk_tags:
            reasons.add("risk")
        if context.estimated_cost > context.remaining_budget:
            reasons.add("cost")
        if not context.provider_healthy:
            reasons.add("health")
        if not context.tenant_policy_allowed:
            reasons.add("tenant_policy")
        if context.emergency_suspended:
            reasons.add("emergency_suspension")
        outcome = "DENIED" if reasons else "ALLOWED"
        reason_codes = sorted(reasons) or ["all_checks_passed"]
        facts = {
            "data_classification": str(context.data_classification),
            "external_transfer": context.external_transfer,
            "estimated_cost": context.estimated_cost,
            "remaining_budget": context.remaining_budget,
            "provider_healthy": context.provider_healthy,
            "provider_health_version": context.provider_health_version,
            "tenant_policy_version": context.tenant_policy_version,
            "emergency_suspended": context.emergency_suspended,
            "input_summary": {
                "field_names": sorted(context.input_fields),
                "value_count": len(context.input_fields),
                "values_redacted": True,
            },
        }
        identity = content_sha256(
            {
                "workspace_id": str(context.workspace_id),
                "run_id": str(context.run_id),
                "action_execution_id": str(context.action_execution_id),
                "candidate_ordinal": candidate.ordinal,
                "provider_ref": candidate.provider_ref.model_dump(mode="json"),
                "policy_ref": candidate.governance_policy_ref.model_dump(mode="json"),
                "outcome": outcome,
                "reason_codes": reason_codes,
                "evaluated_facts": facts,
                "decided_at": context.decided_at.isoformat(),
            }
        )
        decision = GovernanceDecision(
            id=uuid5(NAMESPACE_URL, f"v5:governance:{identity}"),
            workspace_id=context.workspace_id,
            run_id=context.run_id,
            action_execution_id=context.action_execution_id,
            candidate_ordinal=candidate.ordinal,
            provider_ref=candidate.provider_ref,
            policy_ref=candidate.governance_policy_ref,
            outcome=outcome,
            reason_codes=reason_codes,
            evaluated_facts=facts,
            decided_at=context.decided_at,
            content_sha256="0" * 64,
        )
        return decision.model_copy(
            update={"content_sha256": resource_content_sha256(decision)}
        )


def reject_policy_blocked_binding(outcome: ResolutionOutcome) -> None:
    if outcome == ResolutionOutcome.POLICY_BLOCKED:
        raise GovernanceBlocked(
            V5ErrorDetail(
                code=V5ErrorCode.POLICY_BLOCKED,
                message="Binding is POLICY_BLOCKED and cannot enter fallback",
                retryable=False,
                details={"fallback_allowed": False},
            )
        )
