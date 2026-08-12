import pytest
from agent_contracts import (
    DecisionAnswer,
    RequirementContextRevision,
    RequirementFact,
    RequirementFactSource,
    RequirementFactStatus,
    SubmitDecisionBundleRequest,
)
from algorithm_core.decision_bundles import DecisionOptionResolver
from algorithm_core.v2_catalog import CapabilityCatalogProjection
from algorithm_core.v2_orchestrator import AgentCreationOrchestrator
from algorithm_core.v2_planning import GraphPlanner


def context(*, goal: str) -> RequirementContextRevision:
    return RequirementContextRevision(
        session_id="session-1",
        revision=1,
        facts=[
            RequirementFact(
                id="goal-1",
                key="goal.business_outcome",
                namespace="goal",
                value=goal,
                value_type="string",
                status=RequirementFactStatus.CONFIRMED,
                source=RequirementFactSource(type="user", message_id="message-1"),
                revision=1,
            )
        ],
    )


def test_paper_bundle_uses_assumed_output_and_selection_question() -> None:
    resolution = DecisionOptionResolver().resolve(context(goal="分析一篇论文"))

    assert resolution.bundle is not None
    assert resolution.bundle.questions[0].fact_key == "analysis.focus"
    assert resolution.bundle.questions[0].control.value == "multi_select"
    assert [item.fact_key for item in resolution.bundle.assumed] == ["output.format"]
    active = resolution.context.active_facts()
    assert active["output.format"].status is RequirementFactStatus.ASSUMED
    assert "input.output.format" not in active


def test_non_paper_goal_has_no_author_facing_provider_or_output_question() -> None:
    resolution = DecisionOptionResolver().resolve(context(goal="整理客户反馈"))

    assert resolution.bundle is None


@pytest.mark.asyncio
async def test_bundle_requires_every_question_and_accepts_recommended_values() -> None:
    orchestrator = AgentCreationOrchestrator(GraphPlanner(CapabilityCatalogProjection([])))
    session = await orchestrator.create(
        session_id="session-1",
        workspace_id="workspace-1",
        message="分析论文并输出报告",
        message_id="message-1",
        permissions=frozenset(),
    )
    assert session.decision_bundle is not None
    bundle = session.decision_bundle

    request = SubmitDecisionBundleRequest(
        requirement_revision=bundle.requirement_revision,
        bundle_sha256=bundle.content_sha256,
        answers=[DecisionAnswer(question_id="analysis-focus", value=["method", "conclusion"])],
    )
    updated = await orchestrator.decide_bundle(
        session,
        request,
        message_id="message-2",
        permissions=frozenset(),
    )

    assert updated.decision_bundle is None
    assert updated.requirement_context.active_facts()["analysis.focus"].value == [
        "method",
        "conclusion",
    ]
