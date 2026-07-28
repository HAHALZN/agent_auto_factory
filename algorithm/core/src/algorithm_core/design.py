from __future__ import annotations

import inspect
import re
from typing import Any, Literal, TypedDict

from agent_contracts import (
    ClarificationQuestion,
    DesignSolutionPayload,
    DesignTurnResponseKind,
    DesignTurnResult,
    MissingDecision,
    GraphEditProposal,
    RequirementReadinessReport,
    RequirementSpec,
    SolutionManifest,
    ValidationLevel,
)
from agent_contracts.base import JsonObject
from agent_contracts.solutions import (
    AddNodeCommand,
    ConnectNodesCommand,
    GraphCommand,
    GraphValidationReport,
    SetEntrypointCommand,
)
from langgraph.graph import END, START, StateGraph

from algorithm_core.catalog import CapabilityCatalog
from algorithm_core.constrained_planning import ConstrainedGraphPlanner, PlanningResult
from algorithm_core.delivery import RuntimeClassifier
from algorithm_core.editing import GraphCommandCompiler, commands_from_instruction
from algorithm_core.errors import CapabilityGapError
from algorithm_core.paper_solution import (
    build_section_paper_manifest,
    paper_scope_excludes_knowledge,
)
from algorithm_core.planning_seeds import (
    HIGH_QUALITY_SEED_RELIABILITY,
    high_quality_seed_manifests,
)
from algorithm_core.planning import PlanningModel
from algorithm_core.validation import AlgorithmManifestValidator, ManifestValidationError


async def _emit_planning_stage(
    observer: object | None,
    *,
    stage: str,
    status: str,
    summary: str,
    metrics: dict[str, int | float] | None = None,
) -> None:
    """Emit an optional, business-safe planning progress event.

    Planning remains usable in tests and synchronous callers that do not have
    a task observer.  The observer is intentionally duck-typed so existing
    runtime step observers remain backwards compatible.
    """

    callback = getattr(observer, "planning_stage", None)
    if callback is None:
        return
    result = callback(
        stage=stage,
        status=status,
        summary=summary,
        metrics=metrics or {},
    )
    if inspect.isawaitable(result):
        await result


class DesignGraphState(TypedDict, total=False):
    request: DesignSolutionPayload
    requirement: RequirementSpec
    confirmed_facts: JsonObject
    questions: list[ClarificationQuestion]
    action: Literal["ask", "plan", "edit"]
    commands: list[GraphCommand]
    patch: list[JsonObject]
    candidate_manifest: SolutionManifest
    affected_nodes: list[str]
    validation: GraphValidationReport
    readiness: RequirementReadinessReport
    execution_plan: object
    response: str
    workspace_id: str | None
    permissions: frozenset[str]
    planning_result: PlanningResult
    pending_decision: MissingDecision
    observer: object | None


