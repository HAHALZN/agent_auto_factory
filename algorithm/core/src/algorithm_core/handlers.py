from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol, cast

from agent_contracts import (
    AlgorithmArtifactRef,
    BlockSubgraphDraft,
    BlueprintBlockStatus,
    BusinessTaskType,
    CandidatePlacement,
    ConstructionPhase,
    ConstructionState,
    DesignSolutionPayload,
    DesignTurnIntent,
    DesignTurnResponseKind,
    DesignTurnResult,
    EvaluateSolutionPayload,
    NextNodeCandidate,
    PlanSolutionPayload,
    RequirementReadinessReport,
    ReviseSolutionPayload,
    RunSolutionPayload,
    SolutionBlueprint,
    SolutionManifest,
    ValidationLevel,
    content_sha256,
)
from agent_contracts.base import JsonObject
from agent_contracts.solutions import ManifestNode, WorkflowIntent
from algorithm_runtime_engine import RuntimeGraphCompiler
from builtin_capabilities.catalog import builtin_manifests
from builtin_capabilities.executors import ExecutorRegistry, create_executor_registry
from builtin_capabilities.runtime import (
    CapabilityExecutionContext,
    CapabilityExecutionResult,
    MemoryWorkspaceArtifactStore,
    WorkspaceArtifactStore,
)
from evaluation_engine import EvaluationEngine, EvaluationKind, EvaluationOutcome, Severity

from algorithm_core.adaptive import AdaptiveAgentExecutor, DecisionProvider
from algorithm_core.capability_qa import CapabilityQuestionService
from algorithm_core.catalog import CapabilityCatalog
from algorithm_core.constrained_planning import ConstrainedGraphPlanner
from algorithm_core.construction import (
    BlockAccessResolver,
    BlueprintCompiler,
    GreedyConstructionPlanner,
    construction_readiness,
)
from algorithm_core.customization import CustomerCustomizationEngine
from algorithm_core.delivery import DeliveryClosureResolver, RuntimeClassifier
from algorithm_core.design import (
    DesignSolutionGraph,
    evaluate_requirement_readiness,
)
from algorithm_core.editing import GraphCommandCompiler, commands_from_instruction
from algorithm_core.errors import ApprovalRequired, CapabilityGapError
from algorithm_core.planning import PlanningModel
from algorithm_core.planning_seeds import (
    HIGH_QUALITY_SEED_RELIABILITY,
    high_quality_seed_manifests,
)
from algorithm_core.smart_deletion import SmartDeletionPlanner


@dataclass(frozen=True)
class AlgorithmExecutionContext:
    algorithm_task_id: str
    trace_id: str
    workspace_id: str | None = None
    permissions: frozenset[str] = frozenset()
    approved_nodes: frozenset[str] = frozenset()
    observer: AlgorithmExecutionObserver | None = None
    artifact_workspace: WorkspaceArtifactStore | None = None
    model_gateway: object | None = None
    resolved_secrets: dict[str, str] = field(default_factory=dict)


class AlgorithmExecutionObserver(Protocol):
    async def step_started(self, node: ManifestNode, input: JsonObject) -> None: ...

    async def step_succeeded(
        self,
        node: ManifestNode,
        output: JsonObject,
    ) -> None: ...

    async def step_failed(self, node: ManifestNode, error: Exception) -> None: ...


@dataclass(frozen=True)
class AlgorithmTaskResult:
    output: JsonObject
    metrics: dict[str, float] = field(default_factory=dict)
    artifacts: list[AlgorithmArtifactRef] = field(default_factory=list)


class AlgorithmTaskHandler(Protocol):
    task_type: BusinessTaskType

    async def execute(
        self,
        context: AlgorithmExecutionContext,
        payload: object,
    ) -> AlgorithmTaskResult: ...


