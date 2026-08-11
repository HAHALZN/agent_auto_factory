from __future__ import annotations

import re
from datetime import UTC, datetime

from agent_contracts import (
    AgentToolLock,
    BusinessStageSpec,
    CapabilityPackageSpec,
    CapabilitySpec,
    ConstrainedAgentSpec,
    ProviderResolution,
    ProviderResolutionCandidate,
    SkillSpec,
    content_sha256,
)
from agent_contracts.base import JsonObject
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import Version


class StageProviderResolver:
    """Deterministically resolve an execution provider from a run catalog snapshot."""

    def resolve(
        self,
        *,
        stage: BusinessStageSpec,
        packages: list[CapabilityPackageSpec],
        state: JsonObject,
        actor_permissions: frozenset[str],
        attempted_refs: frozenset[tuple[str, str]] = frozenset(),
        runtime_version: str = "2.0.0",
    ) -> ProviderResolution:
        candidates: list[ProviderResolutionCandidate] = []
        rejected: list[JsonObject] = []
        expected_outputs = set(stage.output_schema.get("required") or [])
        available_inputs = set(state)
        policy = stage.execution_policy
        for package in packages:
            package_reasons: list[str] = []
            if package.status.value not in policy.acceptable_package_statuses:
                package_reasons.append("package_status")
            if package.runtime_kind not in policy.allowed_provider_types:
                package_reasons.append("provider_type")
            members: list[CapabilitySpec | SkillSpec] = [
                *package.capabilities,
                *package.skills,
            ]
            for capability in members:
                reasons = list(package_reasons)
                ref = (capability.id, capability.version)
                if ref in attempted_refs:
                    reasons.append("already_attempted")
                if capability.status not in policy.acceptable_package_statuses:
                    reasons.append("capability_status")
                runtime_compatibility = (
                    capability.runtime_compatibility
                    if isinstance(capability, CapabilitySpec)
                    else ">=2.0.0,<3.0.0"
                )
                try:
                    runtime_compatible = Version(runtime_version) in SpecifierSet(
                        runtime_compatibility
                    )
                except InvalidSpecifier:
                    runtime_compatible = False
                if not runtime_compatible:
                    reasons.append("runtime_incompatible")
                missing_permissions = sorted(
                    set(capability.risk.required_permissions) - actor_permissions
                )
                if missing_permissions:
                    reasons.append("missing_permissions")
                if capability.risk.side_effect not in policy.allowed_side_effects:
                    reasons.append("side_effect")
                if (
                    policy.allowed_data_classes is not None
                    and not set(capability.risk.data_classes).issubset(
                        policy.allowed_data_classes
                    )
                ):
                    reasons.append("data_classes")
                if capability.risk.external_transfer and not policy.allow_external_transfer:
                    reasons.append("external_transfer")
                if capability.risk.approval_required and not policy.allow_approval_required:
                    reasons.append("approval_required")
                impact_rank = {"low": 0, "medium": 1, "high": 2}
                if (
                    impact_rank[capability.risk.failure_impact]
                    > impact_rank[policy.max_failure_impact]
                ):
                    reasons.append("failure_impact")
                required_inputs = set(capability.input_schema.get("required") or [])
                if isinstance(capability, CapabilitySpec):
                    required_inputs.update(capability.requires)
                if not required_inputs.issubset(available_inputs):
                    reasons.append("missing_inputs")
                provided_outputs = set(
                    (capability.output_schema.get("properties") or {}).keys()
                )
                if isinstance(capability, CapabilitySpec):
                    provided_outputs.update(capability.provides)
                if not expected_outputs.issubset(provided_outputs):
                    reasons.append("output_contract")
                if (
                    policy.max_total_cost is not None
                    and capability.risk.estimated_cost > policy.max_total_cost
                ):
                    reasons.append("cost_budget")
                if reasons:
                    rejected.append(
                        {
                            "capability_id": capability.id,
                            "capability_version": capability.version,
                            "package_id": package.id,
                            "reasons": sorted(set(reasons)),
                            "risk": {
                                "decision": "rejected",
                                "profile": capability.risk.model_dump(mode="json"),
                            },
                        }
                    )
                    continue
                lexical = _overlap(
                    stage.objective,
                    " ".join(
                        [
                            capability.id,
                            capability.planning.stage or "",
                            *capability.planning.intents,
                            *capability.planning.business_roles,
                        ]
                    ),
                )
                score = (
                    capability.risk.reliability * 0.65
                    + lexical * 0.2
                    + (1 / (1 + capability.risk.estimated_cost)) * 0.1
                    + (1 / (1 + capability.risk.estimated_latency_seconds)) * 0.05
                )
                candidates.append(
                    ProviderResolutionCandidate(
                        capability_id=capability.id,
                        capability_version=capability.version,
                        capability_sha256=capability.content_sha256
                        or content_sha256(capability),
                        package_id=package.id,
                        package_version=package.version,
                        package_sha256=package.content_sha256,
                        provider_type=package.runtime_kind,
                        score=score,
                        reasons=[
                            "output contract covered",
                            f"reliability={capability.risk.reliability:.3f}",
                            f"objective_overlap={lexical:.3f}",
                        ],
                        risk={
                            "decision": "allowed",
                            "profile": capability.risk.model_dump(mode="json"),
                        },
                    )
                )
        candidates.sort(
            key=lambda item: (
                -item.score,
                item.capability_id,
                item.capability_version,
                item.package_id,
            )
        )
        if (
            not candidates
            and policy.allow_agent_delegation
            and "agent" in policy.allowed_provider_types
        ):
            safe_tools: list[AgentToolLock] = []
            for package in packages:
                if package.status.value not in policy.acceptable_package_statuses:
                    continue
                safe_members: list[CapabilitySpec | SkillSpec] = [
                    *package.capabilities,
                    *package.skills,
                ]
                for member in safe_members:
                    risk = member.risk
                    if (
                        risk.side_effect not in {"none", "read"}
                        or risk.external_transfer
                        or set(risk.required_permissions) - actor_permissions
                    ):
                        continue
                    safe_tools.append(
                        AgentToolLock(
                            tool_id=member.id,
                            version=member.version,
                            sha256=member.content_sha256 or content_sha256(member),
                            side_effect=risk.side_effect,
                            external_transfer=risk.external_transfer,
                            provider_kind=package.runtime_kind,
                        )
                    )
            if safe_tools:
                agent_spec = ConstrainedAgentSpec(
                    id=f"agent-provider-{stage.id}",
                    stage_id=stage.id,
                    objective=stage.objective,
                    tool_allowlist=safe_tools,
                    approved=True,
                )
                agent_hash = content_sha256(agent_spec)
                candidates.append(
                    ProviderResolutionCandidate(
                        capability_id=agent_spec.id,
                        capability_version="1.0.0",
                        capability_sha256=agent_hash,
                        package_id=f"generated-agent-{stage.id}",
                        package_version="1.0.0",
                        package_sha256=agent_hash,
                        provider_type="agent",
                        score=0.01,
                        reasons=[
                            "no direct provider satisfied the Stage contract",
                            "generated constrained non-recursive agent provider",
                        ],
                        risk={"decision": "allowed", "profile": "read_only_no_transfer"},
                        agent_spec=agent_spec.model_dump(mode="json"),
                    )
                )
        return ProviderResolution(
            stage_id=stage.id,
            candidates=candidates,
            rejected=rejected,
            resolved_at=datetime.now(UTC),
        )


def _overlap(left: str, right: str) -> float:
    left_terms = set(re.findall(r"[a-z0-9_]+|[\u4e00-\u9fff]", left.casefold()))
    right_terms = set(re.findall(r"[a-z0-9_]+|[\u4e00-\u9fff]", right.casefold()))
    if not left_terms or not right_terms:
        return 0.0
    return len(left_terms & right_terms) / len(left_terms | right_terms)