class DesignSolutionGraph:
    def __init__(
        self,
        catalog: CapabilityCatalog,
        *,
        planning_model: PlanningModel | None = None,
        runtime_version: str = "1.0.0",
    ) -> None:
        self.catalog = catalog
        del planning_model
        self.compiler = GraphCommandCompiler(catalog)
        self.validator = AlgorithmManifestValidator(catalog)
        self.classifier = RuntimeClassifier(catalog)
        self.constrained_planner = ConstrainedGraphPlanner(
            catalog,
            runtime_version=runtime_version,
            reliability_overrides=HIGH_QUALITY_SEED_RELIABILITY,
        )
        self.high_quality_seeds = high_quality_seed_manifests(catalog)
        self.graph = self._compile()

    async def execute(
        self,
        payload: DesignSolutionPayload,
        *,
        workspace_id: str | None = None,
        permissions: frozenset[str] = frozenset(),
        observer: object | None = None,
    ) -> DesignTurnResult:
        await _emit_planning_stage(
            observer,
            stage="requirement_understanding",
            status="running",
            summary="正在提取业务目标、输入、输出和约束。",
        )
        state = await self.graph.ainvoke(
            {
                "request": payload,
                "workspace_id": workspace_id,
                "permissions": permissions,
                "observer": observer,
            }
        )
        proposal = None
        candidate = state.get("candidate_manifest")
        commands = state.get("commands", [])
        patch = state.get("patch", [])
        if candidate is not None and (payload.manifest_revision == 0 or commands or patch):
            proposal = GraphEditProposal(
                base_revision=payload.manifest_revision,
                commands=commands,
                patch=patch,
                manifest=candidate,
                affected_nodes=state.get("affected_nodes", []),
                change_summary=_change_summary(payload.manifest, candidate),
                validation=state.get(
                    "validation",
                    GraphValidationReport(valid=True),
                ),
            )
        plan = state.get("execution_plan")
        planning = state.get("planning_result")
        return DesignTurnResult(
            response_kind=(
                DesignTurnResponseKind.GRAPH_EDIT_PROPOSAL
                if proposal is not None
                else (
                    DesignTurnResponseKind.REQUIREMENT_CLARIFICATION
                    if state.get("questions")
                    else DesignTurnResponseKind.GENERAL_ANSWER
                )
            ),
            assistant_message=state["response"],
            requirement=state["requirement"],
            questions=state.get("questions", []),
            readiness=state["readiness"],
            proposal=proposal,
            execution_plan=plan,
            requirement_delta=planning.requirement_delta if planning is not None else None,
            goal_dag=planning.goal_dag if planning is not None else None,
            recommended_plan=planning.recommended if planning is not None else None,
            alternative_plans=planning.alternatives if planning is not None else [],
            retrieval_explanations=(
                planning.retrieval_explanations if planning is not None else []
            ),
            pending_decision=state.get("pending_decision"),
            planning_feedback_token=(
                f"{payload.requirement_version}:{payload.manifest_revision}:"
                f"{planning.recommended.id}"
                if planning is not None and planning.recommended is not None
                else None
            ),
        )

    def _compile(self) -> Any:
        graph: Any = StateGraph(DesignGraphState)
        graph.add_node("load_context", self._load_context)
        graph.add_node("extract_explicit_facts", self._extract_explicit_facts)
        graph.add_node("update_requirement", self._update_requirement)
        graph.add_node("detect_requirement_gaps", self._detect_requirement_gaps)
        graph.add_node("route_action", self._route_action)
        graph.add_node("ask_questions", self._ask_questions)
        graph.add_node("retrieve_capabilities", self._retrieve_capabilities)
        graph.add_node("plan_graph", self._plan_graph)
        graph.add_node("edit_graph", self._edit_graph)
        graph.add_node("apply_commands", self._apply_commands)
        graph.add_node("validate_manifest", self._validate_manifest)
        graph.add_node("repair_graph", self._repair_graph)
        graph.add_node("evaluate_readiness", self._evaluate_readiness)
        graph.add_node("classify_execution", self._classify_execution)
        graph.add_node("compose_response", self._compose_response)
        graph.add_edge(START, "load_context")
        graph.add_edge("load_context", "extract_explicit_facts")
        graph.add_edge("extract_explicit_facts", "update_requirement")
        graph.add_edge("update_requirement", "detect_requirement_gaps")
        graph.add_edge("detect_requirement_gaps", "route_action")
        graph.add_conditional_edges(
            "route_action",
            lambda state: state["action"],
            {
                "ask": "ask_questions",
                "plan": "retrieve_capabilities",
                "edit": "retrieve_capabilities",
            },
        )
        graph.add_edge("ask_questions", "evaluate_readiness")
        graph.add_conditional_edges(
            "retrieve_capabilities",
            lambda state: state["action"],
            {"plan": "plan_graph", "edit": "edit_graph"},
        )
        graph.add_edge("plan_graph", "apply_commands")
        graph.add_edge("edit_graph", "apply_commands")
        graph.add_edge("apply_commands", "validate_manifest")
        graph.add_conditional_edges(
            "validate_manifest",
            lambda state: "valid" if state["validation"].valid else "repair",
            {"valid": "evaluate_readiness", "repair": "repair_graph"},
        )
        graph.add_edge("repair_graph", "evaluate_readiness")
        graph.add_edge("evaluate_readiness", "classify_execution")
        graph.add_edge("classify_execution", "compose_response")
        graph.add_edge("compose_response", END)
        return graph.compile()

    @staticmethod
    def _load_context(state: DesignGraphState) -> JsonObject:
        request = state["request"]
        return {"requirement": request.requirement}

    @staticmethod
    def _extract_explicit_facts(state: DesignGraphState) -> JsonObject:
        message = state["request"].user_message.strip()
        facts: JsonObject = {"latest_user_statement": message}
        threshold = re.search(
            r"(?:风险(?:分数)?(?:达到|超过|阈值(?:为|是)?)|阈值(?:为|是)?)"
            r"\s*(\d{1,3})",
            message,
        )
        if threshold is None:
            threshold = re.search(r"(\d{1,3})\s*(?:%|分|以上)", message)
        if threshold:
            facts["risk_threshold"] = int(threshold.group(1))
        approval = re.search(
            r"(?:由|让|交给)\s*([^，。；]{1,30}?)(?:审批|审核|确认)",
            message,
        )
        if approval:
            facts["approver"] = approval.group(1).strip()
        elif any(marker in message for marker in ("主管", "法务", "审核员", "审批人")):
            facts["approver"] = message
        if any(marker in message for marker in ("失败", "异常", "超时", "重试", "降级")):
            facts["failure_strategy"] = message
        if any(marker in message for marker in ("发送", "推送", "只生成", "草稿", "邮件", "短信")):
            facts["delivery_mode"] = message
        return {"confirmed_facts": facts}

    async def _update_requirement(self, state: DesignGraphState) -> JsonObject:
        request = state["request"]
        current = request.requirement
        facts = dict(current.confirmed_information)
        latest = state["confirmed_facts"]
        facts.update(latest)
        output_schema = current.output_schema
        input_schema = current.input_schema
        business_rules = list(current.business_rules)
        if _is_paper_requirement(current, request.user_message):
            input_schema = {
                "type": "object",
                "properties": {
                    "paper_source": {
                        "type": "object",
                        "properties": {
                            "artifact_id": {"type": "string"},
                            "filename": {"type": "string"},
                            "content_type": {"type": "string"},
                            "content_base64": {"type": "string"},
                            "text": {"type": "string"},
                        },
                        "required": ["filename"],
                        "additionalProperties": True,
                    }
                },
                "required": ["paper_source"],
                "additionalProperties": True,
            }
            output_schema = {
                "type": "object",
                "properties": {"result": {"type": "object"}},
                "required": ["result"],
                "additionalProperties": True,
            }
            if paper_scope_excludes_knowledge(request.user_message):
                facts["excluded_outputs"] = [
                    "knowledge_statements",
                    "evidence_links",
                    "lineage_dag",
                ]
                scope_rule = (
                    "不生成知识解析、证据链或知识溯源图，仅输出论文结构和章节分析"
                )
                if scope_rule not in business_rules:
                    business_rules.append(scope_rule)
        goal = current.business_goal
        if _is_placeholder_goal(goal):
            goal = request.user_message.strip()
        unresolved = [
            question
            for question in current.unresolved_questions
            if not _message_answers(question, request.user_message)
        ]
        blocking = [
            question
            for question in current.blocking_questions
            if not _message_answers(question, request.user_message)
        ]
        requirement = current.model_copy(
            update={
                "business_goal": goal,
                "input_schema": input_schema,
                "output_schema": output_schema,
                "business_rules": business_rules,
                "confirmed_information": facts,
                "unresolved_questions": unresolved,
                "blocking_questions": blocking,
            }
        )
        await _emit_planning_stage(
            state.get("observer"),
            stage="requirement_understanding",
            status="succeeded",
            summary="已确认本轮业务目标与已知约束。",
        )
        return {"requirement": requirement}

    @staticmethod
    def _detect_requirement_gaps(state: DesignGraphState) -> JsonObject:
        requirement = state["requirement"]
        questions = detect_clarification_questions(requirement)
        return {"questions": questions[:3]}

    @staticmethod
    def _route_action(state: DesignGraphState) -> JsonObject:
        request = state["request"]
        if not state["requirement"].business_goal.strip():
            return {"action": "ask"}
        return {"action": "plan" if request.manifest is None else "edit"}

    @staticmethod
    def _ask_questions(_: DesignGraphState) -> JsonObject:
        return {}

    async def _retrieve_capabilities(self, state: DesignGraphState) -> JsonObject:
        request = state["request"]
        if state["action"] == "plan":
            await _emit_planning_stage(
                state.get("observer"),
                stage="capability_retrieval",
                status="running",
                summary="正在检索当前工作区可复用的历史流程、子图和原子能力。",
            )
            planning = self.constrained_planner.plan(
                state["requirement"],
                solution_version=request.solution_version,
                user_message=request.user_message,
                historical_manifests=[*request.historical_manifests, *self.high_quality_seeds],
                historical_reliability=request.historical_reliability,
                workspace_id=state.get("workspace_id"),
                permissions=state.get("permissions", frozenset()),
            )
            await _emit_planning_stage(
                state.get("observer"),
                stage="capability_retrieval",
                status="succeeded",
                summary="已完成硬约束过滤与混合召回。",
                metrics={
                    "retrieval_explanations": len(planning.retrieval_explanations),
                },
            )
            await _emit_planning_stage(
                state.get("observer"),
                stage="goal_decomposition",
                status="succeeded",
                summary="已将业务需求拆解为可验证的目标依赖。",
                metrics={"goals": len(planning.goal_dag.goals)},
            )
            return {"planning_result": planning}
        candidates = self.catalog.retrieve(
            query=f"{state['requirement'].business_goal} {request.user_message}",
            workspace_id=None,
            limit=20,
        )
        if not candidates and request.manifest is None:
            raise ValueError("没有找到可用于当前需求的 VERIFIED/STABLE 原子能力")
        return {}

    async def _plan_graph(self, state: DesignGraphState) -> JsonObject:
        request = state["request"]
        planning = state.get("planning_result")
        await _emit_planning_stage(
            state.get("observer"),
            stage="candidate_synthesis",
            status="running",
            summary="正在使用受约束搜索生成候选任务图。",
        )
        if planning is not None and planning.recommended is not None:
            manifest = planning.recommended.manifest
            commands: list[GraphCommand] = [AddNodeCommand(node=node) for node in manifest.nodes]
            commands.extend(ConnectNodesCommand(edge=edge) for edge in manifest.edges)
            commands.extend(
                SetEntrypointCommand(entrypoint=entrypoint) for entrypoint in manifest.entrypoints
            )
            result = {
                "commands": commands,
                "patch": [{"op": "add", "path": "", "value": manifest.model_dump(mode="json")}],
                "candidate_manifest": manifest,
                "affected_nodes": sorted(node.id for node in manifest.nodes),
                "pending_decision": _select_pending_decision(state.get("questions", [])),
            }
            await _emit_planning_stage(
                state.get("observer"),
                stage="candidate_synthesis",
                status="succeeded",
                summary="已生成推荐候选图，并保留可解释的复用来源。",
                metrics={
                    "nodes": len(manifest.nodes),
                    "alternatives": len(planning.alternatives),
                },
            )
            return result
        raise CapabilityGapError(
            required_input=list(state["requirement"].input_schema.get("required", [])),
            expected_output=list(state["requirement"].output_schema.get("required", [])),
            description="当前工作区中没有满足硬约束的数据契约组合",
        )

    async def _edit_graph(self, state: DesignGraphState) -> JsonObject:
        request = state["request"]
        assert request.manifest is not None
        if _is_paper_requirement(state["requirement"], request.user_message) and (
            paper_scope_excludes_knowledge(request.user_message)
        ):
            candidate = build_section_paper_manifest(
                self.catalog,
                solution_version=request.solution_version,
            )
            if candidate == request.manifest:
                return {
                    "commands": [],
                    "patch": [],
                    "candidate_manifest": request.manifest,
                    "affected_nodes": [],
                }
            return {
                "commands": [],
                "patch": [
                    {
                        "op": "replace",
                        "path": "",
                        "value": candidate.model_dump(mode="json"),
                    }
                ],
                "candidate_manifest": candidate,
                "affected_nodes": sorted(
                    {
                        *(node.id for node in request.manifest.nodes),
                        *(node.id for node in candidate.nodes),
                    }
                ),
            }
        try:
            commands = commands_from_instruction(
                request.manifest,
                request.user_message,
                selected_node_ids=request.selected_node_ids,
                catalog=self.catalog,
                agent_advisor_focus=request.agent_advisor_focus,
            )
            if not commands:
                raise ValueError("no deterministic graph operation matched the instruction")
            candidate, patch, affected = self.compiler.apply(request.manifest, commands)
            _require_edit_scope(
                request.manifest,
                affected,
                selected_node_ids=request.selected_node_ids,
                instruction=request.user_message,
            )
            return {
                "commands": commands,
                "patch": patch,
                "candidate_manifest": candidate,
                "affected_nodes": affected,
            }
        except (ManifestValidationError, ValueError):
            # Do not delegate topology creation to an LLM. The next turn can
            # collect the missing business decision and re-enter constrained
            # planning instead.
            return {
                "commands": [],
                "patch": [],
                "candidate_manifest": request.manifest,
                "affected_nodes": [],
            }

    @staticmethod
    def _apply_commands(_: DesignGraphState) -> JsonObject:
        return {}

    async def _validate_manifest(self, state: DesignGraphState) -> JsonObject:
        candidate = state["candidate_manifest"]
        await _emit_planning_stage(
            state.get("observer"),
            stage="graph_validation",
            status="running",
            summary="正在校验图结构、数据契约、权限和策略约束。",
        )
        try:
            self.validator.validate(
                candidate,
                level=ValidationLevel.TEST,
                required_outputs=_required_schema_fields(state["requirement"].output_schema),
            )
        except ManifestValidationError as exc:
            result = {
                "validation": GraphValidationReport(
                    valid=False,
                    errors=exc.errors,
                )
            }
            await _emit_planning_stage(
                state.get("observer"),
                stage="graph_validation",
                status="failed",
                summary="候选图未通过静态校验，将生成修复建议。",
                metrics={"errors": len(exc.errors)},
            )
            return result
        await _emit_planning_stage(
            state.get("observer"),
            stage="graph_validation",
            status="succeeded",
            summary="候选图已通过静态结构、契约与策略校验。",
        )
        return {"validation": GraphValidationReport(valid=True)}

    @staticmethod
    def _repair_graph(state: DesignGraphState) -> JsonObject:
        validation = state["validation"]
        return {
            "validation": GraphValidationReport(
                valid=False,
                errors=validation.errors,
                warnings=["自动修复未能生成合法候选图；当前 Manifest revision 未改变"],
            )
        }

    def _evaluate_readiness(self, state: DesignGraphState) -> JsonObject:
        candidate = state.get("candidate_manifest") or state["request"].manifest
        readiness = evaluate_requirement_readiness(
            state["requirement"],
            candidate,
            self.validator,
        )
        return {"readiness": readiness}

    def _classify_execution(self, state: DesignGraphState) -> JsonObject:
        candidate = state.get("candidate_manifest") or state["request"].manifest
        if candidate is None or not state["readiness"].ready_for_test:
            return {}
        return {"execution_plan": self.classifier.classify(candidate)}

    async def _compose_response(self, state: DesignGraphState) -> JsonObject:
        readiness = state["readiness"]
        questions = state.get("questions", [])
        planning = state.get("planning_result")
        candidate = state.get("candidate_manifest")
        change = (
            _change_summary(state["request"].manifest, candidate)
            if candidate is not None
            else []
        )
        recommendation = ""
        if planning is not None and planning.recommended is not None:
            recommendation = "推荐依据：" + "；".join(
                reason
                for item in planning.recommended.retrieval_explanations[:2]
                for reason in item.reasons[:1]
            )
        if questions:
            question_text = "\n".join(
                f"{index + 1}. {item.question}" for index, item in enumerate(questions)
            )
            prefix = (
                "我已经生成候选流程，并记录了你明确提供的信息。"
                if state.get("candidate_manifest") is not None
                else "我已经记录了当前需求。"
            )
            response = "\n".join(
                [
                    prefix,
                    f"本轮图变更：{'；'.join(change) or '尚未产生结构变更'}。",
                    recommendation or "推荐依据：当前仅使用通过硬约束过滤的能力。",
                    f"本轮最高优先级问题：{question_text}",
                ]
            )
        elif readiness.ready_for_release:
            response = "\n".join(
                [
                    "当前理解：需求和候选流程已满足发布级完整度。",
                    f"本轮图变更：{'；'.join(change) or '无'}。",
                    recommendation or "推荐依据：能力契约、策略和输出覆盖均已通过。",
                    "下一步：确认 Proposal 并进行沙箱测试。",
                ]
            )
        elif readiness.ready_for_test:
            response = "\n".join(
                [
                    "当前理解：候选流程已经可以沙箱测试。",
                    f"本轮图变更：{'；'.join(change) or '无'}。",
                    recommendation or "推荐依据：当前候选满足可测试数据契约。",
                    "下一步：补齐发布级约束或进入沙箱测试。",
                ]
            )
        else:
            response = "\n".join(
                [
                    "当前理解：需求信息已更新。",
                    f"本轮图变更：{'；'.join(change) or '尚未产生可测试图'}。",
                    recommendation or "推荐依据：仍需补齐必要约束。",
                    "下一步：补齐最高优先级问题后重新生成候选图。",
                ]
            )
        if candidate is not None:
            await _emit_planning_stage(
                state.get("observer"),
                stage="candidate_ready",
                status="waiting_user" if questions else "succeeded",
                summary=(
                    "候选流程已生成，等待补充一个关键业务决策。"
                    if questions
                    else "候选流程已生成，可预览、比较并确认应用。"
                ),
            )
        elif questions:
            await _emit_planning_stage(
                state.get("observer"),
                stage="requirement_understanding",
                status="waiting_user",
                summary="需求仍缺少关键决策，等待你的补充。",
            )
        return {"response": response}