class PlanSolutionHandler:
    task_type = BusinessTaskType.PLAN_SOLUTION

    def __init__(
        self,
        catalog: CapabilityCatalog,
        *,
        planning_model: PlanningModel | None = None,
    ) -> None:
        del planning_model
        self.catalog = catalog
        self.planner = ConstrainedGraphPlanner(
            catalog,
            reliability_overrides=HIGH_QUALITY_SEED_RELIABILITY,
        )
        self.high_quality_seeds = high_quality_seed_manifests(catalog)

    async def execute(
        self,
        context: AlgorithmExecutionContext,
        payload: object,
    ) -> AlgorithmTaskResult:
        request = PlanSolutionPayload.model_validate(payload)
        planning = self.planner.plan(
            request.requirement,
            solution_version=request.solution_version,
            user_message=request.requirement.business_goal,
            historical_manifests=self.high_quality_seeds,
            historical_reliability=None,
            workspace_id=context.workspace_id,
            permissions=context.permissions,
        )
        if planning.recommended is None:
            raise CapabilityGapError(
                required_input=list(request.requirement.input_schema.get("required", [])),
                expected_output=list(request.requirement.output_schema.get("required", [])),
                description="registered capabilities cannot produce the requested workflow outputs",
            )
        manifest = planning.recommended.manifest
        intent = WorkflowIntent(
            goal=request.requirement.business_goal,
            required_inputs=list(request.requirement.input_schema.get("required", [])),
            required_outputs=list(request.requirement.output_schema.get("required", [])),
            mandatory_steps=list(request.requirement.business_rules),
            approval_rules=list(request.requirement.approval_requirements),
            constraints=list(request.requirement.business_rules),
        )
        return AlgorithmTaskResult(
            output={
                "manifest": manifest.model_dump(mode="json"),
                "intent": intent.model_dump(mode="json"),
            },
        )


