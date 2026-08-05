from __future__ import annotations

import asyncio
import math
from collections import defaultdict
from dataclasses import dataclass
from typing import Protocol

from agent_contracts import (
    AgentSessionPhase,
    AgentSessionView,
    TurnIntentDecision,
    TurnIntentType,
)

from algorithm_core.v2_catalog import EmbeddingProvider


class IntentRouter(Protocol):
    async def classify(
        self,
        *,
        message: str,
        session: AgentSessionView | None,
        intent_hint: TurnIntentType | None = None,
    ) -> TurnIntentDecision: ...


@dataclass(frozen=True)
class IntentExample:
    intent: TurnIntentType
    text: str


_INTENT_EXAMPLES = (
    IntentExample(TurnIntentType.CREATE_AGENT, "帮我创建一个自动分析合同的智能体"),
    IntentExample(TurnIntentType.CREATE_AGENT, "开发一个每周检索论文并生成报告的 Agent"),
    IntentExample(TurnIntentType.CREATE_AGENT, "我需要一个自动处理客户工单的应用"),
    IntentExample(TurnIntentType.CREATE_AGENT, "构建能够读取文件并提取信息的工作流"),
    IntentExample(TurnIntentType.CREATE_AGENT, "按这个方案创建 Agent"),
    IntentExample(TurnIntentType.MODIFY_AGENT, "在当前流程中增加结果校验"),
    IntentExample(TurnIntentType.MODIFY_AGENT, "删除邮件通知，只保留分析结果"),
    IntentExample(TurnIntentType.MODIFY_AGENT, "把现有节点替换成另一个能力"),
    IntentExample(TurnIntentType.MODIFY_AGENT, "修改刚才的方案并重新生成流程"),
    IntentExample(TurnIntentType.ASK_ABOUT_PLAN, "为什么计划里需要这个节点"),
    IntentExample(TurnIntentType.ASK_ABOUT_PLAN, "解释一下当前流程的设计"),
    IntentExample(TurnIntentType.ASK_ABOUT_PLAN, "这个能力在方案中有什么作用"),
    IntentExample(TurnIntentType.ASK_ABOUT_PLAN, "当前节点的输入输出是什么"),
    IntentExample(TurnIntentType.DIRECT_ANSWER, "什么是知识图谱"),
    IntentExample(TurnIntentType.DIRECT_ANSWER, "介绍一下 LangGraph 的作用"),
    IntentExample(TurnIntentType.DIRECT_ANSWER, "受控动态决策是什么意思"),
    IntentExample(TurnIntentType.DIRECT_ANSWER, "解释一个普通技术概念"),
    IntentExample(TurnIntentType.EXPLORE_WORKFLOW, "论文分析一般需要哪些步骤"),
    IntentExample(TurnIntentType.EXPLORE_WORKFLOW, "自动处理合同可以怎么设计流程"),
    IntentExample(TurnIntentType.EXPLORE_WORKFLOW, "做一个文献助手需要哪些能力"),
    IntentExample(TurnIntentType.EXPLORE_WORKFLOW, "帮我梳理客服工单处理方案"),
    IntentExample(TurnIntentType.ANSWER_PENDING_DECISION, "采用默认设置"),
    IntentExample(TurnIntentType.ANSWER_PENDING_DECISION, "每周四上午执行"),
    IntentExample(TurnIntentType.ANSWER_PENDING_DECISION, "是，我确认"),
    IntentExample(TurnIntentType.ANSWER_PENDING_DECISION, "不需要人工审批"),
    IntentExample(TurnIntentType.CONFIRM_PLAN, "确认当前计划并开始构建"),
    IntentExample(TurnIntentType.CONFIRM_PLAN, "这个方案可以，继续生成流程"),
    IntentExample(TurnIntentType.RUN_SANDBOX, "使用测试数据运行当前流程"),
    IntentExample(TurnIntentType.RUN_SANDBOX, "开始沙箱测试"),
    IntentExample(TurnIntentType.RELEASE_AGENT, "发布当前 Agent"),
    IntentExample(TurnIntentType.RELEASE_AGENT, "把测试通过的版本交付上线"),
    IntentExample(TurnIntentType.CANCEL_OR_STOP, "停止当前分析"),
    IntentExample(TurnIntentType.CANCEL_OR_STOP, "取消这次处理"),
)


