from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from agent_contracts import (
    CapabilityDefinition,
    CapabilityDefinitionView,
    CapabilityProviderBinding,
    CapabilityProviderBindingView,
    CapabilityRequirement,
    ProviderDefinition,
    ProviderDefinitionView,
    ProviderExecutor,
    ProviderExecutorView,
    ResourceRefV5,
)
from algorithm_core import (
    RegistryCandidate,
    ResolutionRequest,
    evaluate_candidate,
    resolve_requirement,
)

HASH = "a" * 64
ACTOR = UUID("00000000-0000-4000-8000-000000000001")
NOW = datetime(2026, 8, 12, tzinfo=UTC)
POLICY_REF = ResourceRefV5(id="governance.default", version=1, content_sha256="b" * 64)
HUMAN_REF = ResourceRefV5(id="human.template.review", version=1, content_sha256="c" * 64)


@pytest.fixture
def requirement() -> CapabilityRequirement:
    return CapabilityRequirement(
        id="requirement:review:1",
        version=1,
        workflow_revision_ref=ResourceRefV5(id=str(ACTOR), version=1, content_sha256=HASH),
        stage_id="review",
        action_id="review",
        action_contract_ref=ResourceRefV5(id="review", version=1, content_sha256=HASH),
        required_semantics=["review submission"],
        compatibility={
            "input_schema": {"type": "object", "required": ["text"]},
            "standard_output_schema": {"type": "object", "required": ["approved"]},
            "acceptance": [],
        },
        risk_constraints={"data_classification": "INTERNAL", "risk_tags": []},
        non_functional_constraints={"timeout_seconds": 30, "minimum_reliability": 0.9},
        content_sha256=HASH,
    )


def _ref(resource: Any) -> ResourceRefV5:
    return ResourceRefV5(
        id=str(resource.id),
        version=int(resource.version),
        content_sha256=str(resource.content_sha256),
    )


def _view(resource, *, status=None):
    view_type = {
        CapabilityDefinition: CapabilityDefinitionView,
        ProviderDefinition: ProviderDefinitionView,
        CapabilityProviderBinding: CapabilityProviderBindingView,
        ProviderExecutor: ProviderExecutorView,
    }[type(resource)]
    effective_status = status or (
        "VERIFIED"
        if isinstance(resource, (CapabilityDefinition, CapabilityProviderBinding))
        else "ACTIVE"
    )
    return view_type(
        resource=resource,
        status=effective_status,
        created_by=ACTOR,
        created_at=NOW,
        updated_by=ACTOR,
        updated_at=NOW,
    )


def _candidate(
    requirement: CapabilityRequirement,
    *,
    kind: str = "FUNCTION",
    mismatched_schemas: bool = False,
    adapters: bool = False,
    agent: bool = False,
    reliability: float = 0.99,
) -> RegistryCandidate:
    capability = CapabilityDefinition(
        id=f"capability.{kind.casefold()}",
        version=1,
        name="Stable semantic capability",
        description="Contract-bound",
        semantic_input_schema=(
            {"type": "object", "required": ["source"]}
            if mismatched_schemas
            else requirement.compatibility["input_schema"]
        ),
        semantic_output_schema=(
            {"type": "object", "required": ["result"]}
            if mismatched_schemas
            else requirement.compatibility["standard_output_schema"]
        ),
        constraints={"semantics": requirement.required_semantics},
        content_sha256=HASH,
    )
    provider = ProviderDefinition(
        id=f"provider.{kind.casefold()}",
        version=1,
        kind=kind,
        implementation=(
            {
                "approved": True,
                "entrypoint": "package:call",
                "tool_allowlist": ["capability.function"],
                "allow_nested_agents": False,
                "max_depth": 2,
            }
            if agent
            else {"entrypoint": "package:call"}
        ),
        required_executor_kind=f"{kind.casefold()}-executor",
        content_sha256="d" * 64,
    )
    binding = CapabilityProviderBinding(
        id=f"binding.{kind.casefold()}",
        version=1,
        capability_ref=_ref(capability),
        provider_ref=_ref(provider),
        input_adapter_ref=(
            ResourceRefV5(id="adapter.input", version=1, content_sha256="e" * 64)
            if adapters
            else None
        ),
        output_adapter_ref=(
            ResourceRefV5(id="adapter.output", version=1, content_sha256="f" * 64)
            if adapters
            else None
        ),
        compatibility={},
        allowed_executor_kinds=[f"{kind.casefold()}-executor"],
        content_sha256="1" * 64,
    )
    executor = ProviderExecutor(
        id=f"executor.{kind.casefold()}",
        version=1,
        kind=f"{kind.casefold()}-executor",
        supported_provider_kinds=[kind],
        config_sha256="2" * 64,
        artifact_sha256="3" * 64,
        deployment_allowlist=["package:call"],
        content_sha256="4" * 64,
    )
    return RegistryCandidate(
        capability=_view(capability),
        provider=_view(provider),
        binding=_view(binding),
        executor=_view(executor),
        input_adapter_ref=binding.input_adapter_ref,
        output_adapter_ref=binding.output_adapter_ref,
        prompt_ref=(
            ResourceRefV5(id="prompt.agent", version=1, content_sha256="5" * 64)
            if agent
            else None
        ),
        model_route_ref=(
            ResourceRefV5(id="model.route", version=1, content_sha256="6" * 64)
            if agent
            else None
        ),
        reliability=reliability,
        estimated_cost=0.2,
        estimated_latency_seconds=2,
    )