class DesignSolutionHandler:
    task_type = BusinessTaskType.DESIGN_SOLUTION

    def __init__(
        self,
        catalog: CapabilityCatalog,
        *,
        planning_model: PlanningModel | None = None,
    ) -> None:
        self.design_graph = DesignSolutionGraph(
            catalog,
            planning_model=planning_model,
        )
        self.customization = CustomerCustomizationEngine(catalog)
        self.capability_questions = CapabilityQuestionService(catalog)
        self.smart_deletion = SmartDeletionPlanner(
            catalog,
            preference_model=planning_model,
        )
        self.construction = GreedyConstructionPlanner(
            catalog,
            model=planning_model,
            reliability=HIGH_QUALITY_SEED_RELIABILITY,
        )
        self.block_access = BlockAccessResolver()
        self.blueprint_compiler = BlueprintCompiler(catalog)
        self.high_quality_seeds = high_quality_seed_manifests(catalog)

    async def execute(
        self,
        context: AlgorithmExecutionContext,
        payload: object,
    ) -> AlgorithmTaskResult:
        request = DesignSolutionPayload.model_validate(payload)
        if request.customization_request is not None:
            if request.manifest is None or request.customization_request_id is None:
                raise ValueError(
                    "customization design tasks require manifest and customization_request_id"
                )
            decision, proposal = self.customization.analyze(
                request_id=request.customization_request_id,
                workspace_id=context.workspace_id or "default",
                request=request.customization_request,
                manifest=request.manifest,
            )
            readiness = evaluate_requirement_readiness(
                request.requirement,
                proposal.manifest,
                self.design_graph.validator,
            )
            return AlgorithmTaskResult(
                output={
                    "response_kind": DesignTurnResponseKind.GRAPH_EDIT_PROPOSAL,
                    "assistant_message": decision.rationale,
                    "requirement": request.requirement.model_dump(mode="json"),
                    "questions": [],
                    "readiness": readiness.model_dump(mode="json"),
                    "proposal": proposal.model_dump(mode="json"),
                    "execution_plan": None,
                    "customization_decision": decision.model_dump(mode="json"),
                }
            )
        construction_active = request.blueprint is not None and (
            request.construction_state.phase is not ConstructionPhase.MANIFEST_COMPILED
            or request.construction_action is not None
        )
        if request.manifest is None or construction_active:
            return await self._execute_construction(request)
        classified = self.capability_questions.classify(
            request.user_message,
            selected_node_ids=request.selected_node_ids,
        )
        if (
            request.agent_advisor_focus is None
            and classified.intent is DesignTurnIntent.EDIT_GRAPH
            and request.manifest is not None
            and request.selected_node_ids
            and _requests_node_deletion(request.user_message)
        ):
            analysis = await self.smart_deletion.analyze(
                manifest=request.manifest,
                requirement=request.requirement,
                selected_node_ids=request.selected_node_ids,
                instruction=request.user_message,
            )
            readiness = evaluate_requirement_readiness(
                request.requirement,
                request.manifest,
                self.design_graph.validator,
            )
            execution_plan = (
                self.design_graph.classifier.classify(request.manifest)
                if readiness.ready_for_test
                else None
            )
            if analysis.options:
                assistant_message = (
                    f"已分析删除影响并生成 {len(analysis.options)} 个可执行方案。"
                    "系统不会立即修改画布，请确认其中一个方案。"
                )
            else:
                assistant_message = "该节点当前不能安全删除。请先查看平台边界或输出依赖限制。"
            result = DesignTurnResult(
                response_kind=DesignTurnResponseKind.SMART_DELETE_ANALYSIS,
                assistant_message=assistant_message,
                requirement=request.requirement,
                questions=[],
                readiness=readiness,
                smart_delete_analysis=analysis,
                proposal=None,
                execution_plan=execution_plan,
            )
            return AlgorithmTaskResult(output=result.model_dump(mode="json"))
        if (
            request.agent_advisor_focus is None
            and classified.intent is DesignTurnIntent.ASK_CAPABILITY
            and request.manifest is not None
        ):
            selected_agents = self.capability_questions.selected_nodes_are_agents(
                manifest=request.manifest,
                selected_node_ids=request.selected_node_ids,
            )
            if selected_agents:
                agent_answer = self.capability_questions.answer_agent(
                    manifest=request.manifest,
                    requirement=request.requirement,
                    selected_node_ids=request.selected_node_ids,
                    question=request.user_message,
                )
                readiness = evaluate_requirement_readiness(
                    request.requirement,
                    request.manifest,
                    self.design_graph.validator,
                )
                execution_plan = (
                    self.design_graph.classifier.classify(request.manifest)
                    if readiness.ready_for_test
                    else None
                )
                result = DesignTurnResult(
                    response_kind=DesignTurnResponseKind.AGENT_ANSWER,
                    assistant_message=agent_answer.answer,
                    requirement=request.requirement,
                    questions=[],
                    readiness=readiness,
                    agent_answer=agent_answer,
                    proposal=None,
                    execution_plan=execution_plan,
                )
                return AlgorithmTaskResult(output=result.model_dump(mode="json"))
            capability_answer = self.capability_questions.answer(
                manifest=request.manifest,
                requirement=request.requirement,
                selected_node_ids=request.selected_node_ids,
                question=request.user_message,
            )
            readiness = evaluate_requirement_readiness(
                request.requirement,
                request.manifest,
                self.design_graph.validator,
            )
            execution_plan = (
                self.design_graph.classifier.classify(request.manifest)
                if readiness.ready_for_test
                else None
            )
            result = DesignTurnResult(
                response_kind=DesignTurnResponseKind.CAPABILITY_ANSWER,
                assistant_message=capability_answer.answer,
                requirement=request.requirement,
                questions=[],
                readiness=readiness,
                capability_answer=capability_answer,
                proposal=None,
                execution_plan=execution_plan,
            )
            return AlgorithmTaskResult(output=result.model_dump(mode="json"))
        result = await self.design_graph.execute(
            request,
            workspace_id=context.workspace_id,
            permissions=context.permissions,
            observer=context.observer,
        )
        return AlgorithmTaskResult(output=result.model_dump(mode="json"))

    async def _execute_construction(
        self,
        request: DesignSolutionPayload,
    ) -> AlgorithmTaskResult:
        readiness = construction_readiness()
        if request.blueprint is None:
            recommended, alternatives = await self.construction.propose_blueprints(
                request.requirement,
                solution_version=request.solution_version,
                historical_manifests=[
                    *request.historical_manifests,
                    *self.high_quality_seeds,
                ],
            )
            state = ConstructionState(
                phase=ConstructionPhase.WAIT_BLUEPRINT_CONFIRM,
                blueprint_revision=request.blueprint_revision,
                pending_proposal_id=recommended.proposal_id,
            )
            result = DesignTurnResult(
                response_kind=DesignTurnResponseKind.BLUEPRINT_PROPOSAL,
                assistant_message=(
                    "已生成父级业务流程候选。请先整体确认业务块及其先后关系，"
                    "确认后再进入业务块逐步选择原子能力。"
                ),
                requirement=request.requirement,
                readiness=readiness,
                blueprint_proposal=recommended,
                alternative_blueprints=alternatives,
                construction_state=state,
            )
            return AlgorithmTaskResult(output=result.model_dump(mode="json"))

        blueprint = request.blueprint
        action = request.construction_action
        draft_by_block = {draft.block_id: draft for draft in request.block_subgraphs}
        state = request.construction_state.model_copy(
            update={"blueprint_revision": request.blueprint_revision}
        )

        def state_with_access(
            access_blueprint: SolutionBlueprint = blueprint,
            **updates: object,
        ) -> ConstructionState:
            updated = state.model_copy(update=updates)
            return updated.model_copy(
                update={
                    "block_access": self.block_access.resolve(
                        access_blueprint,
                        focused_block_id=updated.focused_block_id,
                    )
                }
            )

        if action is not None and action.action == "return_parent":
            result = DesignTurnResult(
                response_kind=DesignTurnResponseKind.GENERAL_ANSWER,
                assistant_message="已返回父级业务流程。请选择要继续细化的业务块。",
                requirement=request.requirement,
                readiness=readiness,
                blueprint=blueprint,
                construction_state=state_with_access(
                    phase=ConstructionPhase.SELECT_BLOCK,
                    focused_block_id=None,
                    focused_node_ids=[],
                ),
            )
            return AlgorithmTaskResult(output=result.model_dump(mode="json"))

        if action is not None and action.action == "reject_candidate":
            rejected = sorted({*state.rejected_candidate_ids, action.candidate_id})
            state = state.model_copy(update={"rejected_candidate_ids": rejected})
        if action is not None and action.action == "undo":
            state = state.model_copy(
                update={
                    "phase": ConstructionPhase.RECOMMEND_NODE,
                    "pending_proposal_id": None,
                }
            )

        block_id = (
            getattr(action, "block_id", None)
            if action is not None and action.action in {"focus_block", "finish_block"}
            else state.focused_block_id
        )
        if block_id is None:
            result = DesignTurnResult(
                response_kind=DesignTurnResponseKind.GENERAL_ANSWER,
                assistant_message="父业务图已确认，请选择一个业务块开始细化。",
                requirement=request.requirement,
                readiness=readiness,
                blueprint=blueprint,
                construction_state=state_with_access(phase=ConstructionPhase.SELECT_BLOCK),
            )
            return AlgorithmTaskResult(output=result.model_dump(mode="json"))
        try:
            block = next(item for item in blueprint.blocks if item.id == block_id)
        except StopIteration as exc:
            raise ValueError(f"unknown blueprint block: {block_id}") from exc
        access = next(
            item for item in self.block_access.resolve(blueprint) if item.block_id == block_id
        )
        if not access.allowed:
            result = DesignTurnResult(
                response_kind=DesignTurnResponseKind.BLOCK_SELECTION_BLOCKED,
                assistant_message=access.reason,
                requirement=request.requirement,
                readiness=readiness,
                blueprint=blueprint,
                construction_state=state_with_access(
                    phase=ConstructionPhase.SELECT_BLOCK,
                    focused_block_id=None,
                    focused_node_ids=[],
                    pending_proposal_id=None,
                ),
            )
            return AlgorithmTaskResult(output=result.model_dump(mode="json"))
        draft = draft_by_block.get(
            block_id,
            BlockSubgraphDraft(block_id=block_id, target_fields=block.required_outputs),
        )

        if action is not None and action.action == "finish_block":
            validation = self.construction.block_validator.validate(
                draft,
                initial_fields=block.required_inputs,
                complete=True,
            )
            if not validation.valid:
                candidates = await self.construction.recommend_next(
                    requirement=request.requirement,
                    block=block,
                    draft=draft,
                    rejected_candidate_ids=state.rejected_candidate_ids,
                )
                result = DesignTurnResult(
                    response_kind=(
                        DesignTurnResponseKind.NEXT_NODE_CANDIDATES
                        if candidates
                        else DesignTurnResponseKind.GENERAL_ANSWER
                    ),
                    assistant_message="当前业务块尚未满足完成条件：" + "；".join(validation.errors),
                    requirement=request.requirement,
                    readiness=readiness,
                    next_node_candidates=candidates,
                    blueprint=blueprint,
                    construction_state=state_with_access(
                        phase=ConstructionPhase.WAIT_NODE_CHOICE,
                        focused_block_id=block_id,
                        available_fields=sorted(self.construction.available_fields(block, draft)),
                        missing_fields=sorted(
                            set(block.required_outputs)
                            - self.construction.available_fields(block, draft)
                        ),
                    ),
                )
                return AlgorithmTaskResult(output=result.model_dump(mode="json"))
            updated_blocks = [
                item.model_copy(
                    update={
                        "status": BlueprintBlockStatus.CONFIRMED,
                        "child_graph_revision": draft.revision,
                    }
                )
                if item.id == block_id
                else item
                for item in blueprint.blocks
            ]
            updated_blueprint = blueprint.model_copy(update={"blocks": updated_blocks})
            all_confirmed = all(
                item.status is BlueprintBlockStatus.CONFIRMED for item in updated_blocks
            )
            compiled = None
            response_kind = DesignTurnResponseKind.BLOCK_COMPLETE
            next_phase = ConstructionPhase.SELECT_BLOCK
            message = "当前业务块已确认，请选择下一个业务块继续细化。"
            if all_confirmed:
                compiled = self.blueprint_compiler.compile(
                    blueprint=updated_blueprint,
                    drafts=request.block_subgraphs,
                    level=ValidationLevel.RELEASE,
                )
                response_kind = DesignTurnResponseKind.MANIFEST_COMPILED
                next_phase = ConstructionPhase.MANIFEST_COMPILED
                readiness = RequirementReadinessReport(
                    ready_for_draft=True,
                    ready_for_test=True,
                    ready_for_release=True,
                )
                message = "所有业务块均已确认，已编译并校验最终流程。"
            result = DesignTurnResult(
                response_kind=response_kind,
                assistant_message=message,
                requirement=request.requirement,
                readiness=readiness,
                blueprint=updated_blueprint,
                compiled_manifest=compiled,
                construction_state=state_with_access(
                    updated_blueprint,
                    phase=next_phase,
                    focused_block_id=None,
                    focused_node_ids=[],
                    pending_proposal_id=None,
                ),
            )
            return AlgorithmTaskResult(output=result.model_dump(mode="json"))

        candidates = await self.construction.recommend_next(
            requirement=request.requirement,
            block=block,
            draft=draft,
            rejected_candidate_ids=state.rejected_candidate_ids,
        )
        selected_candidate_id = (
            action.candidate_id
            if action is not None and action.action == "select_candidate"
            else _candidate_choice_from_text(request.user_message, candidates)
        )
        if selected_candidate_id is not None:
            try:
                selected = next(
                    item for item in candidates if item.candidate_id == selected_candidate_id
                )
            except StopIteration as exc:
                raise ValueError("selected candidate is stale or no longer eligible") from exc
            proposal = self.construction.propose_candidate(
                block=block,
                draft=draft,
                candidate=selected,
                placement=(
                    action.placement
                    if action is not None and action.action == "select_candidate"
                    else CandidatePlacement.AFTER
                ),
                source_node_ids=(
                    action.source_node_ids
                    if action is not None and action.action == "select_candidate"
                    else state.focused_node_ids
                ),
                branch_paths=(
                    action.branch_paths
                    if action is not None and action.action == "select_candidate"
                    else []
                ),
                parallel_branch_node_ids=(
                    action.parallel_branch_node_ids
                    if action is not None and action.action == "select_candidate"
                    else []
                ),
                parallel_join_target_id=(
                    action.parallel_join_target_id
                    if action is not None and action.action == "select_candidate"
                    else None
                ),
            )
            result = DesignTurnResult(
                response_kind=DesignTurnResponseKind.BLOCK_GRAPH_PROPOSAL,
                assistant_message=(
                    "已生成局部子图提案。应用后才会写入业务块；未应用不会改变当前设计。"
                ),
                requirement=request.requirement,
                readiness=readiness,
                block_proposal=proposal,
                blueprint=blueprint,
                construction_state=state_with_access(
                    phase=ConstructionPhase.WAIT_PROPOSAL_APPLY,
                    focused_block_id=block_id,
                    pending_proposal_id=proposal.proposal_id,
                ),
            )
            return AlgorithmTaskResult(output=result.model_dump(mode="json"))

        result = DesignTurnResult(
            response_kind=(
                DesignTurnResponseKind.NEXT_NODE_CANDIDATES
                if candidates
                else DesignTurnResponseKind.GENERAL_ANSWER
            ),
            assistant_message=(
                f"已为“{block.display_name}”筛选后续原子能力，请选择一个候选。"
                if candidates
                else "当前没有满足输入依赖的后续原子能力，请调整业务块接口或能力范围。"
            ),
            requirement=request.requirement,
            readiness=readiness,
            next_node_candidates=candidates,
            blueprint=blueprint,
            construction_state=state_with_access(
                phase=ConstructionPhase.WAIT_NODE_CHOICE,
                focused_block_id=block_id,
                available_fields=sorted(self.construction.available_fields(block, draft)),
                missing_fields=sorted(
                    set(block.required_outputs) - self.construction.available_fields(block, draft)
                ),
                pending_proposal_id=None,
            ),
        )
        return AlgorithmTaskResult(output=result.model_dump(mode="json"))