class LayeredIntentRouter:
    """Prefer explicit UI intent and delegate only free text to semantic routing."""

    def __init__(self, semantic_router: IntentRouter) -> None:
        self.semantic_router = semantic_router

    async def classify(
        self,
        *,
        message: str,
        session: AgentSessionView | None,
        intent_hint: TurnIntentType | None = None,
    ) -> TurnIntentDecision:
        if intent_hint is not None:
            return _decision(intent_hint, confidence=1, source="explicit_action")
        return await self.semantic_router.classify(message=message, session=session)


class EmbeddingIntentRouter:
    """Classify free text by semantic similarity to versioned intent examples."""

    def __init__(
        self,
        provider: EmbeddingProvider,
        *,
        fallback: IntentRouter,
        minimum_score: float = 0.62,
        minimum_margin: float = 0.05,
    ) -> None:
        self.provider = provider
        self.fallback = fallback
        self.minimum_score = minimum_score
        self.minimum_margin = minimum_margin
        self._example_vectors: list[list[float]] | None = None
        self._embedding_lock = asyncio.Lock()

    async def classify(
        self,
        *,
        message: str,
        session: AgentSessionView | None,
        intent_hint: TurnIntentType | None = None,
    ) -> TurnIntentDecision:
        if intent_hint is not None:
            return _decision(intent_hint, confidence=1, source="explicit_action")
        allowed = allowed_intents(session)
        try:
            vectors = await self._vectors_for(message)
            query_vector, example_vectors = vectors[0], vectors[1:]
            ranked = _rank_intents(query_vector, example_vectors, allowed)
        except (RuntimeError, TypeError, ValueError):
            return await self.fallback.classify(message=message, session=session)
        if not ranked:
            return await self.fallback.classify(message=message, session=session)
        best_intent, best_score, best_examples = ranked[0]
        second_score = ranked[1][1] if len(ranked) > 1 else -1.0
        if best_score < self.minimum_score or best_score - second_score < self.minimum_margin:
            fallback = await self.fallback.classify(message=message, session=session)
            if fallback.type is not TurnIntentType.UNCLEAR:
                return fallback
            return TurnIntentDecision(
                type=TurnIntentType.UNCLEAR,
                confidence=max(best_score, 0),
                source="embedding",
                evidence=[item.text for item in best_examples],
            )
        return _decision(
            best_intent,
            confidence=min(max(best_score, 0), 1),
            source="embedding",
            evidence=[item.text for item in best_examples],
        )

    async def _vectors_for(self, message: str) -> list[list[float]]:
        if self._example_vectors is None:
            async with self._embedding_lock:
                if self._example_vectors is None:
                    vectors = await self.provider.embed([item.text for item in _INTENT_EXAMPLES])
                    _validate_vectors(vectors, expected=len(_INTENT_EXAMPLES))
                    self._example_vectors = vectors
        query = await self.provider.embed([message])
        _validate_vectors(query, expected=1)
        if len(query[0]) != len(self._example_vectors[0]):
            raise ValueError("query and intent examples use different embedding dimensions")
        return [query[0], *self._example_vectors]


class SessionDefaultIntentRouter:
    """Conservative availability fallback when no semantic provider is configured."""

    async def classify(
        self,
        *,
        message: str,
        session: AgentSessionView | None,
        intent_hint: TurnIntentType | None = None,
    ) -> TurnIntentDecision:
        del message
        if intent_hint is not None:
            return _decision(intent_hint, confidence=1, source="explicit_action")
        if session is None or session.phase is AgentSessionPhase.DISCOVERY:
            return _decision(
                TurnIntentType.CREATE_AGENT,
                confidence=0.5,
                source="conservative_fallback",
            )
        if session.pending_decision is not None:
            return TurnIntentDecision(
                type=TurnIntentType.UNCLEAR,
                confidence=0,
                source="conservative_fallback",
                evidence=[session.pending_decision.question],
            )
        return TurnIntentDecision(
            type=TurnIntentType.UNCLEAR,
            confidence=0,
            source="conservative_fallback",
        )


