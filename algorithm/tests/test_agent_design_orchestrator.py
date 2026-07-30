from __future__ import annotations

import pytest
from agent_contracts import (
    CapabilityPlanningSpec,
    CapabilityRiskProfile,
    CapabilitySpec,
    RequirementContextRevision,
    RequirementFact,
    RequirementFactSource,
    RequirementFactStatus,
)
from algorithm_core.agent_design import AgentDesignOrchestrator
from algorithm_core.v2_catalog import CapabilityCatalogProjection
from algorithm_core.v2_planning import GraphPlanner
from workflow_core import GraphValidator


def _fact(key: str, value: object, value_type: str = "string") -> RequirementFact:
    return RequirementFact.model_validate(
        {
            "id": f"fact:{key}",
            "key": key,
            "namespace": key.split(".", 1)[0],
            "value": value,
            "value_type": value_type,
            "status": RequirementFactStatus.CONFIRMED,
            "source": RequirementFactSource(type="user", message_id="message-1"),
            "revision": 1,
        }
    )


def _capability(
    capability_id: str,
    *,
    requires: list[str] | None = None,
    provides: list[str] | None = None,
) -> CapabilitySpec:
    required = requires or []
    outputs = provides or []
    return CapabilitySpec(
        id=capability_id,
        version="1.0.0",
        status="stable",
        input_schema={
            "type": "object",
            "properties": {key: {} for key in required},
            "required": required,
        },
        output_schema={
            "type": "object",
            "properties": {key: {} for key in outputs},
            "required": outputs,
        },
        requires=required,
        provides=outputs,
        planning=CapabilityPlanningSpec(intents=[capability_id.replace(".", " ")]),
        risk=CapabilityRiskProfile(side_effect="read", reliability=0.95),
        package_id="test.package",
        runtime_entrypoint=capability_id,
    )


@pytest.mark.asyncio
async def test_agent_design_orchestrator_builds_one_valid_workflow_per_scenario() -> None:
    context = RequirementContextRevision(
        session_id="session-1",
        revision=1,
        facts=[
            _fact("agent.name", "Research Agent"),
            _fact("agent.objective", "Acquire and prepare research papers"),
            _fact("agent.target_users", ["researcher"], "string_list"),
            _fact(
                "agent.scenarios",
                [
                    {
                        "id": "acquire",
                        "name": "Acquire literature",
                        "objective": "paper search paper download",
                        "inputs": ["query"],
                        "outputs": ["local_file"],
                        "acceptance_criteria": ["A local file is produced"],
                    },
                    {
                        "id": "prepare",
                        "name": "Prepare document",
                        "objective": "document parse",
                        "inputs": ["local_file"],
                        "outputs": ["document_content"],
                        "acceptance_criteria": ["Document content is available"],
                    },
                ],
                "object",
            ),
        ],
    )
    planner = GraphPlanner(
        CapabilityCatalogProjection(
            [
                _capability("paper.search", requires=["query"], provides=["papers"]),
                _capability("paper.download", requires=["papers"], provides=["local_file"]),
                _capability(
                    "document.parse",
                    requires=["local_file"],
                    provides=["document_content"],
                ),
            ]
        )
    )

    proposal = await AgentDesignOrchestrator(planner).generate(
        proposal_id="proposal-1",
        workspace_id="workspace-1",
        context=context,
        permissions=frozenset(),
    )

    assert [scenario.id for scenario in proposal.scenarios] == ["acquire", "prepare"]
    assert len(proposal.workflow_drafts) == 2
    assert {entrypoint.scenario_id for entrypoint in proposal.entrypoints} == {
        "acquire",
        "prepare",
    }
    assert all(
        GraphValidator()
        .validate(
            draft.graph,
            available_fact_keys=frozenset(
                f"input.{name}"
                for name in draft.graph.entrypoints[0].input_schema.get("required", [])
            ),
        )
        .valid
        for draft in proposal.workflow_drafts
    )
    assert {node.id for node in proposal.capability_tree.nodes} == {"acquire", "prepare"}


@pytest.mark.asyncio
async def test_agent_design_orchestrator_returns_pending_decision_for_missing_scenarios() -> None:
    context = RequirementContextRevision(
        session_id="session-2",
        revision=1,
        facts=[
            _fact("agent.name", "Research Agent"),
            _fact("agent.objective", "Support a research team"),
        ],
    )

    proposal = await AgentDesignOrchestrator(
        GraphPlanner(CapabilityCatalogProjection([]))
    ).generate(
        proposal_id="proposal-2",
        workspace_id="workspace-1",
        context=context,
        permissions=frozenset(),
    )

    assert proposal.pending_decisions[0].fact_key == "agent.scenarios"
    assert proposal.validation_errors == ["agent.scenarios must be confirmed before planning"]