def detect_clarification_questions(
    requirement: RequirementSpec,
) -> list[ClarificationQuestion]:
    goal = requirement.business_goal.lower()
    facts = requirement.confirmed_information
    questions: list[ClarificationQuestion] = []
    if (
        any(marker in goal for marker in ("风险", "risk", "高风险"))
        and "risk_threshold" not in facts
    ):
        questions.append(
            ClarificationQuestion(
                id="risk_threshold",
                question="高风险的判断阈值是多少？",
                category="business_rule",
                blocking_level="test",
                suggested_answers=["风险分数达到 80", "沿用能力默认阈值"],
            )
        )
    if any(marker in goal for marker in ("人工", "审批", "审核")) and not (
        requirement.approval_requirements or facts.get("approver")
    ):
        questions.append(
            ClarificationQuestion(
                id="approver",
                question="需要转人工或审批时，由哪个角色负责？",
                category="approval",
                blocking_level="release",
                suggested_answers=["业务主管", "法务审核员"],
            )
        )
    if "failure_strategy" not in facts:
        questions.append(
            ClarificationQuestion(
                id="failure_strategy",
                question="原子能力调用失败或超时时，应该重试、降级还是转人工？",
                category="failure",
                blocking_level="release",
                suggested_answers=["重试两次后转人工", "失败后生成待处理记录"],
            )
        )
    if any(marker in goal for marker in ("发送", "回复", "推送")) and "delivery_mode" not in facts:
        questions.append(
            ClarificationQuestion(
                id="delivery_mode",
                question="最终结果只生成草稿，还是需要自动发送到外部渠道？",
                category="integration",
                blocking_level="release",
                suggested_answers=["只生成草稿", "确认后发送"],
            )
        )
    for key in sorted(requirement.inferred_information):
        questions.append(
            ClarificationQuestion(
                id=f"confirm_{_safe_id(key)}",
                question=f"系统推断了“{key}”，是否确认该假设？",
                category="assumption",
                blocking_level="release",
            )
        )
    return questions