def allowed_intents(session: AgentSessionView | None) -> frozenset[TurnIntentType]:
    common = {
        TurnIntentType.DIRECT_ANSWER,
        TurnIntentType.EXPLORE_WORKFLOW,
        TurnIntentType.CANCEL_OR_STOP,
        TurnIntentType.UNCLEAR,
    }
    if session is None:
        return frozenset({*common, TurnIntentType.CREATE_AGENT})
    phase_specific = {
        AgentSessionPhase.DISCOVERY: {TurnIntentType.CREATE_AGENT},
        AgentSessionPhase.CLARIFICATION: {
            TurnIntentType.ANSWER_PENDING_DECISION,
            TurnIntentType.MODIFY_AGENT,
            TurnIntentType.ASK_ABOUT_PLAN,
        },
        AgentSessionPhase.SOLUTION_REVIEW: {
            TurnIntentType.CONFIRM_PLAN,
            TurnIntentType.MODIFY_AGENT,
            TurnIntentType.ASK_ABOUT_PLAN,
        },
        AgentSessionPhase.BUILDING: {
            TurnIntentType.ANSWER_PENDING_DECISION,
            TurnIntentType.MODIFY_AGENT,
            TurnIntentType.ASK_ABOUT_PLAN,
        },
        AgentSessionPhase.TESTING: {
            TurnIntentType.RUN_SANDBOX,
            TurnIntentType.MODIFY_AGENT,
            TurnIntentType.ASK_ABOUT_PLAN,
        },
        AgentSessionPhase.READY_TO_RELEASE: {
            TurnIntentType.RUN_SANDBOX,
            TurnIntentType.RELEASE_AGENT,
            TurnIntentType.MODIFY_AGENT,
            TurnIntentType.ASK_ABOUT_PLAN,
        },
        AgentSessionPhase.RELEASED: {
            TurnIntentType.ASK_ABOUT_PLAN,
        },
    }
    return frozenset({*common, *phase_specific[session.phase]})


def _decision(
    intent: TurnIntentType,
    *,
    confidence: float,
    source: str,
    evidence: list[str] | None = None,
) -> TurnIntentDecision:
    mutates = intent in {TurnIntentType.CREATE_AGENT, TurnIntentType.MODIFY_AGENT}
    return TurnIntentDecision.model_validate(
        {
            "type": intent,
            "confidence": confidence,
            "source": source,
            "should_plan": mutates,
            "should_mutate_requirement": mutates,
            "evidence": evidence or [],
        }
    )


def _rank_intents(
    query: list[float],
    vectors: list[list[float]],
    allowed: frozenset[TurnIntentType],
) -> list[tuple[TurnIntentType, float, list[IntentExample]]]:
    grouped: dict[TurnIntentType, list[tuple[float, IntentExample]]] = defaultdict(list)
    for example, vector in zip(_INTENT_EXAMPLES, vectors, strict=True):
        if example.intent in allowed:
            grouped[example.intent].append((_cosine(query, vector), example))
    ranked: list[tuple[TurnIntentType, float, list[IntentExample]]] = []
    for intent, matches in grouped.items():
        ordered = sorted(matches, key=lambda item: (-item[0], item[1].text))
        top = ordered[:3]
        score = 0.7 * top[0][0] + 0.3 * sum(item[0] for item in top) / len(top)
        ranked.append((intent, score, [item[1] for item in top]))
    return sorted(ranked, key=lambda item: (-item[1], item[0].value))


def _cosine(left: list[float], right: list[float]) -> float:
    if len(left) != len(right) or not left:
        raise ValueError("embedding dimensions must match")
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if left_norm == 0 or right_norm == 0:
        raise ValueError("embedding vectors must be non-zero")
    return sum(a * b for a, b in zip(left, right, strict=True)) / (left_norm * right_norm)


def _validate_vectors(vectors: list[list[float]], *, expected: int) -> None:
    if len(vectors) != expected or not vectors or any(not vector for vector in vectors):
        raise ValueError("embedding provider returned an invalid vector count")
    if len({len(vector) for vector in vectors}) != 1:
        raise ValueError("embedding provider returned inconsistent vector dimensions")
