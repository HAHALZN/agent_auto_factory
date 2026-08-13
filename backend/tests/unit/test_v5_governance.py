from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID

import pytest
from agent_contracts import LockedProviderCandidate, ResourceRefV5
from runtime_api.v5_runtime.governance import (
    GovernanceBlocked,
    GovernanceContext,
    GovernanceEvaluator,
    reject_policy_blocked_binding,
)

WORKSPACE = UUID("00000000-0000-4000-8000-000000000001")
RUN = UUID("00000000-0000-4000-8000-000000000002")
ACTION = UUID("00000000-0000-4000-8000-000000000003")
NOW = datetime(2026, 8, 12, tzinfo=UTC)


@pytest.fixture
def candidate() -> LockedProviderCandidate:
    return LockedProviderCandidate(
        ordinal=0,
        provider_ref=ResourceRefV5(
            id="provider.review", version=1, content_sha256="a" * 64
        ),
        capability_binding_ref=ResourceRefV5(
            id="binding.review", version=1, content_sha256="b" * 64
        ),
        executor_ref=ResourceRefV5(
            id="executor.function", version=1, content_sha256="c" * 64
        ),
        governance_policy_ref=ResourceRefV5(
            id="governance.default", version=1, content_sha256="d" * 64
        ),
        timeout_seconds=30,
        max_attempts=1,
        max_cost=1,
    )


@pytest.fixture
def context() -> GovernanceContext:
    return GovernanceContext(
        workspace_id=WORKSPACE,
        run_id=RUN,
        action_execution_id=ACTION,
        actor_permissions=frozenset({"execute:review"}),
        required_permission="execute:review",
        data_classification="INTERNAL",
        external_transfer=False,
        external_transfer_allowed=True,
        risk_tags=frozenset(),
        prohibited_risk_tags=frozenset(),
        estimated_cost=0.5,
        remaining_budget=10,
        provider_healthy=True,
        provider_health_version="health-7",
        tenant_policy_allowed=True,
        tenant_policy_version="policy-3",
        emergency_suspended=False,
        input_fields=("case_id", "document"),
        decided_at=NOW,
    )


@pytest.mark.parametrize(
    ("dimension", "changes"),
    [
        ("permission", {"actor_permissions": frozenset()}),
        ("data", {"external_transfer": True, "external_transfer_allowed": False}),
        (
            "risk",
            {
                "risk_tags": frozenset({"regulated"}),
                "prohibited_risk_tags": frozenset({"regulated"}),
            },
        ),
        ("cost", {"estimated_cost": 11.0}),
        ("health", {"provider_healthy": False}),
        ("tenant_policy", {"tenant_policy_allowed": False}),
    ],
)
def test_any_governance_denial_rejects_candidate(
    candidate: LockedProviderCandidate,
    context: GovernanceContext,
    dimension: str,
    changes: dict[str, object],
) -> None:
    decision = GovernanceEvaluator().evaluate(candidate, replace(context, **changes))
    assert decision.outcome == "DENIED"
    assert decision.provider_ref == candidate.provider_ref
    assert dimension in decision.reason_codes


def test_governance_audit_is_deterministic_and_redacted(
    candidate: LockedProviderCandidate, context: GovernanceContext
) -> None:
    first = GovernanceEvaluator().evaluate(candidate, context)
    second = GovernanceEvaluator().evaluate(candidate, context)
    assert first == second
    assert first.outcome == "ALLOWED"
    assert first.content_sha256 == second.content_sha256
    rendered = first.model_dump_json()
    assert "case_id" in rendered
    assert "document" in rendered
    assert "secret-value" not in rendered
    summary = first.evaluated_facts["input_summary"]
    assert isinstance(summary, dict)
    assert summary["values_redacted"] is True


def test_emergency_suspension_overrides_historical_snapshot_health(
    candidate: LockedProviderCandidate, context: GovernanceContext
) -> None:
    decision = GovernanceEvaluator().evaluate(
        candidate, replace(context, emergency_suspended=True, provider_healthy=True)
    )
    assert decision.outcome == "DENIED"
    assert decision.reason_codes == ["emergency_suspension"]


def test_policy_blocked_binding_never_enters_candidate_fallback() -> None:
    with pytest.raises(GovernanceBlocked) as caught:
        reject_policy_blocked_binding("POLICY_BLOCKED")
    assert caught.value.error.code == "POLICY_BLOCKED"
    assert caught.value.error.details["fallback_allowed"] is False