def _select_pending_decision(questions: list[ClarificationQuestion]) -> MissingDecision | None:
    """Choose one question by expected value, keeping business phrasing intact."""

    if not questions:
        return None
    category_scores = {
        "approval": (0.95, 0.80, 0.80, True),
        "integration": (0.90, 0.75, 0.70, True),
        "failure": (0.75, 0.70, 0.60, True),
        "business_rule": (0.80, 0.70, 0.55, False),
        "assumption": (0.65, 0.60, 0.45, True),
        "input": (0.65, 0.70, 0.35, False),
        "output": (0.80, 0.70, 0.45, False),
    }
    decisions: list[MissingDecision] = []
    for question in questions:
        impact, uncertainty, risk, blocking = category_scores[question.category]
        if question.blocking_level == "release":
            blocking = True
        decisions.append(
            MissingDecision(
                id=question.id,
                question=question.question,
                category=(
                    question.category
                    if question.category in {"business_rule", "approval", "failure", "integration"}
                    else "business_rule"
                ),
                graph_impact=impact,
                uncertainty=uncertainty,
                risk=risk,
                user_cost=0.25,
                blocking=blocking,
                suggested_answers=question.suggested_answers,
            )
        )
    return max(
        decisions,
        key=lambda item: (
            item.graph_impact * item.uncertainty * item.risk / item.user_cost,
            item.id,
        ),
    )