def _policy(*, denied: bool = False, adapters: RegistryCandidate | None = None):
    approved = []
    if adapters is not None:
        approved = [
            f"{adapters.input_adapter_ref.id}@1:{adapters.input_adapter_ref.content_sha256}",
            f"{adapters.output_adapter_ref.id}@1:{adapters.output_adapter_ref.content_sha256}",
        ]
    return {
        "permission_granted": not denied,
        "allowed_data_classifications": ["INTERNAL"],
        "approved_adapter_refs": approved,
        "remaining_budget": 10,
    }


@pytest.mark.parametrize(
    ("mode", "compatible", "reason"),
    [
        ("exact", True, "contract_exact"),
        ("adapter", True, "approved_adapter"),
        ("schema_mismatch", False, "output_schema_incompatible"),
        ("permission_denied", False, "policy_permission_denied"),
    ],
)
def test_candidate_assessment(
    requirement: CapabilityRequirement, mode: str, compatible: bool, reason: str
) -> None:
    candidate = _candidate(
        requirement,
        mismatched_schemas=mode in {"adapter", "schema_mismatch"},
        adapters=mode == "adapter",
    )
    assessment = evaluate_candidate(
        requirement,
        candidate,
        _policy(
            denied=mode == "permission_denied",
            adapters=candidate if mode == "adapter" else None,
        ),
    )
    assert assessment.compatible is compatible
    assert reason in assessment.reasons


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("exact", "EXACT_MATCH"),
        ("adapter", "ADAPTABLE"),
        ("agent", "COMPOSABLE"),
        ("human", "HUMAN_COVERED"),
        ("none", "GAP"),
        ("blocked", "POLICY_BLOCKED"),
    ],
)
def test_six_resolution_outcomes(
    requirement: CapabilityRequirement, case: str, expected: str
) -> None:
    assessments = ()
    human_ref = HUMAN_REF if case == "human" else None
    human_blocked = False
    if case in {"exact", "adapter", "agent", "blocked"}:
        candidate = _candidate(
            requirement,
            kind="AGENT" if case == "agent" else "FUNCTION",
            mismatched_schemas=case == "adapter",
            adapters=case == "adapter",
            agent=case == "agent",
        )
        assessment = evaluate_candidate(
            requirement,
            candidate,
            _policy(denied=case == "blocked", adapters=candidate if case == "adapter" else None),
        )
        assessments = (assessment,)
    report = resolve_requirement(
        ResolutionRequest(
            requirement=requirement,
            assessments=assessments,
            governance_policy_ref=POLICY_REF,
            human_template_ref=human_ref,
            human_policy_blocked=human_blocked,
        )
    )
    assert report.outcome == expected


def test_resolution_sorting_and_hash_are_repository_order_independent(
    requirement: CapabilityRequirement,
) -> None:
    high = _candidate(requirement, reliability=0.99)
    low = _candidate(requirement, reliability=0.91)
    low = replace(
        low,
        provider=_view(
            low.provider.resource.model_copy(update={"id": "provider.function-low"})
        ),
    )
    # Keep the copied Binding and Executor identities coherent for the second candidate.
    provider = low.provider.resource
    binding = low.binding.resource.model_copy(
        update={"provider_ref": _ref(provider), "id": "binding.function-low"}
    )
    executor = low.executor.resource.model_copy(
        update={
            "deployment_allowlist": ["package:call"],
            "id": "executor.function-low",
        }
    )
    low = replace(
        low,
        binding=_view(binding),
        executor=_view(executor),
    )
    assessments = tuple(
        evaluate_candidate(requirement, item, _policy()) for item in (low, high)
    )
    forward = resolve_requirement(
        ResolutionRequest(requirement, assessments, POLICY_REF)
    )
    reverse = resolve_requirement(
        ResolutionRequest(requirement, tuple(reversed(assessments)), POLICY_REF)
    )
    assert [item.provider_ref.id for item in forward.ordered_candidates] == [
        "provider.function",
        "provider.function-low",
    ]
    assert forward.content_sha256 == reverse.content_sha256