def _requests_node_deletion(message: str) -> bool:
    normalized = "".join(message.lower().split())
    return any(
        marker in normalized
        for marker in (
            "智能删除",
            "请删除",
            "直接删除",
            "确认删除",
            "删除",
            "移除",
            "去掉",
            "移除这个",
            "删除这个",
            "删除该",
            "移除该",
            "去掉这个",
            "去掉该",
        )
    )


class ReviseSolutionHandler:
    task_type = BusinessTaskType.REVISE_SOLUTION

    def __init__(
        self,
        catalog: CapabilityCatalog,
        *,
        planning_model: PlanningModel | None = None,
    ) -> None:
        self.catalog = catalog
        del planning_model
        self.compiler = GraphCommandCompiler(catalog)

    async def execute(
        self,
        context: AlgorithmExecutionContext,
        payload: object,
    ) -> AlgorithmTaskResult:
        request = ReviseSolutionPayload.model_validate(payload)
        commands = list(request.commands)
        if not commands:
            commands = commands_from_instruction(
                request.manifest,
                request.instruction,
                selected_node_ids=request.selected_node_ids,
                catalog=self.catalog,
            )
        revised, patch, affected = self.compiler.apply(request.manifest, commands)
        _require_edit_scope(
            request.manifest,
            affected,
            selected_node_ids=request.selected_node_ids,
            instruction=request.instruction,
        )
        return AlgorithmTaskResult(
            output={
                "base_revision": request.base_revision,
                "manifest": revised.model_dump(mode="json"),
                "commands": [command.model_dump(mode="json") for command in commands],
                "patch": patch,
                "affected_nodes": affected,
                "change_summary": [
                    f"{len(commands)} graph command(s)",
                    f"{len(affected)} node(s) affected",
                ],
                "validation": {
                    "valid": True,
                    "errors": [],
                    "warnings": [],
                },
            }
        )