def evaluate_requirement_readiness(
    requirement: RequirementSpec,
    manifest: SolutionManifest | None,
    validator: AlgorithmManifestValidator,
) -> RequirementReadinessReport:
    draft_gaps: list[str] = []
    test_gaps: list[str] = []
    release_gaps: list[str] = []
    if not requirement.business_goal.strip() or _is_placeholder_goal(requirement.business_goal):
        draft_gaps.append("缺少明确的业务目标")
    if not requirement.input_schema.get("properties"):
        draft_gaps.append("缺少输入数据定义")
    if not requirement.output_schema.get("properties"):
        draft_gaps.append("缺少输出数据定义")
    if manifest is None:
        test_gaps.append("尚未生成候选 Manifest")
    else:
        try:
            validator.validate(
                manifest,
                level=ValidationLevel.TEST,
                required_outputs=_required_schema_fields(requirement.output_schema),
            )
        except ManifestValidationError as exc:
            test_gaps.extend(exc.errors)
    release_gaps.extend(requirement.blocking_questions)
    release_gaps.extend(requirement.missing_integrations)
    if requirement.inferred_information:
        release_gaps.append("仍有模型推断信息未被业务员确认")
    for question in detect_clarification_questions(requirement):
        if question.blocking_level == "release":
            release_gaps.append(question.question)
        elif question.blocking_level == "test":
            test_gaps.append(question.question)
    if manifest is not None and not test_gaps:
        try:
            validator.validate(
                manifest,
                level=ValidationLevel.RELEASE,
                required_outputs=_required_schema_fields(requirement.output_schema),
            )
        except ManifestValidationError as exc:
            release_gaps.extend(exc.errors)
    ready_for_draft = not draft_gaps
    ready_for_test = ready_for_draft and not test_gaps
    ready_for_release = ready_for_test and not release_gaps
    return RequirementReadinessReport(
        ready_for_draft=ready_for_draft,
        ready_for_test=ready_for_test,
        ready_for_release=ready_for_release,
        draft_gaps=_unique(draft_gaps),
        test_gaps=_unique(test_gaps),
        release_gaps=_unique(release_gaps),
    )


