from __future__ import annotations

import re
from typing import Literal, Protocol

from agent_contracts import (
    AgentSessionDecisionRequest,
    AgentSessionMessage,
    AgentSessionPhase,
    AgentSessionView,
    AgentSolution,
    DecisionQuestion,
    RequirementContextRevision,
    RequirementDecision,
    RequirementEvidence,
    RequirementFact,
    RequirementFactSource,
    RequirementFactStatus,
    SubmitDecisionBundleRequest,
    TurnIntentDecision,
    TurnIntentType,
    WorkflowReleaseView,
    WorkflowSandboxRunView,
)
from agent_contracts.base import JsonObject, StrictModel
from pydantic import Field

from algorithm_core.decision_bundles import DecisionOptionResolver
from algorithm_core.v2_conversation import (
    ConversationResponder,
    DeterministicConversationResponder,
)
from algorithm_core.v2_intent import (
    IntentRouter,
    LayeredIntentRouter,
    SessionDefaultIntentRouter,
)
from algorithm_core.v2_ledger import RequirementLedger
from algorithm_core.v2_planning import GraphPlanner


class ExtractedFact(StrictModel):
    key: str
    value: object
    value_type: Literal[
        "string",
        "number",
        "boolean",
        "enum",
        "string_list",
        "object",
        "schema",
        "cron",
        "duration",
        "money",
    ]
    confidence: float = Field(default=0.8, ge=0, le=1)
    status: RequirementFactStatus = RequirementFactStatus.PROPOSED
    source_type: Literal["user", "default", "policy", "capability", "model"] = "user"


class RequirementExtraction(StrictModel):
    understanding: JsonObject = Field(default_factory=dict)
    facts: list[ExtractedFact] = Field(default_factory=list)


class RequirementExtractor(Protocol):
    async def extract(
        self,
        *,
        message: str,
        context: RequirementContextRevision | None,
    ) -> RequirementExtraction: ...


class DeterministicRequirementExtractor:
    """Safe fallback that records the explicit goal without guessing domain details."""

    async def extract(
        self,
        *,
        message: str,
        context: RequirementContextRevision | None,
    ) -> RequirementExtraction:
        active = context.active_facts() if context else {}
        steps = _explicit_business_steps(message)
        goal = active.get("goal.business_outcome")
        if goal is not None:
            facts = [_steps_fact(steps)] if steps and "goal.steps" not in active else []
            return RequirementExtraction(
                understanding={"business_goal": goal.value},
                facts=facts,
            )
        normalized_goal = _normalize_business_goal(message)
        facts = [
            ExtractedFact(
                key="goal.business_outcome",
                value=normalized_goal,
                value_type="string",
                confidence=1.0,
                status=RequirementFactStatus.CONFIRMED,
            )
        ]
        if steps:
            facts.append(_steps_fact(steps))
        return RequirementExtraction(
            understanding={"business_goal": normalized_goal},
            facts=facts,
        )


def _normalize_business_goal(message: str) -> str:
    value = message.strip()
    value = re.sub(r"^(?:你好|您好)[，,！!。\s]*", "", value)
    value = re.split(r"[，,。；;]?\s*(?:包括|包含|步骤为)\s*", value, maxsplit=1)[0]
    value = re.sub(
        r"^(?:当前)?(?:我)?(?:只)?(?:想|希望|需要)(?:要)?(?:实现|创建|构建|做)(?:一个)?",
        "",
        value,
    ).strip(" ，,。.!！")
    value = re.sub(r"的(?=[\u4e00-\u9fff]+功能$)", "", value)
    value = re.sub(r"功能$", "", value).strip()
    return value or message.strip()


def _explicit_business_steps(message: str) -> list[str]:
    match = re.search(r"(?:包括|包含|步骤为)\s*([^。！？!?]+)", message)
    if match is None:
        return []
    return [
        item.strip(" ，,、；;。")
        for item in re.split(r"[，,、；;]", match.group(1))
        if item.strip(" ，,、；;。")
    ]


def _steps_fact(steps: list[str]) -> ExtractedFact:
    return ExtractedFact(
        key="goal.steps",
        value=steps,
        value_type="string_list",
        confidence=1.0,
        status=RequirementFactStatus.CONFIRMED,
    )


