from __future__ import annotations

import re
from collections.abc import Mapping
from typing import ClassVar

from agent_contracts import (
    CapabilityRiskProfile,
    CapabilitySpec,
    RequirementContextRevision,
    RiskDecision,
    SkillSpec,
)


class RiskEvaluator:
    """Compute planning risk from capability metadata and current requirement facts."""

    _SIDE_EFFECT_SCORE: ClassVar[dict[str, float]] = {
        "none": 0.0,
        "read": 0.05,
        "external_read": 0.25,
        "notify": 0.45,
        "write": 0.65,
        "destructive": 0.95,
    }
    _DATA_SCORE: ClassVar[dict[str, float]] = {
        "public": 0.0,
        "internal": 0.05,
        "confidential": 0.18,
        "pii": 0.25,
        "sensitive_personal": 0.30,
        "medical_sensitive": 0.35,
    }

    def evaluate(
        self,
        subject: CapabilitySpec | SkillSpec,
        *,
        context: RequirementContextRevision,
        permissions: frozenset[str],
    ) -> RiskDecision:
        active = context.active_facts()
        missing_permissions = sorted(set(subject.risk.required_permissions) - permissions)
        missing_facts = sorted(
            field.key
            for field in subject.planning.requirement_contract
            if field.required
            and field.default is None
            and field.key not in active
            and self._condition_applies(field.required_when, active)
        )
        approval_key = f"authorization.approval_{_fact_segment(subject.id)}"
        approval_fact = active.get(approval_key)
        approval_confirmed = approval_fact is not None and approval_fact.value is True
        if subject.risk.approval_required and not approval_confirmed:
            missing_facts.append(approval_key)
        reasons: list[str] = []
        if missing_permissions:
            return RiskDecision(
                subject_id=subject.id,
                decision="forbidden",
                level="critical",
                score=1.0,
                reasons=[f"缺少权限：{', '.join(missing_permissions)}"],
                required_fact_keys=missing_facts,
            )

        profile = subject.risk
        score = self._score(profile)
        risk_acceptance_key = f"authorization.risk_accept_{_fact_segment(subject.id)}"
        risk_acceptance = active.get(risk_acceptance_key)
        risk_accepted = risk_acceptance is not None and risk_acceptance.value is True
        if score >= 0.5 and not profile.approval_required and not risk_accepted:
            missing_facts.append(risk_acceptance_key)
        missing_facts = sorted(set(missing_facts))
        if profile.external_transfer:
            external_allowed = active.get("policy.external_transfer_allowed")
            if external_allowed is not None and external_allowed.value is False:
                return RiskDecision(
                    subject_id=subject.id,
                    decision="forbidden",
                    level="critical",
                    score=1.0,
                    reasons=["当前需求明确禁止数据外传"],
                    required_fact_keys=missing_facts,
                )
            reasons.append("能力会向外部系统传输数据")
        if profile.side_effect in {"notify", "write", "destructive"}:
            reasons.append(f"能力包含 {profile.side_effect} 副作用")
        if profile.approval_required and not approval_confirmed:
            reasons.append("能力要求人工审批")
        if missing_facts:
            reasons.append(f"缺少能力必需事实：{', '.join(missing_facts)}")

        if profile.side_effect == "destructive" and not profile.approval_required:
            return RiskDecision(
                subject_id=subject.id,
                decision="forbidden",
                level="critical",
                score=1.0,
                reasons=["破坏性能力缺少强制审批声明"],
                required_fact_keys=missing_facts,
            )
        if score >= 0.75:
            level = "critical"
        elif score >= 0.5:
            level = "high"
        elif score >= 0.25:
            level = "medium"
        else:
            level = "low"
        confirmation = bool(missing_facts)
        return RiskDecision(
            subject_id=subject.id,
            decision="requires_confirmation" if confirmation else "allowed",
            level=level,
            score=score,
            reasons=reasons,
            required_fact_keys=missing_facts,
        )

    def _score(self, profile: CapabilityRiskProfile) -> float:
        data_score = max(
            (self._DATA_SCORE.get(item, 0.15) for item in profile.data_classes),
            default=0.0,
        )
        score = self._SIDE_EFFECT_SCORE[profile.side_effect]
        score += data_score
        score += 0.15 if profile.external_transfer else 0
        score += 0.10 if profile.approval_required else 0
        failure_score = {
            "low": 0.0,
            "medium": 0.04,
            "high": 0.10,
        }[profile.failure_impact]
        score += failure_score
        score += min(profile.estimated_cost / 10.0, 0.10)
        score += min(profile.estimated_latency_seconds / 300.0, 0.05)
        score += (1 - profile.reliability) * 0.10
        return min(score, 1.0)

    @staticmethod
    def _condition_applies(condition: object, active: Mapping[str, object]) -> bool:
        if not condition:
            return True
        if not isinstance(condition, dict):
            return True
        key = condition.get("fact_key")
        expected = condition.get("equals")
        fact = active.get(str(key))
        return fact is not None and getattr(fact, "value", None) == expected


def _fact_segment(value: str) -> str:
    return re.sub(r"[^a-z0-9_-]+", "_", value.lower()).strip("_")
