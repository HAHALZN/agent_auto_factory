from __future__ import annotations

import re
from typing import Literal, Protocol

from agent_contracts import (
    AgentSessionDecisionRequest,
    AgentSessionMessage,
    AgentSessionPhase,
    AgentSessionView,
    AgentSolution,
    RequirementContextRevision,
    RequirementDecision,
    RequirementEvidence,
    RequirementFact,
    RequirementFactSource,
    RequirementFactStatus,
    WorkflowReleaseView,
    WorkflowSandboxRunView,
)
from agent_contracts.base import JsonObject, StrictModel
from pydantic import Field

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
        if "goal.business_outcome" in active:
            return RequirementExtraction(
                understanding={"business_goal": active["goal.business_outcome"].value},
                facts=[],
            )
        return RequirementExtraction(
            understanding={"business_goal": _normalize_business_goal(message)},
            facts=[
                ExtractedFact(
                    key="goal.business_outcome",
                    value=_normalize_business_goal(message),
                    value_type="string",
                    confidence=1.0,
                    status=RequirementFactStatus.CONFIRMED,
                )
            ],
        )


def _normalize_business_goal(message: str) -> str:
    value = message.strip()
    value = re.sub(
        r"^(?:当前)?(?:我)?(?:只)?(?:想|希望|需要)(?:要)?(?:实现|创建|构建|做)(?:一个)?",
        "",
        value,
    ).strip(" ，,。.!！")
    value = re.sub(r"的(?=[\u4e00-\u9fff]+功能$)", "", value)
    value = re.sub(r"功能$", "", value).strip()
    return value or message.strip()


class AgentCreationOrchestrator:
    """Single V2 construction state machine; frontend and control APIs only project it."""

    def __init__(
        self,
        planner: GraphPlanner,
        *,
        extractor: RequirementExtractor | None = None,
    ) -> None:
        self.planner = planner
        self.extractor = extractor or DeterministicRequirementExtractor()
        self.ledger = RequirementLedger()

    async def create(
        self,
        *,
        session_id: str,
        workspace_id: str,
        message: str,
        message_id: str,
        permissions: frozenset[str],
    ) -> AgentSessionView:
        empty = RequirementContextRevision(session_id=session_id, revision=1)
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
            events=[{"type": "session.created", "message_id": message_id}],
        )
        return self._respond(await self._refresh(session, permissions=permissions))

    async def turn(
        self,
        session: AgentSessionView,
        *,
        message: str,
        message_id: str,
        permissions: frozenset[str],
    ) -> AgentSessionView:
        self._require_phase(
            session,
            AgentSessionPhase.DISCOVERY,
            AgentSessionPhase.CLARIFICATION,
            AgentSessionPhase.SOLUTION_REVIEW,
        )
        extraction = await self.extractor.extract(
            message=message,
            context=session.requirement_context,
        )
        context = self._merge_extraction(
            session.requirement_context,
            extraction,
            message_id=message_id,
        )
        updated = session.model_copy(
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
                    *session.events,
                    {"type": "requirement.updated", "message_id": message_id},
                ],
                "solution": None,
                "pending_decision": None,
                "draft": None,
            }
        )
        return self._respond(await self._refresh(updated, permissions=permissions))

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
        if session.solution.status != "READY" or session.pending_decision is not None:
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
        goal = self.planner.goal_compiler.compile(session.requirement_context)
        if not goal.description:
            return session.model_copy(update={"phase": AgentSessionPhase.DISCOVERY})
        plan_review = await self.planner.preview(
            context=session.requirement_context,
            workspace_id=session.workspace_id,
            permissions=permissions,
        )
        pending = plan_review.pending_decision
        solution = AgentSolution(
            id=f"solution-{session.id}-{session.requirement_context.revision}",
            name=goal.description[:200],
            goal=goal.description,
            business_steps=[item.title for item in plan_review.items],
            assumptions=plan_review.assumptions,
            risks=[],
            pending_decision=pending,
            plan_review=plan_review,
            status="READY" if plan_review.confirmable else "DRAFT",
            requirement_revision=session.requirement_context.revision,
        )
        return session.model_copy(
            update={
                "phase": (
                    AgentSessionPhase.CLARIFICATION
                    if pending
                    else AgentSessionPhase.SOLUTION_REVIEW
                ),
                "solution": solution,
                "pending_decision": pending,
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
                    if item.key == "goal.business_outcome"
                    and isinstance(item.value, str)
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
