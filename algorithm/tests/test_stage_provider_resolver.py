from __future__ import annotations

from agent_contracts import (
    BusinessStageSpec,
    CapabilityPackageSpec,
    CapabilityPackageStatus,
    CapabilityPlanningSpec,
    CapabilityRiskProfile,
    CapabilitySpec,
    SkillSpec,
    StageExecutionPolicy,
)
from algorithm_core import StageProviderResolver


def _package(
    *,
    permission: str | None = None,
    status: str = "stable",
    risk_overrides: dict[str, object] | None = None,
) -> CapabilityPackageSpec:
    risk = {
        "side_effect": "read",
        "required_permissions": [permission] if permission else [],
        "reliability": 0.9,
        **(risk_overrides or {}),
    }
    capability = CapabilitySpec(
        id="contract.match",
        version="1.0.0",
        status=status,
        input_schema={"type": "object", "required": ["invoice"]},
        output_schema={
            "type": "object",
            "properties": {"contract_id": {"type": "string"}},
            "required": ["contract_id"],
        },
        requires=["invoice"],
        provides=["contract_id"],
        planning=CapabilityPlanningSpec(intents=["匹配合同"]),
        risk=CapabilityRiskProfile.model_validate(risk),
        package_id="contracts.package",
        runtime_entrypoint="contract.match",
        content_sha256="a" * 64,
    )
    return CapabilityPackageSpec(
        id="contracts.package",
        version="1.0.0",
        status=CapabilityPackageStatus(status),
        runtime_kind="function",
        artifact_ref="builtin://registry",
        content_sha256="b" * 64,
        capabilities=[capability],
    )


def _stage() -> BusinessStageSpec:
    return BusinessStageSpec(
        id="contract_match",
        name="合同匹配",
        objective="为发票匹配合同",
        input_schema={"type": "object", "required": ["invoice"]},
        output_schema={
            "type": "object",
            "properties": {"contract_id": {"type": "string"}},
            "required": ["contract_id"],
        },
    )


def test_resolver_returns_exact_runtime_dependency_snapshot() -> None:
    resolution = StageProviderResolver().resolve(
        stage=_stage(),
        packages=[_package()],
        state={"invoice": {}},
        actor_permissions=frozenset(),
    )

    assert len(resolution.candidates) == 1
    selected = resolution.candidates[0]
    assert selected.capability_id == "contract.match"
    assert selected.capability_sha256 == "a" * 64
    assert selected.package_sha256 == "b" * 64
    assert selected.risk["decision"] == "allowed"
    assert selected.risk["profile"]["side_effect"] == "read"


def test_resolver_hard_filters_permissions_and_missing_inputs() -> None:
    resolution = StageProviderResolver().resolve(
        stage=_stage(),
        packages=[_package(permission="contract.read")],
        state={},
        actor_permissions=frozenset(),
    )

    assert not resolution.candidates
    assert set(resolution.rejected[0]["reasons"]) == {
        "missing_inputs",
        "missing_permissions",
    }


def test_resolver_hard_filters_risk_boundaries_before_scoring() -> None:
    stage = _stage().model_copy(
        update={
            "execution_policy": StageExecutionPolicy(
                allowed_data_classes=["public"],
                max_failure_impact="low",
            )
        }
    )
    resolution = StageProviderResolver().resolve(
        stage=stage,
        packages=[
            _package(
                risk_overrides={
                    "side_effect": "write",
                    "data_classes": ["restricted"],
                    "external_transfer": True,
                    "approval_required": True,
                    "failure_impact": "high",
                }
            )
        ],
        state={"invoice": {}},
        actor_permissions=frozenset(),
    )

    assert not resolution.candidates
    assert set(resolution.rejected[0]["reasons"]) == {
        "approval_required",
        "data_classes",
        "external_transfer",
        "failure_impact",
        "side_effect",
    }


def test_resolver_discovers_skill_and_agent_providers() -> None:
    skill = SkillSpec(
        id="contract.review-agent",
        version="1.0.0",
        status="stable",
        input_schema={"type": "object", "required": ["invoice"]},
        output_schema={
            "type": "object",
            "properties": {"contract_id": {"type": "string"}},
            "required": ["contract_id"],
        },
        planning=CapabilityPlanningSpec(intents=["匹配合同"]),
        risk=CapabilityRiskProfile(side_effect="read", reliability=0.95),
        execution_mode="constrained_agent",
        package_id="contracts.agent-package",
        runtime_entrypoint="contract.review-agent",
        content_sha256="c" * 64,
    )
    package = CapabilityPackageSpec(
        id="contracts.agent-package",
        version="1.0.0",
        status=CapabilityPackageStatus.STABLE,
        runtime_kind="function",
        artifact_ref="builtin://registry",
        content_sha256="d" * 64,
        skills=[skill],
    )

    resolution = StageProviderResolver().resolve(
        stage=_stage(),
        packages=[package],
        state={"invoice": {}},
        actor_permissions=frozenset(),
    )

    assert [item.capability_id for item in resolution.candidates] == [
        "contract.review-agent"
    ]


def test_catalog_update_changes_new_resolution_without_mutating_old_snapshot() -> None:
    resolver = StageProviderResolver()
    old_resolution = resolver.resolve(
        stage=_stage(),
        packages=[_package()],
        state={"invoice": {}},
        actor_permissions=frozenset(),
    )
    new_capability = CapabilitySpec(
        id="contract.match.v2",
        version="2.0.0",
        status="stable",
        input_schema={"type": "object", "required": ["invoice"]},
        output_schema={
            "type": "object",
            "properties": {"contract_id": {"type": "string"}},
            "required": ["contract_id"],
        },
        requires=["invoice"],
        provides=["contract_id"],
        planning=CapabilityPlanningSpec(intents=["匹配合同"]),
        risk=CapabilityRiskProfile(side_effect="read", reliability=0.99),
        package_id="contracts.package.v2",
        runtime_entrypoint="contract.match.v2",
        content_sha256="e" * 64,
    )
    new_package = CapabilityPackageSpec(
        id="contracts.package.v2",
        version="2.0.0",
        status=CapabilityPackageStatus.STABLE,
        runtime_kind="function",
        artifact_ref="builtin://registry",
        content_sha256="f" * 64,
        capabilities=[new_capability],
    )
    new_resolution = resolver.resolve(
        stage=_stage(),
        packages=[_package(), new_package],
        state={"invoice": {}},
        actor_permissions=frozenset(),
    )

    assert old_resolution.candidates[0].capability_id == "contract.match"
    assert new_resolution.candidates[0].capability_id == "contract.match.v2"
    assert old_resolution.candidates[0].capability_sha256 == "a" * 64
