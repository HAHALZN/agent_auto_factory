from __future__ import annotations

import pytest
from agent_contracts import SubmitDecisionBundleRequest
from algorithm_core.v2_catalog import CapabilityCatalogProjection
from algorithm_core.v2_orchestrator import AgentCreationOrchestrator
from algorithm_core.v2_planning import GraphPlanner


@pytest.mark.asyncio
async def test_paper_goal_applies_safe_output_default_and_batches_focus_question() -> None:
    orchestrator = AgentCreationOrchestrator(GraphPlanner(CapabilityCatalogProjection([])))
    session = await orchestrator.create(
        session_id="decision-session",
        workspace_id="workspace",
        message="分析一篇论文",
        message_id="message-1",
        permissions=frozenset(),
    )
    assert session.decision_bundle is not None
    assert session.decision_bundle.questions[0].fact_key == "analysis.focus"
    assert session.requirement_context.active_facts()["output.format"].value == (
        "structured_paper_analysis_report"
    )

    bundle = session.decision_bundle
    updated = await orchestrator.decide_bundle(
        session,
        SubmitDecisionBundleRequest(
            requirement_revision=bundle.requirement_revision,
            bundle_sha256=bundle.content_sha256,
            answers=[{"question_id": "analysis-focus", "value": ["method", "conclusion"]}],
        ),
        message_id="message-2",
        permissions=frozenset(),
    )
    assert updated.decision_bundle is None
    assert updated.solution is not None and updated.solution.status == "READY"
    assert updated.requirement_context.active_facts()["analysis.focus"].value == [
        "method",
        "conclusion",
    ]


@pytest.mark.asyncio
async def test_bundle_rejects_non_enumerated_value_without_custom_permission() -> None:
    orchestrator = AgentCreationOrchestrator(GraphPlanner(CapabilityCatalogProjection([])))
    session = await orchestrator.create(
        session_id="decision-session-2",
        workspace_id="workspace",
        message="分析一篇论文",
        message_id="message-1",
        permissions=frozenset(),
    )
    assert session.decision_bundle is not None
    bundle = session.decision_bundle.model_copy(
        update={
            "questions": [
                session.decision_bundle.questions[0].model_copy(update={"allow_custom": False})
            ]
        }
    )
    session = session.model_copy(update={"decision_bundle": bundle})
    with pytest.raises(ValueError, match="outside the allowed"):
        await orchestrator.decide_bundle(
            session,
            SubmitDecisionBundleRequest(
                requirement_revision=bundle.requirement_revision,
                bundle_sha256=bundle.content_sha256,
                answers=[{"question_id": "analysis-focus", "value": ["untrusted"]}],
            ),
            message_id="message-2",
            permissions=frozenset(),
        )