def _change_summary(
    previous: SolutionManifest | None,
    candidate: SolutionManifest,
) -> list[str]:
    if previous is None:
        return [
            f"首次生成 {len(candidate.nodes)} 个节点",
            f"创建 {len(candidate.edges)} 条连线",
        ]
    previous_nodes = {node.id for node in previous.nodes}
    candidate_nodes = {node.id for node in candidate.nodes}
    return [
        f"新增 {len(candidate_nodes - previous_nodes)} 个节点",
        f"删除 {len(previous_nodes - candidate_nodes)} 个节点",
        f"候选图包含 {len(candidate.edges)} 条连线",
    ]


def _require_edit_scope(
    manifest: SolutionManifest,
    affected_nodes: list[str],
    *,
    selected_node_ids: list[str],
    instruction: str,
) -> None:
    if not selected_node_ids or any(
        marker in instruction.lower() for marker in ("全局", "整个流程", "global", "whole workflow")
    ):
        return
    allowed = set(selected_node_ids)
    for edge in manifest.edges:
        if edge.source in allowed:
            allowed.add(edge.target)
        if edge.target in allowed:
            allowed.add(edge.source)
    existing = {node.id for node in manifest.nodes}
    outside = set(affected_nodes) & existing - allowed
    if outside:
        raise ValueError(f"edit exceeds selected-node scope: {sorted(outside)}")


def _message_answers(question: str, message: str) -> bool:
    pairs = {
        "阈值": ("%", "分", "以上", "超过"),
        "审批": ("审批", "审核", "主管", "法务"),
        "失败": ("失败", "重试", "降级", "转人工"),
        "发送": ("发送", "草稿", "推送", "邮件", "短信"),
    }
    return any(
        marker in question and any(answer in message for answer in answers)
        for marker, answers in pairs.items()
    )


def _is_placeholder_goal(goal: str) -> bool:
    return goal.strip().lower() in {"待补充", "pending", "new agent", "新建 agent"}


def _is_paper_requirement(requirement: RequirementSpec, message: str) -> bool:
    text = " ".join(
        [
            requirement.business_goal,
            message,
            *requirement.business_rules,
        ]
    ).lower()
    return any(marker in text for marker in ("paper", "论文", "文献", "paper_source"))


def _required_schema_fields(schema: JsonObject) -> frozenset[str]:
    required = schema.get("required", [])
    return frozenset(str(item) for item in required) if isinstance(required, list) else frozenset()


def _safe_id(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9_-]+", "_", value.lower()).strip("_")
    return normalized or "assumption"


def _unique(values: list[str]) -> list[str]:
    return list(dict.fromkeys(value for value in values if value))