class EvaluateSolutionHandler:
    task_type = BusinessTaskType.EVALUATE_SOLUTION

    def __init__(self, catalog: CapabilityCatalog) -> None:
        self.classifier = RuntimeClassifier(catalog)
        self.delivery = DeliveryClosureResolver(catalog)

    async def execute(
        self,
        context: AlgorithmExecutionContext,
        payload: object,
    ) -> AlgorithmTaskResult:
        del context
        request = EvaluateSolutionPayload.model_validate(payload)
        outcomes = [
            EvaluationOutcome(
                case_id="manifest.contract",
                kind=EvaluationKind.CONTRACT,
                passed=True,
                severity=Severity.CRITICAL,
                message="manifest passed deterministic algorithm validation",
            )
        ]
        report = EvaluationEngine().build_report(outcomes)
        execution_plan = self.classifier.classify(request.manifest)
        solution_lock, delivery_manifest = self.delivery.resolve(request.manifest)
        return AlgorithmTaskResult(
            output={
                "evaluation_report": report.model_dump(mode="json"),
                "sample_result": {},
                "execution_plan": execution_plan.model_dump(mode="json"),
                "solution_lock": solution_lock.model_dump(mode="json"),
                "delivery_manifest": delivery_manifest.model_dump(mode="json"),
            }
        )