class AgentCreationOrchestrator:
    """Single V2 construction state machine; frontend and control APIs only project it."""

    def __init__(
        self,
        planner: GraphPlanner,
        *,
        extractor: RequirementExtractor | None = None,
        intent_router: IntentRouter | None = None,
        conversation_responder: ConversationResponder | None = None,
    ) -> None:
        self.planner = planner
        self.extractor = extractor or DeterministicRequirementExtractor()
        self.intent_router = intent_router or LayeredIntentRouter(SessionDefaultIntentRouter())
        self.conversation_responder = conversation_responder or DeterministicConversationResponder()
        self.ledger = RequirementLedger()
        self.decision_resolver = DecisionOptionResolver()

    async def create(
        self,
        *,
        session_id: str,
        workspace_id: str,
        message: str,
        message_id: str,
        permissions: frozenset[str],
        intent_hint: TurnIntentType | None = None,
    ) -> AgentSessionView:
        empty = RequirementContextRevision(session_id=session_id, revision=1)
        intent = await self.intent_router.classify(
            message=message,
            session=None,
            intent_hint=intent_hint,
        )
        if intent.type is not TurnIntentType.CREATE_AGENT:
            initial = AgentSessionView(
                id=session_id,
                workspace_id=workspace_id,
                phase=AgentSessionPhase.DISCOVERY,
                messages=[
                    AgentSessionMessage(
                        id=message_id,
                        role="user",
                        content=message,
                        requirement_revision=empty.revision,
                    )
                ],
                requirement_context=empty,
                last_intent=intent,
                events=[_intent_event(intent, message_id=message_id)],
            )
            return await self._handle_non_planning_turn(
                initial,
                message=message,
                message_id=message_id,
                intent=intent,
                user_message_already_added=True,
            )
        extraction = await self.extractor.extract(message=message, context=None)
        context = self._merge_extraction(empty, extraction, message_id=message_id)
        session = AgentSessionView(
            id=session_id,
            workspace_id=workspace_id,
            phase=AgentSessionPhase.DISCOVERY,
            messages=[
                AgentSessionMessage(
                    id=message_id,
                    role="user",
                    content=message,
                    requirement_revision=context.revision,
                )
            ],
            requirement_context=context,
            understanding=extraction.understanding,
            last_intent=intent,
            events=[
                {"type": "session.created", "message_id": message_id},
                _intent_event(intent, message_id=message_id),
            ],
        )
        return self._respond(await self._refresh(session, permissions=permissions))

    async def turn(
        self,
        session: AgentSessionView,
        *,
        message: str,
        message_id: str,
        permissions: frozenset[str],
        intent_hint: TurnIntentType | None = None,
    ) -> AgentSessionView:
        intent = await self.intent_router.classify(
            message=message,
            session=session,
            intent_hint=intent_hint,
        )
        routed = session.model_copy(
            update={
                "last_intent": intent,
                "events": [*session.events, _intent_event(intent, message_id=message_id)],
            }
        )
        if intent.type in {
            TurnIntentType.DIRECT_ANSWER,
            TurnIntentType.EXPLORE_WORKFLOW,
            TurnIntentType.ASK_ABOUT_PLAN,
            TurnIntentType.UNCLEAR,
            TurnIntentType.CANCEL_OR_STOP,
            TurnIntentType.RUN_SANDBOX,
            TurnIntentType.RELEASE_AGENT,
        }:
            return await self._handle_non_planning_turn(
                routed,
                message=message,
                message_id=message_id,
                intent=intent,
            )
        if intent.type is TurnIntentType.CONFIRM_PLAN:
            self._require_phase(routed, AgentSessionPhase.SOLUTION_REVIEW)
            if routed.solution is None:
                raise ValueError("session has no solution to confirm")
            with_user = self._append_user_message(routed, message=message, message_id=message_id)
            return await self.confirm_solution(
                with_user,
                solution_id=routed.solution.id,
                requirement_revision=routed.requirement_context.revision,
                permissions=permissions,
            )
        if intent.type is TurnIntentType.ANSWER_PENDING_DECISION:
            if routed.pending_decision is None:
                return await self._handle_non_planning_turn(
                    routed,
                    message=message,
                    message_id=message_id,
                    intent=TurnIntentDecision(
                        type=TurnIntentType.UNCLEAR,
                        confidence=0,
                        source="session_context",
                        evidence=["当前没有等待回答的确认问题"],
                    ),
                )
            value = _parse_pending_answer(routed.pending_decision.fact_key, message)
            return await self.decide(
                routed,
                AgentSessionDecisionRequest(
                    decision_id=routed.pending_decision.id,
                    fact_key=routed.pending_decision.fact_key,
                    value=value,
                    value_type=_requirement_value_type(value),
                ),
                message_id=message_id,
                permissions=permissions,
            )
        allowed = (
            (
                AgentSessionPhase.DISCOVERY,
                AgentSessionPhase.CLARIFICATION,
                AgentSessionPhase.SOLUTION_REVIEW,
            )
            if intent.type is TurnIntentType.CREATE_AGENT
            else (
                AgentSessionPhase.CLARIFICATION,
                AgentSessionPhase.SOLUTION_REVIEW,
                AgentSessionPhase.BUILDING,
                AgentSessionPhase.TESTING,
                AgentSessionPhase.READY_TO_RELEASE,
            )
        )
        self._require_phase(routed, *allowed)
        extraction = await self.extractor.extract(
            message=message,
            context=routed.requirement_context,
        )
        context = self._merge_extraction(
            routed.requirement_context,
            extraction,
            message_id=message_id,
        )
        superseded_events = [
            *routed.events,
            *(
                [{"type": "workflow.draft.superseded", "draft_id": routed.draft.id}]
                if routed.draft is not None
                else []
            ),
        ]
        updated = routed.model_copy(
            update={
                "requirement_context": context,
                "understanding": {**session.understanding, **extraction.understanding},
                "messages": [
                    *session.messages,
                    AgentSessionMessage(
                        id=message_id,
                        role="user",
                        content=message,
                        requirement_revision=context.revision,
                    ),
                ],
                "events": [
                    *superseded_events,
                    {"type": "requirement.updated", "message_id": message_id},
                ],
                "solution": None,
                "pending_decision": None,
                "draft": None,
                "sandbox_run": None,
                "release": None,
            }
        )
        return self._respond(await self._refresh(updated, permissions=permissions))

    async def _handle_non_planning_turn(
        self,
        session: AgentSessionView,
        *,
        message: str,
        message_id: str,
        intent: TurnIntentDecision,
        user_message_already_added: bool = False,
    ) -> AgentSessionView:
        current = (
            session
            if user_message_already_added
            else self._append_user_message(session, message=message, message_id=message_id)
        )
        events = list(current.events)
        if intent.type is TurnIntentType.UNCLEAR:
            response = (
                "我还不能确定您是想咨询当前方案，还是要修改 Agent。"
                "请明确说明“解释方案”或“修改流程”，本轮不会改变画布。"
            )
            kind = "clarification"
        elif intent.type is TurnIntentType.CANCEL_OR_STOP:
            response = "已停止当前对话操作，本轮没有修改需求、计划或画布。"
            kind = "status"
        elif intent.type is TurnIntentType.RUN_SANDBOX:
            response = (
                "已识别为沙箱测试请求。请使用当前 Draft 的“沙箱测试”操作启动测试；"
                "本轮对话不会修改流程。"
                if current.draft is not None
                else "当前还没有可测试的 Workflow Draft，请先确认并完成计划构建。"
            )
            kind = "status"
            events.append({"type": "sandbox.requested", "message_id": message_id})
        elif intent.type is TurnIntentType.RELEASE_AGENT:
            response = (
                "已识别为发布请求。发布属于受控操作，请使用发布按钮确认版本后执行；"
                "本轮对话不会直接发布。"
                if current.phase is AgentSessionPhase.READY_TO_RELEASE
                else "当前 Agent 尚未达到可发布状态，请先完成并通过沙箱测试。"
            )
            kind = "status"
            events.append({"type": "release.requested", "message_id": message_id})
        else:
            response = await self.conversation_responder.answer(
                message=message,
                session=current,
                intent=intent,
            )
            kind = "message"
        revision = current.requirement_context.revision
        return current.model_copy(
            update={
                "last_intent": intent,
                "events": events,
                "messages": [
                    *current.messages,
                    AgentSessionMessage(
                        id=f"assistant-route-{message_id}",
                        role="assistant",
                        content=response,
                        kind=kind,
                        requirement_revision=revision,
                    ),
                ],
            }
        )

    @staticmethod
    def _append_user_message(
        session: AgentSessionView,
        *,
        message: str,
        message_id: str,
    ) -> AgentSessionView:
        return session.model_copy(
            update={
                "messages": [
                    *session.messages,
                    AgentSessionMessage(
                        id=message_id,
                        role="user",
                        content=message,
                        requirement_revision=session.requirement_context.revision,
                    ),
                ]
            }
        )

    async def decide(
        self,
        session: AgentSessionView,
        request: AgentSessionDecisionRequest,
        *,
        message_id: str,
        permissions: frozenset[str],
    ) -> AgentSessionView:
        self._require_phase(
            session,
            AgentSessionPhase.CLARIFICATION,
            AgentSessionPhase.BUILDING,
        )
        pending = session.pending_decision
        if pending is None:
            raise ValueError("session has no pending decision")
        if pending.id != request.decision_id or pending.fact_key != request.fact_key:
            raise ValueError("decision is missing or stale")
        revision = session.requirement_context.revision + 1
        fact = RequirementFact(
            id=f"fact-{revision}-{request.fact_key.replace('.', '-')}",
            key=request.fact_key,
            namespace=request.fact_key.split(".", 1)[0],
            value=request.value,
            value_type=request.value_type,
            status=RequirementFactStatus.CONFIRMED,
            source=RequirementFactSource(type="user", message_id=message_id),
            confidence=1.0,
            revision=revision,
        )
        decision = RequirementDecision(
            id=request.decision_id,
            decision_key=request.fact_key,
            selected_value=request.value,
            source_message_id=message_id,
            revision=revision,
        )
        context = self.ledger.decide(session.requirement_context, decision, fact)
        decision_phase = session.phase
        updated = session.model_copy(
            update={
                "requirement_context": context,
                "pending_decision": None,
                "events": [
                    *session.events,
                    {"type": "decision.confirmed", "decision_id": request.decision_id},
                ],
                "messages": [
                    *session.messages,
                    AgentSessionMessage(
                        id=message_id,
                        role="user",
                        content=f"已确认：{request.fact_key} = {request.value}",
                        requirement_revision=context.revision,
                    ),
                ],
            }
        )
        if decision_phase is AgentSessionPhase.BUILDING:
            draft = await self.planner.plan(
                session_id=session.id,
                workspace_id=session.workspace_id,
                context=context,
                permissions=permissions,
            )
            phase = (
                AgentSessionPhase.BUILDING
                if draft.validation_errors or draft.pending_decision is not None
                else AgentSessionPhase.TESTING
            )
            replanned = updated.model_copy(
                update={
                    "phase": phase,
                    "draft": draft,
                    "pending_decision": draft.pending_decision,
                    "events": [
                        *updated.events,
                        {
                            "type": "workflow.draft.replanned",
                            "draft_id": draft.id,
                            "decision_id": request.decision_id,
                        },
                    ],
                }
            )
            return self._respond_after_replan(replanned)
        updated = updated.model_copy(update={"solution": None, "draft": None})
        return self._respond(await self._refresh(updated, permissions=permissions))

    async def decide_bundle(
        self,
        session: AgentSessionView,
        request: SubmitDecisionBundleRequest,
        *,
        message_id: str,
        permissions: frozenset[str],
    ) -> AgentSessionView:
        """Atomically apply one independent V4 decision bundle."""
        bundle = session.decision_bundle
        if bundle is None:
            if any(event.get("type") == "decision.bundle_confirmed" for event in session.events):
                return session
            raise ValueError("session has no current decision bundle")
        if (
            request.requirement_revision != bundle.requirement_revision
            or request.bundle_sha256 != bundle.content_sha256
        ):
            raise ValueError("decision bundle or requirement revision is stale")
        submitted = {answer.question_id: answer.value for answer in request.answers}
        questions = {question.id: question for question in bundle.questions}
        if set(submitted) != set(questions) or len(submitted) != len(request.answers):
            raise ValueError("answers must contain every current decision question exactly once")
        facts: list[RequirementFact] = []
        next_revision = session.requirement_context.revision + 1
        for question_id, value in submitted.items():
            question = questions[question_id]
            self._validate_bundle_answer(question, value)
            facts.append(
                RequirementFact(
                    id=f"answer-{next_revision}-{question.fact_key.replace('.', '-')}",
                    key=question.fact_key,
                    namespace=question.fact_key.split(".", 1)[0],
                    value=value,
                    value_type="string_list"
                    if isinstance(value, list)
                    else _requirement_value_type(value),
                    status=RequirementFactStatus.CONFIRMED,
                    source=RequirementFactSource(type="user", message_id=message_id),
                    confidence=1.0,
                    revision=next_revision,
                )
            )
        context = self.ledger.merge(session.requirement_context, facts)
        updated = session.model_copy(
            update={
                "requirement_context": context,
                "decision_bundle": None,
                "pending_decision": None,
                "solution": None,
                "draft": None,
                "sandbox_run": None,
                "release": None,
                "events": [
                    *session.events,
                    {
                        "type": "decision.bundle_confirmed",
                        "bundle_id": bundle.id,
                        "question_ids": sorted(submitted),
                    },
                ],
                "messages": [
                    *session.messages,
                    AgentSessionMessage(
                        id=message_id,
                        role="user",
                        content="已提交本批偏好选择",
                        requirement_revision=context.revision,
                    ),
                ],
            }
        )
        return self._respond(await self._refresh(updated, permissions=permissions))

    @staticmethod
    def _validate_bundle_answer(question: DecisionQuestion, value: object) -> None:
        # Kept local and strict: only enumerated values are accepted unless the
        # question explicitly exposes the on-demand "Other" escape hatch.
        options = question.options
        allowed = [option.value for option in options]
        min_selections = question.min_selections
        max_selections = question.max_selections
        control = question.control.value
        values = value if control == "multi_select" else [value]
        if not isinstance(values, list) or not (
            min_selections <= len(values) <= max_selections
        ):
            raise ValueError("decision answer has an invalid selection count")
        for item in values:
            if item not in allowed and not question.allow_custom:
                raise ValueError("decision answer contains a value outside the allowed options")
            if item not in allowed and (
                not isinstance(item, str) or not item.strip() or len(item) > 500
            ):
                raise ValueError("custom decision values must be short non-empty strings")

    async def confirm_solution(
        self,
        session: AgentSessionView,
        *,
        solution_id: str,
        requirement_revision: int,
        permissions: frozenset[str],
    ) -> AgentSessionView:
        self._require_phase(session, AgentSessionPhase.SOLUTION_REVIEW)
        if session.solution is None or session.solution.id != solution_id:
            raise ValueError("solution is missing or stale")
        if session.requirement_context.revision != requirement_revision:
            raise ValueError("requirement revision is stale")
        if (
            session.solution.status != "READY"
            or session.pending_decision is not None
            or session.decision_bundle is not None
        ):
            raise ValueError("solution is not ready for confirmation")
        confirmed_solution = session.solution.model_copy(update={"status": "CONFIRMED"})
        draft = await self.planner.plan(
            session_id=session.id,
            workspace_id=session.workspace_id,
            context=session.requirement_context,
            permissions=permissions,
        )
        phase = (
            AgentSessionPhase.BUILDING
            if draft.validation_errors or draft.pending_decision is not None
            else AgentSessionPhase.TESTING
        )
        return session.model_copy(
            update={
                "phase": phase,
                "solution": confirmed_solution,
                "draft": draft,
                "pending_decision": draft.pending_decision,
                "events": [
                    *session.events,
                    {"type": "solution.confirmed", "solution_id": solution_id},
                    {"type": "workflow.draft.created", "draft_id": draft.id},
                ],
                "messages": [
                    *session.messages,
                    AgentSessionMessage(
                        id=f"assistant-draft-{draft.id}",
                        role="assistant",
                        content=(
                            "方案已确认，并已生成可验证的 Workflow Draft。"
                            if not draft.validation_errors
                            else "方案已确认，但 Draft 仍有校验问题需要修复。"
                        ),
                        kind="status",
                        requirement_revision=session.requirement_context.revision,
                    ),
                ],
            }
        )

    def record_sandbox_result(
        self,
        session: AgentSessionView,
        run: WorkflowSandboxRunView,
    ) -> AgentSessionView:
        self._require_phase(session, AgentSessionPhase.TESTING)
        if session.draft is None or session.draft.id != run.draft_id:
            raise ValueError("sandbox result references a missing or stale Draft")
        if run.workspace_id != session.workspace_id:
            raise ValueError("sandbox result workspace does not match the Agent session")
        succeeded = run.status == "SUCCEEDED"
        return session.model_copy(
            update={
                "phase": (
                    AgentSessionPhase.READY_TO_RELEASE if succeeded else AgentSessionPhase.TESTING
                ),
                "sandbox_run": run.model_dump(mode="json"),
                "events": [
                    *session.events,
                    {
                        "type": "sandbox.completed",
                        "run_id": run.id,
                        "status": run.status,
                    },
                ],
                "messages": [
                    *session.messages,
                    AgentSessionMessage(
                        id=f"assistant-sandbox-{run.id}",
                        role="assistant",
                        content=(
                            "沙箱测试已通过，可以生成发布包。"
                            if succeeded
                            else "沙箱测试未通过，请根据测试报告修正 Draft。"
                        ),
                        kind="status",
                        requirement_revision=session.requirement_context.revision,
                    ),
                ],
            }
        )

    def record_release(
        self,
        session: AgentSessionView,
        release: WorkflowReleaseView,
    ) -> AgentSessionView:
        if session.phase is not AgentSessionPhase.READY_TO_RELEASE:
            raise ValueError("Agent session is not ready to release")
        if session.draft is None or session.draft.id != release.draft_id:
            raise ValueError("release references a missing or stale Draft")
        if release.session_id != session.id or release.workspace_id != session.workspace_id:
            raise ValueError("release scope does not match the Agent session")
        return session.model_copy(
            update={
                "phase": AgentSessionPhase.RELEASED,
                "release": release.model_dump(mode="json"),
                "events": [
                    *session.events,
                    {
                        "type": "workflow.released",
                        "release_id": release.id,
                        "version": release.version,
                    },
                ],
                "messages": [
                    *session.messages,
                    AgentSessionMessage(
                        id=f"assistant-release-{release.id}",
                        role="assistant",
                        content=f"Workflow {release.graph_id}@{release.version} 已发布。",
                        kind="status",
                        requirement_revision=session.requirement_context.revision,
                    ),
                ],
            }
        )

    @staticmethod
    def _require_phase(
        session: AgentSessionView,
        *allowed: AgentSessionPhase,
    ) -> None:
        if session.phase not in allowed:
            expected = ", ".join(item.value for item in allowed)
            raise ValueError(
                f"operation is not allowed in phase {session.phase.value}; expected {expected}"
            )

    @staticmethod
    def _respond(session: AgentSessionView) -> AgentSessionView:
        revision = session.requirement_context.revision
        if session.pending_decision is not None:
            if session.solution is not None and session.solution.plan_review is not None:
                content = AgentCreationOrchestrator._plan_response(session.solution)
            else:
                content = session.pending_decision.question
            kind = "clarification"
        elif session.solution is not None:
            content = AgentCreationOrchestrator._plan_response(session.solution)
            kind = "solution"
        else:
            content = "我正在理解目标，请继续说明这个 Agent 要交付的业务结果。"
            kind = "clarification"
        return session.model_copy(
            update={
                "messages": [
                    *session.messages,
                    AgentSessionMessage(
                        id=f"assistant-{revision}-{len(session.messages) + 1}",
                        role="assistant",
                        content=content,
                        kind=kind,
                        requirement_revision=revision,
                    ),
                ]
            }
        )

    @staticmethod
    def _plan_response(solution: AgentSolution) -> str:
        review = solution.plan_review
        if review is None:
            steps = "、".join(solution.business_steps) or "待规划"
            return (
                f"我已形成 Agent 方案：{solution.name}。"
                f"当前业务步骤为：{steps}。请核对方案后确认构建。"
            )
        lines = [review.title, "", review.summary, "", "计划步骤"]
        for item in review.items:
            marker = "✓" if item.status.value == "ready" else "○"
            detail = f"：{item.description}" if item.description else ""
            lines.append(f"{marker} {item.order}. {item.title}{detail}")
            if item.blocking_reason:
                lines.append(f"   {item.blocking_reason}")
        if review.excluded_scope:
            lines.extend(["", "本计划不包含", *[f"- {item}" for item in review.excluded_scope]])
        if review.validation_summary:
            lines.extend(["", "计划校验", *[f"- {item}" for item in review.validation_summary]])
        if review.pending_decision is not None:
            lines.extend(["", "需要确认", review.pending_decision.question])
        elif review.confirmable:
            lines.extend(["", "计划已经具备构建条件，请确认后生成 Workflow Draft。"])
        return "\n".join(lines)

    @staticmethod
    def _respond_after_replan(session: AgentSessionView) -> AgentSessionView:
        revision = session.requirement_context.revision
        if session.pending_decision is not None:
            content = session.pending_decision.question
            kind = "clarification"
        elif session.draft is not None and session.draft.validation_errors:
            content = "关键确认已记录，但 Draft 仍有校验问题需要处理。"
            kind = "status"
        else:
            content = "关键确认已记录，Workflow Draft 已更新，可以进行沙箱测试。"
            kind = "status"
        return session.model_copy(
            update={
                "messages": [
                    *session.messages,
                    AgentSessionMessage(
                        id=f"assistant-replan-{revision}-{len(session.messages) + 1}",
                        role="assistant",
                        content=content,
                        kind=kind,
                        requirement_revision=revision,
                    ),
                ]
            }
        )

    async def _refresh(
        self,
        session: AgentSessionView,
        *,
        permissions: frozenset[str],
    ) -> AgentSessionView:
        resolution = self.decision_resolver.resolve(session.requirement_context)
        session = session.model_copy(update={"requirement_context": resolution.context})
        goal = self.planner.goal_compiler.compile(session.requirement_context)
        if not goal.description:
            return session.model_copy(update={"phase": AgentSessionPhase.DISCOVERY})
        plan_review = await self.planner.preview(
            context=session.requirement_context,
            workspace_id=session.workspace_id,
            permissions=permissions,
        )
        pending = None
        solution = AgentSolution(
            id=f"solution-{session.id}-{session.requirement_context.revision}",
            name=goal.description[:200],
            goal=goal.description,
            business_steps=[item.title for item in plan_review.items],
            assumptions=plan_review.assumptions,
            risks=[],
            pending_decision=pending,
            plan_review=plan_review,
            status="READY" if plan_review.confirmable and resolution.bundle is None else "DRAFT",
            requirement_revision=session.requirement_context.revision,
        )
        return session.model_copy(
            update={
                "phase": (
                    AgentSessionPhase.CLARIFICATION
                    if resolution.bundle is not None
                    else AgentSessionPhase.SOLUTION_REVIEW
                ),
                "solution": solution,
                "pending_decision": pending,
                "decision_bundle": resolution.bundle,
            }
        )

    def _merge_extraction(
        self,
        context: RequirementContextRevision,
        extraction: RequirementExtraction,
        *,
        message_id: str,
    ) -> RequirementContextRevision:
        revision = context.revision + 1
        facts = [
            RequirementFact(
                id=f"fact-{revision}-{index}",
                key=item.key,
                namespace=item.key.split(".", 1)[0],
                value=(
                    _normalize_business_goal(item.value)
                    if item.key == "goal.business_outcome" and isinstance(item.value, str)
                    else item.value
                ),
                value_type=item.value_type,
                status=item.status,
                source=RequirementFactSource(type=item.source_type, message_id=message_id),
                confidence=item.confidence,
                revision=revision,
            )
            for index, item in enumerate(extraction.facts, start=1)
        ]
        return self.ledger.merge(
            context,
            facts,
            evidence=[
                RequirementEvidence(
                    fact_id=fact.id,
                    source_type="message",
                    source_id=message_id,
                )
                for fact in facts
                if fact.source.type == "user"
            ],
        )


def _intent_event(intent: TurnIntentDecision, *, message_id: str) -> JsonObject:
    return {
        "type": "turn.intent.classified",
        "message_id": message_id,
        "intent": intent.type.value,
        "confidence": intent.confidence,
        "source": intent.source,
        "should_plan": intent.should_plan,
        "should_mutate_requirement": intent.should_mutate_requirement,
        "evidence": intent.evidence,
    }


def _parse_pending_answer(fact_key: str, message: str) -> object:
    value = message.strip()
    if fact_key == "output.fields" or "," in value or "，" in value:
        return [item.strip() for item in re.split(r"[,，]", value) if item.strip()]
    return value


def _requirement_value_type(
    value: object,
) -> Literal[
    "string",
    "number",
    "boolean",
    "enum",
    "string_list",
    "object",
    "schema",
    "cron",
    "duration",
    "money",
]:
    if isinstance(value, list):
        return "string_list"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, dict):
        return "object"
    return "string"
