from __future__ import annotations

from agent_contracts import (
    CapabilityPackageSpec,
    CapabilityRiskProfile,
    CapabilitySpec,
    RiskDecision,
    SkillSpec,
    WorkflowGraph,
    WorkflowGraphV4,
)
from agent_contracts.base import StrictModel
from pydantic import Field


class ExecutionPolicyReport(StrictModel):
    allowed: bool
    errors: list[str] = Field(default_factory=list)


class ExecutionPolicyEvaluator:
    """Enforce immutable release/runtime rules without interpreting user language."""

    def evaluate(
        self,
        *,
        graph: WorkflowGraph | WorkflowGraphV4,
        packages: list[CapabilityPackageSpec],
        risk_decisions: list[RiskDecision],
        actor_permissions: frozenset[str],
    ) -> ExecutionPolicyReport:
        errors: list[str] = []
        members: dict[tuple[str, str], CapabilitySpec | SkillSpec] = {}
        for package in packages:
            if package.status.value not in {"verified", "stable"}:
                continue
            for capability in package.capabilities:
                members[(capability.id, capability.version)] = capability
            for skill in package.skills:
                members[(skill.id, skill.version)] = skill
        decisions = {item.subject_id: item for item in risk_decisions}
        for node in graph.nodes:
            ref = getattr(node, "ref", None)
            if ref is None:
                continue
            member = members.get((ref.id, ref.version))
            if member is None:
                errors.append(
                    f"node {node.id} has no verified package member "
                    f"{ref.id}@{ref.version}"
                )
                continue
            if ref.content_sha256 and member.content_sha256 != ref.content_sha256:
                errors.append(f"node {node.id} package member hash does not match its lock")
            missing = sorted(set(member.risk.required_permissions) - actor_permissions)
            if missing:
                errors.append(
                    f"node {node.id} requires missing permissions: {', '.join(missing)}"
                )
            errors.extend(self._profile_errors(node.id, member.risk, decisions.get(member.id)))
        return ExecutionPolicyReport(allowed=not errors, errors=errors)

    @staticmethod
    def _profile_errors(
        node_id: str,
        profile: CapabilityRiskProfile,
        decision: RiskDecision | None,
    ) -> list[str]:
        errors: list[str] = []
        if profile.side_effect == "destructive" and not profile.approval_required:
            errors.append(f"node {node_id} has destructive effects without mandatory approval")
        if decision is None or decision.decision != "allowed":
            errors.append(f"node {node_id} has no locked allowed risk decision")
        if profile.approval_required and decision is not None and decision.decision != "allowed":
            errors.append(f"node {node_id} approval was not confirmed")
        return errors
