from __future__ import annotations

import agent_contracts
import pytest
from agent_contracts import (
    AgentSessionStreamRequest,
    CapabilityPlanningSpec,
    CapabilityRiskProfile,
    CapabilitySpec,
    PendingDecision,
    PendingDecisionOption,
    RequirementContextRevision,
    RequirementFact,
    RequirementFactSource,
    RequirementFactStatus,
    TurnIntentDecision,
    TurnIntentType,
    WorkflowControl,
    WorkflowEdge,
    WorkflowEntrypoint,
    WorkflowGraph,
    WorkflowNode,
    WorkflowNodeKind,
    WorkflowNodeRef,
)
from pydantic import ValidationError


def test_public_contract_surface_does_not_expose_legacy_builder_models() -> None:
    for name in (
        "Blueprint",
        "BlockSubgraphDraft",
        "ConstructionState",
        "EditProposalView",
        "SolutionManifest",
        "CapabilityManifest",
    ):
        assert not hasattr(agent_contracts, name)


def test_stream_turn_requires_stable_retry_identifiers() -> None:
    request = AgentSessionStreamRequest(
        message="Build a research monitor",
        message_id="message-1",
        client_session_id="browser-session-1",
    )
    assert request.session_id is None
    assert request.message_id == "message-1"


def test_stream_turn_accepts_a_typed_intent_hint_for_structured_actions() -> None:
    request = AgentSessionStreamRequest(
        message="确认当前计划",
        message_id="message-2",
        client_session_id="browser-session-1",
        intent_hint=TurnIntentType.CONFIRM_PLAN,
    )

    assert request.intent_hint is TurnIntentType.CONFIRM_PLAN


def test_workflow_exploration_intent_is_part_of_the_public_contract() -> None:
    decision = TurnIntentDecision(
        type=TurnIntentType.EXPLORE_WORKFLOW,
        confidence=0.9,
        source="model_fallback",
    )

    assert decision.type.value == "EXPLORE_WORKFLOW"
    assert not decision.should_plan
    assert not decision.should_mutate_requirement


def test_requirement_fact_preserves_namespace_and_source() -> None:
    fact = RequirementFact(
        id="fact:goal",
        key="goal.description",
        namespace="goal",
        value="Summarize papers",
        value_type="string",
        status=RequirementFactStatus.CONFIRMED,
        source=RequirementFactSource(type="user", message_id="message-1"),
        revision=1,
    )
    context = RequirementContextRevision(session_id="session-1", revision=1, facts=[fact])
    assert context.active_facts()[fact.key] == fact


def test_pending_decision_keeps_display_metadata_separate_from_submitted_value() -> None:
    decision = PendingDecision(
        id="clarify-output",
        fact_key="output.fields",
        question="请选择最终结果",
        suggested_answers=[["structured_paper_analysis"]],
        suggested_options=[
            PendingDecisionOption(
                value=["structured_paper_analysis"],
                label="结构化论文分析报告",
                description="包含研究方法、主要结果和证据。",
                technical_value="structured_paper_analysis",
            )
        ],
        graph_impact=1,
        uncertainty=0.8,
        risk=0.2,
        user_cost=0.2,
    )

    assert decision.suggested_options[0].label == "结构化论文分析报告"
    assert decision.suggested_options[0].value == ["structured_paper_analysis"]


def test_workflow_graph_rejects_unknown_edge_target() -> None:
    with pytest.raises(ValidationError, match="unknown node"):
        WorkflowGraph(
            id="invalid.graph",
            name="Invalid graph",
            entrypoints=[WorkflowEntrypoint(id="main", start_node="start")],
            nodes=[
                WorkflowNode(id="start", kind=WorkflowNodeKind.START),
                WorkflowNode(id="end", kind=WorkflowNodeKind.END),
            ],
            edges=[WorkflowEdge(id="to_missing", source="start", target="missing")],
        )


def test_executable_node_requires_versioned_reference() -> None:
    with pytest.raises(ValidationError, match="versioned ref"):
        WorkflowNode(id="execute", kind=WorkflowNodeKind.CAPABILITY)


def test_capability_contract_and_graph_are_runtime_neutral() -> None:
    capability = CapabilitySpec(
        id="document.extract",
        version="2.0.0",
        status="stable",
        input_schema={"type": "object"},
        output_schema={"type": "object"},
        planning=CapabilityPlanningSpec(intents=["extract document"]),
        risk=CapabilityRiskProfile(side_effect="read"),
        package_id="document.package",
    )
    graph = WorkflowGraph(
        id="document.workflow",
        name="Document workflow",
        entrypoints=[WorkflowEntrypoint(id="main", start_node="start")],
        nodes=[
            WorkflowNode(id="start", kind=WorkflowNodeKind.START),
            WorkflowNode(
                id="extract",
                kind=WorkflowNodeKind.CAPABILITY,
                ref=WorkflowNodeRef(id=capability.id, version=capability.version),
            ),
            WorkflowNode(id="end", kind=WorkflowNodeKind.END),
        ],
        edges=[
            WorkflowEdge(id="start_extract", source="start", target="extract"),
            WorkflowEdge(
                id="extract_end",
                source="extract",
                target="end",
                control=WorkflowControl(type="success"),
            ),
        ],
    )
    assert graph.nodes[1].ref is not None
    assert graph.nodes[1].ref.id == capability.id


@pytest.mark.parametrize(
    "legacy_field",
    ["provider", "runtime_entrypoint", "runtime", "runtime_compatibility"],
)
def test_capability_contract_rejects_legacy_execution_fields(legacy_field: str) -> None:
    payload = {
        "id": "document.extract",
        "version": "2.0.0",
        "status": "stable",
        "input_schema": {"type": "object"},
        "output_schema": {"type": "object"},
        "planning": {},
        "risk": {},
        "package_id": "document.package",
        legacy_field: {},
    }
    with pytest.raises(ValidationError, match=legacy_field):
        CapabilitySpec.model_validate(payload)
