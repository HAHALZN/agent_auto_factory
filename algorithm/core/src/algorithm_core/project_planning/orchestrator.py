from __future__ import annotations

from agent_contracts import (
    AgentVersion,
    PendingDecision,
    ProjectAgentBinding,
    ProjectCapabilityBinding,
    ProjectRequirements,
    ProjectSolutionProposal,
)


class ProjectSolutionOrchestrator:
    def propose(
        self,
        *,
        proposal_id: str,
        project_id: str,
        workspace_id: str,
        requirements: ProjectRequirements,
        candidate_versions: list[AgentVersion],
        limit: int = 3,
    ) -> list[ProjectSolutionProposal]:
        proposals = [
            self._proposal(
                proposal_id=f"{proposal_id}:{version.id}",
                project_id=project_id,
                workspace_id=workspace_id,
                requirements=requirements,
                version=version,
            )
            for version in candidate_versions
            if _eligible(version, requirements)
        ]
        return sorted(
            proposals,
            key=lambda item: (
                -item.agent_binding.score,
                item.base_agent_version_id,
            ),
        )[:limit]

    @staticmethod
    def _proposal(
        *,
        proposal_id: str,
        project_id: str,
        workspace_id: str,
        requirements: ProjectRequirements,
        version: AgentVersion,
    ) -> ProjectSolutionProposal:
        available = _capabilities(version)
        required = set(requirements.required_capability_ids)
        scenarios = {item.id for item in version.scenarios}
        scenario_coverage = len(set(requirements.required_scenario_ids) & scenarios) / max(
            len(requirements.required_scenario_ids), 1
        )
        capability_coverage = len(required & available) / max(len(required), 1)
        evidence_score = 1.0 if version.evaluation_report.evidence_ids else 0.5
        score = min(
            0.45 * scenario_coverage + 0.45 * capability_coverage + 0.10 * evidence_score,
            1,
        )
        bindings: list[ProjectCapabilityBinding] = []
        customized = set(requirements.customized_capability_ids)
        disabled = set(requirements.disabled_capability_ids)
        for capability_id in sorted(available):
            if capability_id in disabled:
                binding_type = "disabled"
                enabled = False
            elif capability_id in customized:
                binding_type = "customized"
                enabled = True
            else:
                binding_type = "inherited"
                enabled = True
            bindings.append(
                ProjectCapabilityBinding(
                    capability_id=capability_id,
                    binding_type=binding_type,
                    enabled=enabled,
                    selection_reason="Matched immutable base AgentVersion",
                )
            )
        bindings.extend(
            ProjectCapabilityBinding(
                capability_id=capability_id,
                binding_type="project_specific",
                enabled=True,
                selection_reason="Required only by this project solution",
            )
            for capability_id in sorted(set(requirements.project_specific_capability_ids))
        )
        reasons = [
            "All deployment, data, permission, scenario and capability hard constraints passed",
            f"Scenario coverage score: {scenario_coverage:.2f}",
            f"Capability coverage score: {capability_coverage:.2f}",
        ]
        return ProjectSolutionProposal(
            id=proposal_id,
            project_id=project_id,
            workspace_id=workspace_id,
            requirements=requirements,
            base_agent_version_id=version.id,
            base_agent_version_hash=version.manifest_sha256,
            agent_binding=ProjectAgentBinding(
                agent_version_id=version.id,
                agent_version_hash=version.manifest_sha256,
                score=score,
                reasons=reasons,
            ),
            capability_bindings=bindings,
            included_scope=requirements.included_scope,
            excluded_scope=requirements.excluded_scope,
            constraints=requirements.constraints,
            pending_decisions=[
                PendingDecision(
                    id=f"project-workflow:{capability_id}",
                    fact_key="project.workflow_definition",
                    question=(
                        f"请为项目专属能力 {capability_id} 提供经过校验的 WorkflowGraph "
                        "和依赖锁。"
                    ),
                    suggested_answers=[],
                    graph_impact=1.0,
                    uncertainty=0.8,
                    risk=0.7,
                    user_cost=0.6,
                )
                for capability_id in sorted(
                    set(requirements.project_specific_capability_ids)
                )
            ],
        )


def _eligible(version: AgentVersion, requirements: ProjectRequirements) -> bool:
    if version.status != "published":
        return False
    if (
        requirements.deployment_mode
        and requirements.deployment_mode not in version.agent.deployment_modes
    ):
        return False
    if version.agent.allowed_data_classes and not set(requirements.data_classes).issubset(
        version.agent.allowed_data_classes
    ):
        return False
    if not set(requirements.required_scenario_ids).issubset(
        scenario.id for scenario in version.scenarios
    ):
        return False
    if not set(requirements.required_capability_ids).issubset(_capabilities(version)):
        return False
    permissions = {
        str(permission)
        for lock in version.dependency_locks
        for permission in (lock.metadata.get("required_permissions") or [])
    }
    return not permissions.intersection(requirements.forbidden_permissions)


def _capabilities(version: AgentVersion) -> set[str]:
    return {lock.subject_id for lock in version.dependency_locks if lock.kind == "capability"}
