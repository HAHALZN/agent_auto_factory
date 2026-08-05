from __future__ import annotations

import pytest
from agent_contracts import (
    AgentSessionPhase,
    AgentSessionView,
    RequirementContextRevision,
    TurnIntentDecision,
    TurnIntentType,
)
from algorithm_core import v2_intent
from algorithm_core.v2_intent import (
    EmbeddingIntentRouter,
    LayeredIntentRouter,
    SessionDefaultIntentRouter,
)


class IntentAwareEmbeddingProvider:
    def __init__(self) -> None:
        self.example_batches = 0

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if len(texts) > 1:
            self.example_batches += 1
        return [self._vector(text) for text in texts]

    @staticmethod
    def _vector(text: str) -> list[float]:
        for example in v2_intent._INTENT_EXAMPLES:
            if example.text == text:
                return _one_hot(example.intent)
        if text == "请解释当前计划中的节点":
            return _one_hot(TurnIntentType.ASK_ABOUT_PLAN)
        if text == "给流程增加一个校验步骤":
            return _one_hot(TurnIntentType.MODIFY_AGENT)
        if text == "论文分析应该设计成哪些步骤":
            return _one_hot(TurnIntentType.EXPLORE_WORKFLOW)
        return [0.1] * len(TurnIntentType)


def _one_hot(intent: TurnIntentType) -> list[float]:
    vector = [0.0] * len(TurnIntentType)
    vector[list(TurnIntentType).index(intent)] = 1.0
    return vector


def _session(phase: AgentSessionPhase) -> AgentSessionView:
    return AgentSessionView(
        id="session-1",
        workspace_id="workspace-1",
        phase=phase,
        requirement_context=RequirementContextRevision(session_id="session-1", revision=1),
    )


@pytest.mark.asyncio
async def test_embedding_router_uses_phase_scoped_semantic_examples() -> None:
    provider = IntentAwareEmbeddingProvider()
    router = EmbeddingIntentRouter(
        provider,
        fallback=SessionDefaultIntentRouter(),
        minimum_score=0.5,
        minimum_margin=0.1,
    )

    explanation = await router.classify(
        message="请解释当前计划中的节点",
        session=_session(AgentSessionPhase.TESTING),
    )
    modification = await router.classify(
        message="给流程增加一个校验步骤",
        session=_session(AgentSessionPhase.TESTING),
    )

    assert explanation.type is TurnIntentType.ASK_ABOUT_PLAN
    assert explanation.source == "embedding"
    assert not explanation.should_mutate_requirement
    assert modification.type is TurnIntentType.MODIFY_AGENT
    assert modification.should_mutate_requirement
    assert provider.example_batches == 1


@pytest.mark.asyncio
async def test_workflow_exploration_is_available_without_mutating_the_session() -> None:
    provider = IntentAwareEmbeddingProvider()
    router = EmbeddingIntentRouter(
        provider,
        fallback=SessionDefaultIntentRouter(),
        minimum_score=0.5,
        minimum_margin=0.1,
    )

    decision = await router.classify(
        message="论文分析应该设计成哪些步骤",
        session=None,
    )

    assert decision.type is TurnIntentType.EXPLORE_WORKFLOW
    assert decision.source == "embedding"
    assert not decision.should_plan
    assert not decision.should_mutate_requirement


@pytest.mark.asyncio
async def test_explicit_intent_bypasses_semantic_provider() -> None:
    provider = IntentAwareEmbeddingProvider()
    router = LayeredIntentRouter(
        EmbeddingIntentRouter(provider, fallback=SessionDefaultIntentRouter())
    )

    decision = await router.classify(
        message="可以",
        session=_session(AgentSessionPhase.SOLUTION_REVIEW),
        intent_hint=TurnIntentType.CONFIRM_PLAN,
    )

    assert decision == TurnIntentDecision(
        type=TurnIntentType.CONFIRM_PLAN,
        confidence=1,
        source="explicit_action",
        should_plan=False,
        should_mutate_requirement=False,
    )
    assert provider.example_batches == 0
