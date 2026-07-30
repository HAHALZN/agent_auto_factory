from __future__ import annotations

from typing import Protocol

from agent_contracts import AgentSessionView, TurnIntentDecision, TurnIntentType


class ConversationResponder(Protocol):
    async def answer(
        self,
        *,
        message: str,
        session: AgentSessionView,
        intent: TurnIntentDecision,
    ) -> str: ...


class DeterministicConversationResponder:
    async def answer(
        self,
        *,
        message: str,
        session: AgentSessionView,
        intent: TurnIntentDecision,
    ) -> str:
        del message
        if intent.type is TurnIntentType.ASK_ABOUT_PLAN:
            review = session.solution.plan_review if session.solution else None
            if review is None or not review.items:
                return "当前还没有可解释的 Agent 计划，本轮不会修改需求或画布。"
            details = "；".join(
                f"{item.title}：{item.description or '用于完成当前业务目标'}"
                for item in review.items
            )
            return f"当前计划包含：{details}。本轮仅解释方案，不会修改需求或画布。"
        return "这是一个说明性问题，本轮不会修改 Agent 需求、计划或画布。"
