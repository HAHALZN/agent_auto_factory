from __future__ import annotations

from collections.abc import Mapping

from agent_contracts import (
    AgentAssetIntelligenceReport,
    AgentVersion,
    AgentVersionDiff,
    CapabilityMaturityAssessment,
    EvolutionProposal,
    ScenarioCoverageAssessment,
    content_sha256,
)


class AgentAssetIntelligence:
    def propose_evolution(
        self,
        version: AgentVersion,
        *,
        customization_id: str,
        source_project_solution_versions: list[str],
        reuse_evidence: list[str],
    ) -> EvolutionProposal | None:
        sources = list(dict.fromkeys(source_project_solution_versions))
        evidence = list(dict.fromkeys(reuse_evidence))
        if len(sources) < 2 or not evidence:
            return None
        return EvolutionProposal(
            id=f"evolution:{version.agent_id}:{customization_id}",
            target_agent_id=version.agent_id,
            source_project_solution_versions=sources,
            proposed_capability_or_change=customization_id,
            reuse_evidence=evidence,
            estimated_impact=(
                f"Potentially reusable across {len(sources)} confirmed project solutions"
            ),
        )

    def analyze(
        self,
        version: AgentVersion,
        *,
        delivery_evidence: Mapping[str, list[str]] | None = None,
        deprecated_capabilities: frozenset[str] = frozenset(),
    ) -> AgentAssetIntelligenceReport:
        deliveries = delivery_evidence or {}
        evaluation_evidence = _evaluation_evidence(version)
        designed = {
            node.ref.id
            for graph in version.workflow_graphs
            for node in graph.nodes
            if node.ref is not None
        }
        implemented = {
            lock.subject_id for lock in version.dependency_locks if lock.kind == "capability"
        }
        capability_ids = sorted(
            {
                capability_id
                for node in version.capability_tree.nodes
                for capability_id in node.atomic_capability_refs
            }
            | designed
            | implemented
        )
        capabilities: list[CapabilityMaturityAssessment] = []
        for capability_id in capability_ids:
            status = "proposed"
            reasons = ["Capability is declared by the published Agent version"]
            capability_evidence: list[str] = []
            if capability_id in designed:
                status = "designed"
                reasons.append("Capability is bound into a versioned WorkflowGraph")
            if capability_id in implemented:
                status = "implemented"
                reasons.append("Capability resolves to an immutable dependency lock")
            if evaluation_evidence and version.evaluation_report.passed:
                status = "verified"
                capability_evidence.extend(evaluation_evidence)
                reasons.append("Release evaluation passed with traceable evidence")
            delivered = deliveries.get(f"capability:{capability_id}", [])
            if status == "verified" and delivered:
                status = "delivered"
                capability_evidence.extend(delivered)
                reasons.append("A delivered ProjectRelease references this capability")
            if capability_id in deprecated_capabilities:
                status = "deprecated"
                reasons.append("Capability was explicitly deprecated by governance")
            capabilities.append(
                CapabilityMaturityAssessment(
                    capability_id=capability_id,
                    status=status,
                    evidence_ids=list(dict.fromkeys(capability_evidence)),
                    reasons=reasons,
                )
            )

        supported_scenarios = {entrypoint.scenario_id for entrypoint in version.entrypoints}
        scenarios: list[ScenarioCoverageAssessment] = []
        for scenario in sorted(version.scenarios, key=lambda item: item.id):
            status = "planned"
            reasons = ["Scenario is declared by the Agent version"]
            evidence: list[str] = []
            if scenario.id in supported_scenarios:
                status = "supported"
                reasons.append("Scenario has an explicit published Entrypoint")
            if status == "supported" and evaluation_evidence and version.evaluation_report.passed:
                status = "verified"
                evidence.extend(evaluation_evidence)
                reasons.append("Release evaluation passed with traceable evidence")
            delivered = deliveries.get(f"scenario:{scenario.id}", [])
            if status == "verified" and delivered:
                status = "delivered"
                evidence.extend(delivered)
                reasons.append("Scenario has ProjectRelease delivery evidence")
            scenarios.append(
                ScenarioCoverageAssessment(
                    scenario_id=scenario.id,
                    status=status,
                    evidence_ids=list(dict.fromkeys(evidence)),
                    reasons=reasons,
                )
            )
        return AgentAssetIntelligenceReport(
            agent_version_id=version.id,
            capabilities=capabilities,
            scenarios=scenarios,
            evidence_ids=evaluation_evidence,
        )

    def diff(self, previous: AgentVersion, current: AgentVersion) -> AgentVersionDiff:
        previous_capabilities = _capability_locks(previous)
        current_capabilities = _capability_locks(current)
        removed_capabilities = sorted(previous_capabilities - current_capabilities)
        added_capabilities = sorted(current_capabilities - previous_capabilities)
        previous_entrypoints = {item.id for item in previous.entrypoints}
        current_entrypoints = {item.id for item in current.entrypoints}
        removed_entrypoints = sorted(previous_entrypoints - current_entrypoints)
        added_entrypoints = sorted(current_entrypoints - previous_entrypoints)
        previous_graphs = {graph.id: content_sha256(graph) for graph in previous.workflow_graphs}
        current_graphs = {graph.id: content_sha256(graph) for graph in current.workflow_graphs}
        changed_workflows = sorted(
            graph_id
            for graph_id in previous_graphs.keys() & current_graphs.keys()
            if previous_graphs[graph_id] != current_graphs[graph_id]
        )
        previous_scenarios = {item.id for item in previous.scenarios}
        current_scenarios = {item.id for item in current.scenarios}
        scenario_changes = [
            *[f"added:{item}" for item in sorted(current_scenarios - previous_scenarios)],
            *[f"removed:{item}" for item in sorted(previous_scenarios - current_scenarios)],
        ]
        previous_locks = _all_locks(previous)
        current_locks = _all_locks(current)
        dependency_changes = [
            *[f"added:{item}" for item in sorted(current_locks - previous_locks)],
            *[f"removed:{item}" for item in sorted(previous_locks - current_locks)],
        ]
        breaking = [
            *[f"capability removed: {item}" for item in removed_capabilities],
            *[f"entrypoint removed: {item}" for item in removed_entrypoints],
        ]
        return AgentVersionDiff(
            previous_version_id=previous.id,
            current_version_id=current.id,
            added_capabilities=added_capabilities,
            removed_capabilities=removed_capabilities,
            changed_workflows=changed_workflows,
            added_entrypoints=added_entrypoints,
            removed_entrypoints=removed_entrypoints,
            scenario_changes=scenario_changes,
            dependency_lock_changes=dependency_changes,
            breaking_changes=breaking,
        )


def _evaluation_evidence(version: AgentVersion) -> list[str]:
    return list(
        dict.fromkeys(
            [
                *version.evaluation_report.evidence_ids,
                *[
                    evidence
                    for check in version.evaluation_report.checks
                    for evidence in check.evidence_ids
                ],
            ]
        )
    )


def _capability_locks(version: AgentVersion) -> set[str]:
    return {
        f"{lock.subject_id}@{lock.version}"
        for lock in version.dependency_locks
        if lock.kind == "capability"
    }


def _all_locks(version: AgentVersion) -> set[str]:
    return {
        f"{lock.kind}:{lock.subject_id}@{lock.version}:{lock.content_sha256}"
        for lock in version.dependency_locks
    }