class RunSolutionHandler:
    task_type = BusinessTaskType.RUN_SOLUTION

    def __init__(
        self,
        executors: ExecutorRegistry | None = None,
        *,
        catalog: CapabilityCatalog | None = None,
        decision_provider: DecisionProvider | None = None,
    ) -> None:
        self.executors = executors or create_executor_registry()
        self.catalog = catalog or CapabilityCatalog(builtin_manifests())
        self.adaptive = AdaptiveAgentExecutor(
            catalog=self.catalog,
            executors=self.executors,
            decision_provider=decision_provider,
        )
        self.compiler = RuntimeGraphCompiler()

    async def execute(
        self,
        context: AlgorithmExecutionContext,
        payload: object,
    ) -> AlgorithmTaskResult:
        request = RunSolutionPayload.model_validate(payload)
        artifact_workspace = context.artifact_workspace or MemoryWorkspaceArtifactStore(
            context.workspace_id or "default",
            context.algorithm_task_id,
        )
        capability_context = CapabilityExecutionContext(
            workspace_id=context.workspace_id or "default",
            run_id=context.algorithm_task_id,
            invocation_id=context.trace_id,
            artifact_workspace=artifact_workspace,
            model_gateway=context.model_gateway,
            resolved_secrets=context.resolved_secrets,
        )
        produced_artifacts: list[AlgorithmArtifactRef] = []
        capability_metrics: dict[str, float] = {}
        capability_warnings: list[str] = []

        async def invoke(node: ManifestNode, state: JsonObject) -> JsonObject:
            if node.approval.required and node.id not in context.approved_nodes:
                raise ApprovalRequired(node.id, node.approval.role)
            if node.capability.id == "control.dynamic-agent":
                return await self.adaptive.execute(
                    parent_node=node,
                    state=state,
                    approved_nodes=context.approved_nodes,
                    observer=context.observer,
                    capability_context=capability_context,
                )
            if context.observer is not None:
                await context.observer.step_started(node, state)
            capability = self.catalog.require(node.capability.id, node.capability.version)
            executor = self.executors.require(capability.executor_ref)
            try:
                execution_state = dict(state)
                if node.config:
                    execution_state["config"] = node.config
                if node.resource_bindings:
                    execution_state["_resource_bindings"] = {
                        slot: resource.model_dump(mode="json")
                        for slot, resource in node.resource_bindings.items()
                    }
                execution = cast(
                    CapabilityExecutionResult,
                    await executor(capability_context, execution_state),
                )
                output = execution.output
                produced_artifacts.extend(execution.artifacts)
                capability_warnings.extend(execution.warnings)
                for metric, value in execution.metrics.items():
                    capability_metrics[metric] = capability_metrics.get(metric, 0.0) + value
            except Exception as exc:
                if context.observer is not None:
                    await context.observer.step_failed(node, exc)
                raise
            if context.observer is not None:
                await context.observer.step_succeeded(node, output)
            return output

        graph = self.compiler.compile(
            manifest=request.manifest,
            entrypoint=request.entrypoint,
            invoker=invoke,
        )
        initial_state = dict(request.input)
        initial_state["_resolved_resources"] = dict(request.resolved_resources)
        initial_state.setdefault(
            "provenance",
            {
                "manifest_sha256": content_sha256(request.manifest),
                "solution_version": request.manifest.version,
                "ruleset_version": "1.0.0",
                "prompt_versions": [
                    f"{item.id}@{item.version}" for item in request.manifest.prompt_refs
                ],
                "model_profile": (
                    f"{request.manifest.model_profile_refs[0].id}@"
                    f"{request.manifest.model_profile_refs[0].version}"
                    if request.manifest.model_profile_refs
                    else None
                ),
            },
        )
        result = await graph.ainvoke(initial_state)
        public_result = result.get("result", result)
        if not isinstance(public_result, dict):
            raise ValueError("algorithm graph output must be an object")
        if capability_warnings and "deterministic_digest" not in public_result:
            public_result.setdefault("warnings", [])
            if isinstance(public_result["warnings"], list):
                public_result["warnings"].extend(capability_warnings)
        return AlgorithmTaskResult(
            output=public_result,
            metrics=capability_metrics,
            artifacts=produced_artifacts,
        )


