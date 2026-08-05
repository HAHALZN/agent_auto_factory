from __future__ import annotations

import json

from agent_contracts import (
    AgentSessionView,
    TurnIntentDecision,
    TurnIntentType,
)
from agent_contracts.base import StrictModel
from algorithm_core.v2_conversation import (
    ConversationResponder,
    DeterministicConversationResponder,
)
from algorithm_core.v2_intent import IntentRouter, allowed_intents
from model_gateway import ModelGateway, ModelGatewayError, ModelProfile
from pydantic import Field


class GatewayEmbeddingProvider:
    def __init__(self, gateway: ModelGateway, profile: ModelProfile) -> None:
        self.gateway = gateway
        self.profile = profile

    async def embed(self, texts: list[str]) -> list[list[float]]:
        response = await self.gateway.embed(profile=self.profile, texts=texts)
        return response.embeddings


class _IntentOutput(StrictModel):
    intent: TurnIntentType
    confidence: float = Field(ge=0, le=1)
    evidence: list[str] = Field(default_factory=list, max_length=5)


class StructuredModelIntentRouter:
    """Semantic fallback constrained to the intents valid for the current phase."""

    def __init__(
        self,
        gateway: ModelGateway,
        profile: ModelProfile,
        *,
        fallback: IntentRouter,
    ) -> None:
        self.gateway = gateway
        self.profile = profile
        self.fallback = fallback

    async def classify(
        self,
        *,
        message: str,
        session: AgentSessionView | None,
        intent_hint: TurnIntentType | None = None,
    ) -> TurnIntentDecision:
        if intent_hint is not None:
            return _decision(intent_hint, confidence=1, source="explicit_action")
        candidates = sorted(item.value for item in allowed_intents(session))
        context = {
            "phase": session.phase.value if session else None,
            "has_solution": bool(session and session.solution),
            "has_draft": bool(session and session.draft),
            "pending_question": (
                session.pending_decision.question
                if session and session.pending_decision
                else None
            ),
        }
        try:
            response = await self.gateway.structured_generate(
                profile=self.profile,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "Classify the user's current turn for an Agent creation workspace. "
                            "Choose exactly one intent from the supplied allowed_intents. "
                            "DIRECT_ANSWER is a general informational question; ASK_ABOUT_PLAN "
                            "asks about the current plan; EXPLORE_WORKFLOW means the user is "
                            "exploring an automatable business process, implementation steps, "
                            "or required capabilities without explicitly asking to build it; "
                            "CREATE_AGENT starts a build; "
                            "MODIFY_AGENT changes requirements or topology; "
                            "ANSWER_PENDING_DECISION answers the shown question. Do not infer "
                            "an unsafe action merely because it is possible in the current phase. "
                            "Prefer EXPLORE_WORKFLOW over DIRECT_ANSWER when the question asks "
                            "how a domain process should be organized or automated. Questions "
                            "asking only for a definition remain DIRECT_ANSWER."
                        ),
                    },
                    {
                        "role": "user",
                        "content": json.dumps(
                            {
                                "message": message,
                                "session": context,
                                "allowed_intents": candidates,
                            },
                            ensure_ascii=False,
                        ),
                    },
                ],
                output_schema=_IntentOutput.model_json_schema(),
            )
            output = _IntentOutput.model_validate(response.output)
            if output.intent.value not in candidates:
                raise ValueError("model selected an intent outside the phase allowlist")
            return _decision(
                output.intent,
                confidence=output.confidence,
                source="model_fallback",
                evidence=output.evidence,
            )
        except (ModelGatewayError, TypeError, ValueError):
            return await self.fallback.classify(message=message, session=session)


class _AnswerOutput(StrictModel):
    answer: str = Field(min_length=1, max_length=20_000)


class ModelConversationResponder(ConversationResponder):
    def __init__(
        self,
        gateway: ModelGateway,
        profile: ModelProfile,
        *,
        fallback: ConversationResponder | None = None,
    ) -> None:
        self.gateway = gateway
        self.profile = profile
        self.fallback = fallback or DeterministicConversationResponder()

    async def answer(
        self,
        *,
        message: str,
        session: AgentSessionView,
        intent: TurnIntentDecision,
    ) -> str:
        review = session.solution.plan_review if session.solution else None
        plan = [
            {
                "title": item.title,
                "description": item.description,
                "inputs": item.required_inputs,
                "outputs": item.expected_outputs,
            }
            for item in (review.items if review else [])
        ]
        try:
            response = await self.gateway.structured_generate(
                profile=self.profile,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "Answer the user's informational question concisely in their "
                            "language. If the intent is ASK_ABOUT_PLAN, use only the supplied "
                            "plan facts when describing the current plan. Never claim to modify, "
                            "confirm, test, release, or execute the Agent. If the intent is "
                            "EXPLORE_WORKFLOW, outline a concise, actionable candidate workflow "
                            "and end with a concrete instruction that the user can say to build "
                            "it, such as '按这个方案创建 Agent'. For other informational intents, "
                            "do not invite the user to ask a follow-up question."
                        ),
                    },
                    {
                        "role": "user",
                        "content": json.dumps(
                            {
                                "message": message,
                                "intent": intent.type.value,
                                "phase": session.phase.value,
                                "plan": plan,
                            },
                            ensure_ascii=False,
                        ),
                    },
                ],
                output_schema=_AnswerOutput.model_json_schema(),
            )
            return _AnswerOutput.model_validate(response.output).answer
        except (ModelGatewayError, TypeError, ValueError):
            return await self.fallback.answer(
                message=message,
                session=session,
                intent=intent,
            )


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