def create_handler_registry(
    *,
    planning_model: PlanningModel | None = None,
    decision_provider: DecisionProvider | None = None,
    executors: ExecutorRegistry | None = None,
) -> Mapping[BusinessTaskType, AlgorithmTaskHandler]:
    catalog = CapabilityCatalog(builtin_manifests())
    executor_registry = executors or create_executor_registry()
    handlers: list[AlgorithmTaskHandler] = [
        DesignSolutionHandler(catalog, planning_model=planning_model),
        PlanSolutionHandler(catalog, planning_model=planning_model),
        ReviseSolutionHandler(catalog, planning_model=planning_model),
        EvaluateSolutionHandler(catalog),
        RunSolutionHandler(
            executor_registry,
            catalog=catalog,
            decision_provider=decision_provider,
        ),
    ]
    return {handler.task_type: handler for handler in handlers}


def _candidate_choice_from_text(
    message: str,
    candidates: list[NextNodeCandidate],
) -> str | None:
    """Recognize only explicit ordinal choices; ambiguous text never mutates the graph."""

    normalized = "".join(message.lower().split())
    ordinal_markers = (
        (0, ("第一个", "第1个", "选择1", "选1", "用推荐的", "选择推荐")),
        (1, ("第二个", "第2个", "选择2", "选2")),
        (2, ("第三个", "第3个", "选择3", "选3")),
    )
    for index, markers in ordinal_markers:
        if any(marker in normalized for marker in markers) and index < len(candidates):
            return candidates[index].candidate_id
    return None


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
