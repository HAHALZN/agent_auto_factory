from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field

from agent_contracts import (
    AgentPlanItem,
    AgentPlanReview,
    BusinessStageSpec,
    CapabilitySpec,
    FieldDisplay,
    PendingDecision,
    PendingDecisionOption,
    PlanItemStatus,
    RequirementBinding,
    RequirementContextRevision,
    RiskDecision,
    SkillSpec,
    StageAcceptancePolicy,
    StageExecutionMode,
    StageExecutionPolicy,
    WorkflowControl,
    WorkflowDraft,
    WorkflowEdge,
    WorkflowEntrypoint,
    WorkflowGraph,
    WorkflowGraphV3,
    WorkflowNode,
    WorkflowNodeKind,
    WorkflowTemplateSpec,
)
from agent_contracts.base import JsonObject
from packaging.specifiers import SpecifierSet
from packaging.version import Version
from workflow_core import GraphValidator

from algorithm_core.stage_planning import StageFirstPlanner, StageGraphCompiler
from algorithm_core.v2_catalog import CapabilityCatalogSearch
from algorithm_core.v2_field_display import field_display, input_role, output_role
from algorithm_core.v2_presenter import PlanPresenter
from algorithm_core.v2_risk import RiskEvaluator

_AUTO_RELIABILITY_THRESHOLD = 0.9


@dataclass(frozen=True)
class GoalNode:
    id: str
    description: str
    depends_on: tuple[str, ...] = ()
    required_outputs: frozenset[str] = frozenset()


@dataclass(frozen=True)
class GoalDAG:
    description: str
    required_outputs: frozenset[str]
    nodes: tuple[GoalNode, ...]


class GoalCompiler:
    """Compile reusable requirement facts into a runtime-independent goal DAG."""

    def compile(self, context: RequirementContextRevision) -> GoalDAG:
        active = context.active_facts()
        goal_fact = active.get("goal.business_outcome")
        description = str(goal_fact.value) if goal_fact is not None else ""
        outputs: set[str] = set()
        fields_fact = active.get("output.fields")
        if fields_fact is not None and isinstance(fields_fact.value, list):
            outputs.update(str(item) for item in fields_fact.value if str(item))
        outputs.update(
            key.split(".", 1)[1]
            for key in active
            if key.startswith("output.") and key != "output.fields"
        )
        raw_steps = active.get("goal.steps")
        nodes = self._compile_steps(
            raw_steps.value if raw_steps is not None else None,
            description=description,
            final_outputs=frozenset(outputs),
        )
        self._validate_dependencies(nodes)
        return GoalDAG(
            description=description,
            required_outputs=frozenset(outputs),
            nodes=nodes,
        )

    @staticmethod
    def _compile_steps(
        value: object,
        *,
        description: str,
        final_outputs: frozenset[str],
    ) -> tuple[GoalNode, ...]:
        if not isinstance(value, list) or not value:
            return (
                (
                    GoalNode(
                        id="goal_1",
                        description=description,
                        required_outputs=final_outputs,
                    ),
                )
                if description
                else ()
            )
        if all(not isinstance(item, dict) for item in value):
            descriptions = [str(item).strip() for item in value if str(item).strip()]
            return tuple(
                GoalNode(
                    id=f"goal_{index}",
                    description=step,
                    depends_on=(f"goal_{index - 1}",) if index > 1 else (),
                    required_outputs=(final_outputs if index == len(descriptions) else frozenset()),
                )
                for index, step in enumerate(descriptions, start=1)
            )

        raw_ids: list[str] = []
        normalized_ids: dict[str, str] = {}
        for index, item in enumerate(value, start=1):
            raw_id = (
                str(item.get("id") or f"goal_{index}")
                if isinstance(item, dict)
                else f"goal_{index}"
            )
            node_id = _unique_goal_id(
                _slug(raw_id) or f"goal_{index}",
                set(normalized_ids.values()),
            )
            raw_ids.append(raw_id)
            normalized_ids[raw_id] = node_id
        nodes: list[GoalNode] = []
        for index, item in enumerate(value, start=1):
            if not isinstance(item, dict):
                item = {"description": str(item)}
            node_id = normalized_ids[raw_ids[index - 1]]
            raw_dependencies = item.get("depends_on") or []
            if not isinstance(raw_dependencies, list):
                raise ValueError(f"goal step {raw_ids[index - 1]} depends_on must be a list")
            dependencies = tuple(
                normalized_ids.get(str(dependency), str(dependency))
                for dependency in raw_dependencies
            )
            raw_outputs = item.get("required_outputs") or []
            if not isinstance(raw_outputs, list):
                raise ValueError(f"goal step {raw_ids[index - 1]} required_outputs must be a list")
            required_outputs = frozenset(str(field) for field in raw_outputs if str(field))
            if not required_outputs and index == len(value):
                required_outputs = final_outputs
            nodes.append(
                GoalNode(
                    id=node_id,
                    description=str(item.get("description") or raw_ids[index - 1]).strip(),
                    depends_on=dependencies,
                    required_outputs=required_outputs,
                )
            )
        return tuple(nodes)

    @staticmethod
    def _validate_dependencies(nodes: tuple[GoalNode, ...]) -> None:
        node_ids = {node.id for node in nodes}
        unknown = sorted(
            dependency
            for node in nodes
            for dependency in node.depends_on
            if dependency not in node_ids
        )
        if unknown:
            raise ValueError(f"goal DAG contains unknown dependencies: {', '.join(unknown)}")
        remaining = {node.id: set(node.depends_on) for node in nodes}
        while remaining:
            ready = {node_id for node_id, dependencies in remaining.items() if not dependencies}
            if not ready:
                raise ValueError("goal DAG contains a cycle")
            remaining = {
                node_id: dependencies - ready
                for node_id, dependencies in remaining.items()
                if node_id not in ready
            }


@dataclass(frozen=True)
class RetrievedCandidate:
    capability: CapabilitySpec
    score: float
    risk: RiskDecision
    reasons: tuple[str, ...]
    node_kind: WorkflowNodeKind = WorkflowNodeKind.CAPABILITY


class CandidateRetriever:
    def __init__(
        self,
        catalog: CapabilityCatalogSearch,
        risk_evaluator: RiskEvaluator | None = None,
        *,
        runtime_version: str = "2.0.0",
    ) -> None:
        self.catalog = catalog
        self.risk_evaluator = risk_evaluator or RiskEvaluator()
        self.runtime_version = runtime_version

    async def retrieve(
        self,
        *,
        goal: GoalDAG,
        context: RequirementContextRevision,
        workspace_id: str,
        permissions: frozenset[str],
        limit: int = 30,
    ) -> list[RetrievedCandidate]:
        query_terms = _terms(_context_document(context)) | {
            term for node in goal.nodes for term in _terms(node.description)
        }
        results: list[RetrievedCandidate] = []
        active = context.active_facts()
        source_candidates = [
            *(
                (item, _infer_node_kind(item))
                for item in await self.catalog.search(
                    workspace_id=workspace_id,
                    query=_context_document(context),
                    limit=max(limit * 10, 100),
                )
            ),
            *(
                (_skill_as_capability(item), WorkflowNodeKind.SKILL)
                for item in await self.catalog.search_skills(
                    workspace_id=workspace_id,
                    query=_context_document(context),
                    limit=max(limit * 5, 50),
                )
            ),
        ]
        quality_scores = await self.catalog.quality_scores(
            workspace_id=workspace_id,
            subject_ids=[item.id for item, _ in source_candidates],
            scenario_id=(
                str(active["scenario.id"].value)
                if active.get("scenario.id") is not None
                else "global"
            ),
        )
        for capability, node_kind in source_candidates:
            if capability.status not in {"verified", "stable"}:
                continue
            if capability.workspace_id and capability.workspace_id != workspace_id:
                continue
            if Version(self.runtime_version) not in SpecifierSet(">=2.0.0,<3.0.0"):
                continue
            if _violates_hard_constraints(capability, active):
                continue
            if not capability.provides:
                # Selectable nodes must advance the graph dataflow. Internal
                # control strategies and incomplete zero-output manifests are
                # never valid automatic planning candidates.
                continue
            risk = self.risk_evaluator.evaluate(
                capability,
                context=context,
                permissions=permissions,
            )
            if risk.decision == "forbidden":
                continue
            document = " ".join(
                [
                    capability.id,
                    *capability.planning.domains,
                    *capability.planning.intents,
                    *capability.provides,
                ]
            )
            lexical = max(
                (
                    _semantic_overlap(_terms(node.description), _terms(document))
                    for node in goal.nodes
                ),
                default=_jaccard(query_terms, _terms(document)),
            )
            coverage = _coverage(goal.required_outputs, set(capability.provides))
            requirement_coverage = 1 - (
                len(risk.required_fact_keys) / max(len(capability.planning.requirement_contract), 1)
            )
            latency_penalty = min(capability.risk.estimated_latency_seconds / 300, 1)
            cost_penalty = min(capability.risk.estimated_cost / 10, 1)
            score = (
                0.40 * lexical
                + 0.30 * coverage
                + 0.15 * requirement_coverage
                + 0.10
                * quality_scores.get(
                    capability.id,
                    capability.risk.reliability,
                )
                - 0.15 * risk.score
                - 0.05 * latency_penalty
                - 0.05 * cost_penalty
            )
            reasons: list[str] = []
            if lexical:
                reasons.append("能力业务语义与当前目标匹配")
            if coverage:
                reasons.append("能力可以产生目标输出")
            if not risk.required_fact_keys:
                reasons.append("能力所需需求事实已经具备")
            if score > 0 or not query_terms:
                results.append(
                    RetrievedCandidate(
                        capability,
                        score,
                        risk,
                        tuple(reasons),
                        node_kind=node_kind,
                    )
                )
        deduplicated: dict[tuple[WorkflowNodeKind, str, str], RetrievedCandidate] = {}
        for item in results:
            key = (item.node_kind, item.capability.id, item.capability.version)
            existing = deduplicated.get(key)
            if existing is None or item.score > existing.score:
                deduplicated[key] = item
        ordered = sorted(
            deduplicated.values(),
            key=lambda item: (-item.score, item.capability.id, item.capability.version),
        )
        return ordered[:limit]


@dataclass
class _BeamState:
    selected: list[RetrievedCandidate] = field(default_factory=list)
    available: set[str] = field(default_factory=set)
    score: float = 0.0
    cost: float = 0.0
    latency_seconds: float = 0.0

    @property
    def key(self) -> tuple[tuple[str, str, str], ...]:
        return tuple(
            sorted(
                (
                    item.node_kind.value,
                    item.capability.id,
                    item.capability.version,
                )
                for item in self.selected
            )
        )

    def contains(self, candidate: RetrievedCandidate) -> bool:
        identity = (
            candidate.node_kind.value,
            candidate.capability.id,
            candidate.capability.version,
        )
        return identity in self.key


class BeamSearchPlanner:
    def __init__(self, *, beam_width: int = 20, max_nodes: int = 12) -> None:
        self.beam_width = beam_width
        self.max_nodes = max_nodes

    def search(
        self,
        *,
        goal: GoalDAG,
        candidates: list[RetrievedCandidate],
        initial_fields: set[str],
        max_cost: float | None = None,
        max_latency_seconds: float | None = None,
    ) -> list[RetrievedCandidate]:
        beam = [_BeamState(available=set(initial_fields))]
        completed: list[_BeamState] = []
        target = set(goal.required_outputs)
        for _ in range(self.max_nodes):
            next_states: list[_BeamState] = []
            for state in beam:
                if target and target.issubset(state.available):
                    completed.append(state)
                    continue
                for candidate in candidates:
                    capability = candidate.capability
                    if state.contains(candidate):
                        continue
                    if not set(capability.requires).issubset(state.available):
                        continue
                    next_cost = state.cost + capability.risk.estimated_cost
                    next_latency = state.latency_seconds + capability.risk.estimated_latency_seconds
                    if max_cost is not None and next_cost > max_cost:
                        continue
                    if max_latency_seconds is not None and next_latency > max_latency_seconds:
                        continue
                    new_fields = set(capability.provides) - state.available
                    if not new_fields:
                        continue
                    coverage_gain = len(new_fields & target) / max(len(target), 1)
                    next_states.append(
                        _BeamState(
                            selected=[*state.selected, candidate],
                            available=state.available | set(capability.provides),
                            score=state.score + candidate.score + coverage_gain,
                            cost=next_cost,
                            latency_seconds=next_latency,
                        )
                    )
            if not next_states:
                break
            deduplicated: dict[tuple[tuple[str, str, str], ...], _BeamState] = {}
            for state in next_states:
                current = deduplicated.get(state.key)
                if current is None or state.score > current.score:
                    deduplicated[state.key] = state
            beam = sorted(
                deduplicated.values(),
                key=lambda state: (-state.score, state.key),
            )[: self.beam_width]
            if not target and beam and len(beam[0].selected) >= min(4, len(candidates)):
                completed.extend(beam)
                break
        pool = completed or beam
        if not pool:
            return []
        best = max(
            pool,
            key=lambda state: (
                target.issubset(state.available),
                state.score,
                tuple(reversed(state.key)),
            ),
        )
        if target and not target.issubset(best.available):
            return []
        return best.selected


class GraphPlanner:
    """The sole V2 topology authority."""

    def __init__(
        self,
        catalog: CapabilityCatalogSearch,
        *,
        beam_width: int = 20,
    ) -> None:
        self.goal_compiler = GoalCompiler()
        self.retriever = CandidateRetriever(catalog)
        self.search = BeamSearchPlanner(beam_width=beam_width)
        self.validator = GraphValidator()
        self.presenter = PlanPresenter()

    async def preview(
        self,
        *,
        workspace_id: str,
        context: RequirementContextRevision,
        permissions: frozenset[str],
    ) -> AgentPlanReview:
        goal = self.goal_compiler.compile(context)
        # V4 topology is Stage-first. Provider availability, derived values and
        # stage outputs must never be promoted to author-facing entry inputs.
        if goal.description:
            proposals = StageFirstPlanner().propose(context)
            return AgentPlanReview(
                revision=context.revision,
                title=goal.description[:300],
                objective=goal.description,
                summary=(
                    "按业务步骤生成 Hybrid BusinessStage；自动能力不足时在运行期转受约束 "
                    "Agent 或人工。"
                ),
                items=[
                    AgentPlanItem(
                        id=proposal.business_key,
                        order=index,
                        title=proposal.name,
                        description=proposal.objective,
                        status=PlanItemStatus.READY,
                        required_inputs=proposal.input_fields,
                        expected_outputs=proposal.output_fields,
                        depends_on=proposal.depends_on,
                    )
                    for index, proposal in enumerate(proposals, start=1)
                ],
                assumptions=["Provider 缺失不会阻塞建图，运行时自动进入 Agent 或人工兜底。"],
                confirmable=True,
            )
        active = context.active_facts()
        candidates = await self.retriever.retrieve(
            goal=goal,
            context=context,
            workspace_id=workspace_id,
            permissions=permissions,
            limit=30,
        )
        candidates = await self._expand_dependency_candidates(
            goal=goal,
            context=context,
            workspace_id=workspace_id,
            permissions=permissions,
            candidates=candidates,
        )
        explicit_fields = {key.split(".", 1)[1] for key in active if key.startswith("input.")}
        initial_fields = explicit_fields | _inferred_entry_fields(goal, candidates)
        selected = self.search.search(
            goal=goal,
            candidates=candidates,
            initial_fields=initial_fields,
            max_cost=_numeric_fact(active, "budget.max_cost"),
            max_latency_seconds=_numeric_fact(active, "runtime.max_latency_seconds"),
        )
        # Candidate-specific approvals are requested only after the user confirms
        # the plan and the capability has entered the actual Draft.
        pending = (
            None
            if selected
            else _planning_pending_decision(
                goal=goal,
                candidates=candidates,
                initial_fields=initial_fields,
            )
        )
        return self.presenter.present(
            goal=goal,
            revision=context.revision,
            candidates=candidates,
            selected=selected,
            active=active,
            pending_decision=pending,
        )

    async def plan(
        self,
        *,
        session_id: str,
        workspace_id: str,
        context: RequirementContextRevision,
        permissions: frozenset[str],
    ) -> WorkflowDraft:
        goal = self.goal_compiler.compile(context)
        if not goal.description:
            raise ValueError("goal.business_outcome is required before graph planning")
        # V4 topology is derived exclusively from user-described business steps.
        # Catalog search is deliberately deferred to runtime provider resolution.
        proposals = StageFirstPlanner().propose(context)
        graph_v4 = StageGraphCompiler().compile(
            graph_id=goal.description,
            name=goal.description,
            requirement_revision=context.revision,
            proposals=proposals,
        )
        return WorkflowDraft(
            id=f"draft-{session_id}-{context.revision}",
            session_id=session_id,
            graph=graph_v4,
            explanations=["业务步骤已按 Stage-first 规则编译；能力目录仅在运行时匹配 Provider"],
        )

        # The V2/V3 capability-composition implementation remains below solely
        # for migration readability and is unreachable for new plans.
        active = context.active_facts()
        template_draft = await self._plan_template(
            session_id=session_id,
            workspace_id=workspace_id,
            context=context,
            goal=goal,
            permissions=permissions,
        )
        explicit_fields = {key.split(".", 1)[1] for key in active if key.startswith("input.")}
        candidates = await self.retriever.retrieve(
            goal=goal,
            context=context,
            workspace_id=workspace_id,
            permissions=permissions,
        )
        candidates = await self._expand_dependency_candidates(
            goal=goal,
            context=context,
            workspace_id=workspace_id,
            permissions=permissions,
            candidates=candidates,
        )
        initial_fields = explicit_fields | _inferred_entry_fields(goal, candidates)
        selected = self.search.search(
            goal=goal,
            candidates=candidates,
            initial_fields=initial_fields,
            max_cost=_numeric_fact(active, "budget.max_cost"),
            max_latency_seconds=_numeric_fact(active, "runtime.max_latency_seconds"),
        )
        if not selected:
            if template_draft is not None:
                return template_draft
            graph = _build_human_stage_graph(goal, context, initial_fields=initial_fields)
            report = self.validator.validate(
                graph,
                available_fact_keys=frozenset(active),
            )
            return WorkflowDraft(
                id=f"draft-{session_id}-{context.revision}",
                session_id=session_id,
                graph=graph,
                explanations=["当前 Catalog 没有可覆盖目标的自动能力，已生成共享人工任务 Stage"],
                validation_errors=report.errors,
            )
        pending = _pending_decision(selected, active_fact_keys=frozenset(active))
        graph = _build_graph(goal, context, selected, initial_fields=initial_fields)
        active_keys = frozenset(active)
        report = self.validator.validate(graph, available_fact_keys=active_keys)
        composed_draft = WorkflowDraft(
            id=f"draft-{session_id}-{context.revision}",
            session_id=session_id,
            graph=graph,
            capability_refs=[],
            requirement_bindings={
                f"{_node_id(index, item.capability.id)}.{field}": f"input.{field}"
                for index, item in enumerate(selected, start=1)
                for field in item.capability.requires
                if f"input.{field}" in active
            },
            explanations=[reason for item in selected for reason in item.reasons],
            risk_decisions=[],
            pending_decision=pending,
            validation_errors=report.errors,
        )
        if template_draft is None:
            return composed_draft
        valid = [draft for draft in (template_draft, composed_draft) if not draft.validation_errors]
        pool = valid or [template_draft, composed_draft]
        return max(
            pool,
            key=lambda draft: (
                draft.graph.schema_version == "workflow.graph.v3",
                float(draft.graph.metadata.get("planning_score") or 0),
                "source_template" in draft.graph.metadata,
                draft.graph.id,
            ),
        )

    async def _expand_dependency_candidates(
        self,
        *,
        goal: GoalDAG,
        context: RequirementContextRevision,
        workspace_id: str,
        permissions: frozenset[str],
        candidates: list[RetrievedCandidate],
    ) -> list[RetrievedCandidate]:
        """Add upstream providers required by semantically retrieved capabilities.

        Semantic retrieval is optimized for the user's stated deliverable and
        can omit implementation-only upstream nodes. Without this closure, a
        generated value such as ``structured_paper_analysis`` is incorrectly
        presented as something the user must type.
        """
        catalog_capabilities = await self.retriever.catalog.search(
            workspace_id=workspace_id,
            query="",
            limit=2_000,
        )
        known = {
            (item.node_kind, item.capability.id, item.capability.version): item
            for item in candidates
        }
        available_pool: list[RetrievedCandidate] = []
        active = context.active_facts()
        for capability in catalog_capabilities:
            key = (_infer_node_kind(capability), capability.id, capability.version)
            if key in known:
                available_pool.append(known[key])
                continue
            if capability.status not in {"verified", "stable"} or not capability.provides:
                continue
            if capability.workspace_id and capability.workspace_id != workspace_id:
                continue
            if Version(self.retriever.runtime_version) not in SpecifierSet(">=2.0.0,<3.0.0"):
                continue
            if _violates_hard_constraints(capability, active):
                continue
            risk = self.retriever.risk_evaluator.evaluate(
                capability,
                context=context,
                permissions=permissions,
            )
            if risk.decision == "forbidden":
                continue
            available_pool.append(
                RetrievedCandidate(
                    capability=capability,
                    score=0.01,
                    risk=risk,
                    reasons=("能力为目标输出提供必要的上游数据",),
                    node_kind=_infer_node_kind(capability),
                )
            )

        unresolved = list(sorted(goal.required_outputs))
        visited: set[str] = set()
        while unresolved:
            field = unresolved.pop(0)
            if field in visited:
                continue
            visited.add(field)
            providers = [item for item in available_pool if field in set(item.capability.provides)]
            for provider in providers:
                key = (provider.node_kind, provider.capability.id, provider.capability.version)
                if key not in known:
                    known[key] = provider
                    candidates.append(provider)
                unresolved.extend(provider.capability.requires)
        return candidates

    async def _plan_template(
        self,
        *,
        session_id: str,
        workspace_id: str,
        context: RequirementContextRevision,
        goal: GoalDAG,
        permissions: frozenset[str],
    ) -> WorkflowDraft | None:
        templates = await self.retriever.catalog.search_templates(
            workspace_id=workspace_id,
            query=_context_document(context),
            limit=20,
        )
        eligible = [
            item
            for item in templates
            if item.status in {"verified", "stable"} and _template_score(item, goal) >= 0.15
        ]
        if not eligible:
            return None
        capabilities = await self.retriever.catalog.search(
            workspace_id=workspace_id,
            query="",
            limit=2_000,
        )
        skills = await self.retriever.catalog.search_skills(
            workspace_id=workspace_id,
            query="",
            limit=1_000,
        )
        artifact_by_ref = {
            (item.id, item.version): (item, WorkflowNodeKind.CAPABILITY) for item in capabilities
        }
        artifact_by_ref.update(
            {
                (item.id, item.version): (_skill_as_capability(item), WorkflowNodeKind.SKILL)
                for item in skills
            }
        )
        for template in sorted(
            eligible,
            key=lambda item: (-_template_score(item, goal), -item.reliability, item.id),
        ):
            selected: list[RetrievedCandidate] = []
            unresolved = False
            for node in template.graph.nodes:
                if node.ref is None:
                    continue
                artifact = artifact_by_ref.get((node.ref.id, node.ref.version))
                if artifact is None:
                    unresolved = True
                    break
                capability, node_kind = artifact
                risk = self.retriever.risk_evaluator.evaluate(
                    capability,
                    context=context,
                    permissions=permissions,
                )
                if risk.decision == "forbidden":
                    unresolved = True
                    break
                if _violates_hard_constraints(capability, context.active_facts()):
                    unresolved = True
                    break
                selected.append(
                    RetrievedCandidate(
                        capability=capability,
                        score=template.reliability,
                        risk=risk,
                        reasons=(f"复用 WorkflowTemplate {template.id}@{template.version}",),
                        node_kind=node_kind,
                    )
                )
            if unresolved:
                continue
            if _selection_exceeds_limits(selected, context.active_facts()):
                continue
            graph = _template_business_stage_graph(
                template.graph,
                revision=context.revision,
                artifact_by_ref=artifact_by_ref,
                metadata={
                    **template.graph.metadata,
                    "source_template": f"{template.id}@{template.version}",
                    "requirement_revision": context.revision,
                    "planning_score": _template_plan_score(template, goal, selected),
                },
            )
            report = self.validator.validate(
                graph,
                available_fact_keys=frozenset(context.active_facts()),
            )
            if report.errors:
                continue
            pending = _pending_decision(
                selected,
                active_fact_keys=frozenset(context.active_facts()),
            )
            return WorkflowDraft(
                id=f"draft-{session_id}-{context.revision}",
                session_id=session_id,
                graph=graph,
                capability_refs=[],
                explanations=[f"复用高质量 WorkflowTemplate {template.id}@{template.version}"],
                risk_decisions=[],
                pending_decision=pending,
                validation_errors=report.errors,
            )
        return None


def _template_business_stage_graph(
    graph: WorkflowGraph,
    *,
    revision: int,
    artifact_by_ref: dict[
        tuple[str, str],
        tuple[CapabilitySpec, WorkflowNodeKind],
    ],
    metadata: JsonObject,
) -> WorkflowGraphV3:
    nodes: list[WorkflowNode] = []
    for index, node in enumerate(graph.nodes, start=1):
        if node.ref is None:
            nodes.append(node)
            continue
        capability, _ = artifact_by_ref[(node.ref.id, node.ref.version)]
        input_schema = node.input_schema or capability.input_schema
        output_schema = node.output_schema or capability.output_schema
        output_properties = set((output_schema.get("properties") or {}).keys())
        stage_id = f"stage_{index}_{_slug(node.id)}"
        nodes.append(
            node.model_copy(
                update={
                    "kind": WorkflowNodeKind.BUSINESS_STAGE,
                    "ref": None,
                    "input_schema": input_schema,
                    "output_schema": output_schema,
                    "stage": BusinessStageSpec(
                        id=stage_id,
                        name=capability.planning.stage or capability.id,
                        objective="、".join(capability.planning.intents) or capability.id,
                        input_schema=input_schema,
                        output_schema=output_schema,
                        acceptance_policy=StageAcceptancePolicy(
                            evidence_field=(
                                "evidence" if "evidence" in output_properties else None
                            ),
                        ),
                        execution_policy=_execution_policy_for(capability),
                    ),
                    "metadata": {
                        **node.metadata,
                        "planning_artifact": "business_stage",
                        "design_provider_hint": (f"{capability.id}@{capability.version}"),
                    },
                }
            )
        )
    return WorkflowGraphV3(
        **graph.model_dump(exclude={"schema_version", "revision", "nodes", "metadata"}),
        schema_version="workflow.graph.v3",
        revision=revision,
        nodes=nodes,
        metadata=metadata,
    )


def _build_graph(
    goal: GoalDAG,
    context: RequirementContextRevision,
    selected: list[RetrievedCandidate],
    *,
    initial_fields: set[str] | None = None,
) -> WorkflowGraph:
    active = context.active_facts()
    initial_fields = initial_fields or {
        key.split(".", 1)[1] for key in active if key.startswith("input.")
    }
    entry_schema = _entry_input_schema(initial_fields, selected)
    nodes = [
        WorkflowNode(
            id="start",
            kind=WorkflowNodeKind.START,
            output_schema=entry_schema,
        )
    ]
    entry_node_by_index: dict[int, str] = {}
    capability_node_by_index: dict[int, str] = {}
    for index, item in enumerate(selected, start=1):
        capability = item.capability
        capability_node_id = _node_id(index, capability.id)
        capability_node_by_index[index] = capability_node_id
        entry_node_by_index[index] = capability_node_id
        output_properties = set((capability.output_schema.get("properties") or {}).keys())
        evidence_field = "evidence" if "evidence" in output_properties else None
        nodes.append(
            WorkflowNode(
                id=capability_node_id,
                kind=WorkflowNodeKind.BUSINESS_STAGE,
                bindings={
                    field: RequirementBinding(fact_key=f"input.{field}")
                    for field in capability.requires
                    if f"input.{field}" in active
                },
                input_schema=capability.input_schema,
                output_schema=capability.output_schema,
                stage=BusinessStageSpec(
                    id=capability_node_id,
                    name=capability.planning.stage or capability.id,
                    objective="、".join(capability.planning.intents) or capability.id,
                    input_schema=capability.input_schema,
                    output_schema=capability.output_schema,
                    acceptance_policy=StageAcceptancePolicy(
                        evidence_field=evidence_field,
                    ),
                    execution_policy=_execution_policy_for(capability),
                ),
                metadata={
                    "stage": capability.planning.stage or "general",
                    "planning_artifact": "business_stage",
                    "design_provider_hint": f"{capability.id}@{capability.version}",
                },
            )
        )
    predecessor_indexes = _capability_predecessors(goal, selected)
    edges: list[WorkflowEdge] = []

    def add_edge(source: str, target: str) -> None:
        edges.append(
            WorkflowEdge(
                id=f"edge_{len(edges) + 1}",
                source=source,
                target=target,
                control=WorkflowControl(type="success"),
            )
        )

    for index, item in enumerate(selected, start=1):
        target = entry_node_by_index[index]
        predecessors = predecessor_indexes[index]
        if not predecessors:
            add_edge("start", target)
        elif len(predecessors) == 1:
            add_edge(capability_node_by_index[next(iter(predecessors))], target)
        else:
            join_id = f"join_{index}_{_slug(item.capability.id)}"
            nodes.append(
                WorkflowNode(
                    id=join_id,
                    kind=WorkflowNodeKind.JOIN,
                    config={"mode": "AND"},
                    metadata={"generated_by": "goal_dag", "stage": "join"},
                )
            )
            for predecessor in sorted(predecessors):
                add_edge(capability_node_by_index[predecessor], join_id)
            add_edge(join_id, target)

    consumed = {
        predecessor for predecessors in predecessor_indexes.values() for predecessor in predecessors
    }
    nodes.append(WorkflowNode(id="end", kind=WorkflowNodeKind.END))
    for index in sorted(set(capability_node_by_index) - consumed):
        add_edge(capability_node_by_index[index], "end")
    graph_id = _slug(goal.description) or "agent-workflow"
    return WorkflowGraphV3(
        schema_version="workflow.graph.v3",
        id=graph_id,
        revision=context.revision,
        name=goal.description[:300],
        entrypoints=[
            WorkflowEntrypoint(
                id="default",
                start_node="start",
                input_schema=entry_schema,
                output_schema=_object_schema(
                    set(goal.required_outputs),
                    set(goal.required_outputs),
                ),
            )
        ],
        nodes=nodes,
        edges=edges,
        metadata={
            "requirement_revision": context.revision,
            "planning_score": _composition_plan_score(goal, selected),
            "goal_dag": [
                {
                    "id": node.id,
                    "description": node.description,
                    "depends_on": list(node.depends_on),
                    "required_outputs": sorted(node.required_outputs),
                }
                for node in goal.nodes
            ],
        },
    )


def _build_human_stage_graph(
    goal: GoalDAG,
    context: RequirementContextRevision,
    *,
    initial_fields: set[str],
) -> WorkflowGraph:
    entry_schema = _object_schema(initial_fields, initial_fields)
    nodes = [WorkflowNode(id="start", kind=WorkflowNodeKind.START, output_schema=entry_schema)]
    edges: list[WorkflowEdge] = []
    previous = "start"
    goal_nodes = goal.nodes or (
        GoalNode(id="goal_1", description=goal.description, required_outputs=goal.required_outputs),
    )
    for index, goal_node in enumerate(goal_nodes, start=1):
        node_id = f"stage_{index}_{_slug(goal_node.id)}"
        output_fields = set(goal_node.required_outputs)
        output_schema = _object_schema(output_fields, output_fields)
        stage = BusinessStageSpec(
            id=node_id,
            name=goal_node.description[:300] or f"业务阶段 {index}",
            objective=goal_node.description or goal.description,
            input_schema=entry_schema if index == 1 else {},
            output_schema=output_schema,
            execution_policy=StageExecutionPolicy(
                mode=StageExecutionMode.HUMAN,
                max_automation_attempts=0,
            ),
        )
        nodes.append(
            WorkflowNode(
                id=node_id,
                kind=WorkflowNodeKind.BUSINESS_STAGE,
                input_schema=stage.input_schema,
                output_schema=stage.output_schema,
                stage=stage,
                metadata={"planning_artifact": "human_business_stage"},
            )
        )
        edges.append(
            WorkflowEdge(
                id=f"edge_{len(edges) + 1}",
                source=previous,
                target=node_id,
                control=WorkflowControl(type="success"),
            )
        )
        previous = node_id
    nodes.append(WorkflowNode(id="end", kind=WorkflowNodeKind.END))
    edges.append(
        WorkflowEdge(
            id=f"edge_{len(edges) + 1}",
            source=previous,
            target="end",
            control=WorkflowControl(type="success"),
        )
    )
    graph_id = _slug(goal.description) or "agent-workflow"
    return WorkflowGraphV3(
        schema_version="workflow.graph.v3",
        id=graph_id,
        revision=context.revision,
        name=goal.description[:300],
        entrypoints=[
            WorkflowEntrypoint(
                id="default",
                start_node="start",
                input_schema=entry_schema,
                output_schema=_object_schema(
                    set(goal.required_outputs),
                    set(goal.required_outputs),
                ),
            )
        ],
        nodes=nodes,
        edges=edges,
        metadata={
            "requirement_revision": context.revision,
            "planning_score": 0.25,
            "execution_strategy": "human_task_pool",
        },
    )


def _execution_policy_for(capability: CapabilitySpec) -> StageExecutionPolicy:
    mode = (
        StageExecutionMode.AUTO
        if capability.risk.reliability >= _AUTO_RELIABILITY_THRESHOLD
        else StageExecutionMode.AUTO_WITH_HUMAN_FALLBACK
    )
    return StageExecutionPolicy.model_validate(
        {
            "mode": mode,
            "allowed_side_effects": sorted(
                {"none", "read", "external_read", capability.risk.side_effect}
            ),
            "allowed_data_classes": capability.risk.data_classes,
            "allow_external_transfer": capability.risk.external_transfer,
            "allow_approval_required": capability.risk.approval_required,
            "max_failure_impact": capability.risk.failure_impact,
        }
    )


def _capability_predecessors(
    goal: GoalDAG,
    selected: list[RetrievedCandidate],
) -> dict[int, set[int]]:
    predecessors: dict[int, set[int]] = {index: set() for index in range(1, len(selected) + 1)}
    for index, item in enumerate(selected, start=1):
        for required_field in item.capability.requires:
            providers = [
                provider_index
                for provider_index, provider in enumerate(selected[: index - 1], start=1)
                if required_field in provider.capability.provides
            ]
            if providers:
                predecessors[index].add(providers[-1])

    goal_mapping: dict[str, int] = {}
    unused = set(range(1, len(selected) + 1))
    for goal_node in goal.nodes:
        scored = [
            (
                _semantic_overlap(
                    _terms(goal_node.description),
                    _terms(
                        " ".join(
                            [
                                selected[index - 1].capability.id,
                                *selected[index - 1].capability.planning.intents,
                            ]
                        )
                    ),
                ),
                index,
            )
            for index in unused
        ]
        score, mapped_index = max(scored, default=(0.0, 0))
        if score <= 0:
            continue
        goal_mapping[goal_node.id] = mapped_index
        unused.remove(mapped_index)
    for goal_node in goal.nodes:
        target = goal_mapping.get(goal_node.id)
        if target is None:
            continue
        for dependency in goal_node.depends_on:
            source = goal_mapping.get(dependency)
            if source is not None and source < target:
                predecessors[target].add(source)
    return predecessors


def _pending_decision(
    selected: list[RetrievedCandidate],
    *,
    active_fact_keys: frozenset[str],
) -> PendingDecision | None:
    candidates: list[PendingDecision] = []
    for item in selected:
        for fact_key in item.risk.required_fact_keys:
            if fact_key in active_fact_keys:
                continue
            candidates.append(
                PendingDecision(
                    id=f"confirm-{_slug(item.capability.id)}-{_slug(fact_key)}",
                    fact_key=fact_key,
                    question=next(
                        (
                            field.prompt
                            for field in item.capability.planning.requirement_contract
                            if field.key == fact_key and field.prompt
                        ),
                        f"请确认 {fact_key}。",
                    ),
                    suggested_answers=[True, False]
                    if fact_key.startswith("authorization.")
                    else [],
                    graph_impact=0.9,
                    uncertainty=0.8,
                    risk=item.risk.score,
                    user_cost=0.25,
                )
            )
    if not candidates:
        return None
    return max(
        candidates,
        key=lambda item: (
            item.graph_impact * item.uncertainty * item.risk / item.user_cost,
            item.id,
        ),
    )


def _planning_pending_decision(
    *,
    goal: GoalDAG,
    candidates: list[RetrievedCandidate],
    initial_fields: set[str],
) -> PendingDecision:
    if not candidates or not goal.required_outputs:
        options = _output_decision_options(candidates)
        return PendingDecision(
            id="clarify-expected-output",
            fact_key="output.fields",
            question="这个 Agent 最终必须交付哪些业务结果？请选择建议结果或自行描述。",
            suggested_answers=[option.value for option in options],
            suggested_options=options,
            graph_impact=0.95,
            uncertainty=0.9,
            risk=0.35,
            user_cost=0.25,
        )

    missing = _missing_root_inputs(
        goal=goal,
        candidates=candidates,
        initial_fields=initial_fields,
    )
    field = missing[0] if missing else sorted(goal.required_outputs)[0]
    display = _candidate_field_display(candidates, field)
    guidance = _input_guidance(field, display)
    return PendingDecision(
        id=f"clarify-input-{_slug(field)}",
        fact_key=f"input.{field}",
        question=f"为了让计划能够执行，请提供入口信息：{display.label}。",
        description=guidance["description"],
        input_placeholder=guidance["placeholder"],
        example=guidance["example"],
        default_value=guidance["default"],
        suggested_answers=[],
        graph_impact=0.95,
        uncertainty=0.85,
        risk=0.3,
        user_cost=0.3,
    )


def _input_guidance(field: str, display: FieldDisplay) -> dict[str, object | None]:
    known: dict[str, tuple[str, str, object | None, object | None]] = {
        "artifact_payload": (
            "请上传需要处理的论文文件；系统会自动读取文件内容，无需手工填写内部数据。",
            "请通过上传按钮选择 PDF、DOCX、TXT 或 Markdown 文件",
            "paper.pdf",
            None,
        ),
        "document_content": (
            "请上传论文文件，正文抽取和结构化处理将由上游能力自动完成。",
            "请上传论文 PDF，而不是粘贴整篇正文",
            "paper.pdf",
            None,
        ),
        "literature_question": (
            "填写希望系统依据论文原文回答的具体研究问题。",
            "例如：本文的核心方法、实验结论和主要局限是什么？",
            "本文的核心方法、实验结论和主要局限是什么？",
            None,
        ),
        "pubmed_query": (
            "填写 PubMed 检索条件，至少包含检索词；结果数量可使用默认值。",
            '例如：{"term":"large language model","limit":20}',
            {"term": "large language model", "limit": 20},
            {"limit": 20},
        ),
        "keyword_rows": (
            "填写一组主题及其检索关键词，系统会生成对应的 PubMed 查询计划。",
            "例如：抗体纯化, chromatography, filtration",
            ["抗体纯化", "chromatography", "filtration"],
            None,
        ),
        "literature_query": (
            "填写检索关键词；排序、页码和每页数量可以使用推荐默认值。",
            '例如：{"search":"蛋白质结构预测","sort":"relevance","page":1,"page_size":20}',
            {"search": "蛋白质结构预测", "sort": "relevance", "page": 1, "page_size": 20},
            {"search": "", "sort": "relevance", "page": 1, "page_size": 20},
        ),
        "prompt": (
            "描述希望生成能力完成的任务、约束和输出语言。",
            "例如：根据论文证据生成结构化中文摘要",
            "根据论文证据生成结构化中文摘要。",
            None,
        ),
        "schema": (
            "定义结构化结果的 JSON Schema；可先使用宽松对象模板。",
            '例如：{"type":"object","properties":{"summary":{"type":"string"}}}',
            {"type": "object", "properties": {"summary": {"type": "string"}}},
            {"type": "object", "properties": {}, "additionalProperties": True},
        ),
        "assertions": (
            "定义需要检查的业务规则；每条规则包含目标路径和判断条件。",
            '例如：[{"path":"$.result","operator":"exists"}]',
            [{"path": "$.result", "operator": "exists"}],
            None,
        ),
        "candidate": (
            "提供要执行质量检查的结果。通常由上游节点自动绑定，独立运行时可填写 JSON。",
            '例如：{"result":"待校验内容"}',
            {"result": "待校验内容"},
            None,
        ),
    }
    description, placeholder, example, default = known.get(
        field,
        (
            display.description or f"请提供“{display.label}”作为流程的初始输入。",
            f"请输入{display.label}",
            None,
            None,
        ),
    )
    return {
        "description": description,
        "placeholder": placeholder,
        "example": example,
        "default": default,
    }


def _output_decision_options(
    candidates: list[RetrievedCandidate],
) -> list[PendingDecisionOption]:
    options: list[PendingDecisionOption] = []
    seen: set[str] = set()
    for item in candidates[:8]:
        for key in item.capability.provides:
            if key in seen or output_role(item.capability.output_schema, key) == "intermediate":
                continue
            seen.add(key)
            display = field_display(item.capability.output_schema, key)
            options.append(
                PendingDecisionOption(
                    value=[key],
                    label=display.label,
                    description=display.description,
                    technical_value=key,
                )
            )
            if len(options) == 5:
                return options
    return options


def _candidate_field_display(
    candidates: list[RetrievedCandidate],
    key: str,
) -> FieldDisplay:
    for item in candidates:
        if key in item.capability.requires:
            return field_display(item.capability.input_schema, key)
        if key in item.capability.provides:
            return field_display(item.capability.output_schema, key)
    return field_display({}, key)


def _missing_root_inputs(
    *,
    goal: GoalDAG,
    candidates: list[RetrievedCandidate],
    initial_fields: set[str],
) -> list[str]:
    unresolved = list(sorted(goal.required_outputs))
    missing: list[str] = []
    visited_fields: set[str] = set()
    while unresolved:
        field = unresolved.pop(0)
        if field in initial_fields or field in visited_fields:
            continue
        visited_fields.add(field)
        providers = [item for item in candidates if field in set(item.capability.provides)]
        if not providers:
            missing.append(field)
            continue
        provider = max(
            providers,
            key=lambda item: (item.score, item.capability.id, item.capability.version),
        )
        unresolved.extend(provider.capability.requires)
    return sorted(set(missing))


def _inferred_entry_fields(
    goal: GoalDAG,
    candidates: list[RetrievedCandidate],
) -> set[str]:
    """Identify declared user/platform runtime inputs without requesting values at design time."""
    entry_roles = {
        "runtime_file",
        "runtime_data",
        "runtime_business",
        "design_config",
        "platform_data",
        "conversation_context",
    }
    unresolved = list(sorted(goal.required_outputs))
    visited: set[str] = set()
    entries: set[str] = set()
    while unresolved:
        field = unresolved.pop(0)
        if field in visited:
            continue
        visited.add(field)
        consumers = [item for item in candidates if field in item.capability.requires]
        role = next(
            (
                input_role(item.capability.input_schema, field)
                for item in consumers
                if input_role(item.capability.input_schema, field)
            ),
            None,
        )
        if role in entry_roles:
            entries.add(field)
            continue
        providers = [item for item in candidates if field in item.capability.provides]
        for provider in providers:
            unresolved.extend(provider.capability.requires)
    return entries


def _context_document(context: RequirementContextRevision) -> str:
    return " ".join(str(fact.value) for fact in context.active_facts().values())


def _terms(value: str) -> set[str]:
    lowered = value.lower()
    latin = set(re.findall(r"[a-z0-9_.-]{2,}", lowered))
    chinese_runs = re.findall(r"[\u4e00-\u9fff]+", lowered)
    chinese = {
        run[index : index + 2] for run in chinese_runs for index in range(max(len(run) - 1, 1))
    }
    return latin | chinese


def _jaccard(left: set[str], right: set[str]) -> float:
    return len(left & right) / max(len(left | right), 1)


def _semantic_overlap(query: set[str], document: set[str]) -> float:
    intersection = len(query & document)
    query_coverage = intersection / max(len(query), 1)
    return 0.75 * query_coverage + 0.25 * _jaccard(query, document)


def _coverage(targets: frozenset[str], provided: set[str]) -> float:
    return len(set(targets) & provided) / max(len(targets), 1)


def _node_id(index: int, capability_id: str) -> str:
    return f"step_{index}_{_slug(capability_id)}"


def _slug(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return normalized[:80]


def _unique_goal_id(candidate: str, used: set[str]) -> str:
    base = candidate.replace("-", "_")
    node_id = base
    suffix = 2
    while node_id in used:
        node_id = f"{base}_{suffix}"
        suffix += 1
    return node_id


def _numeric_fact(active: Mapping[str, object], key: str) -> float | None:
    fact = active.get(key)
    value = getattr(fact, "value", None)
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return max(float(value), 0.0)


def _string_set_fact(active: Mapping[str, object], key: str) -> set[str] | None:
    fact = active.get(key)
    value = getattr(fact, "value", None)
    if not isinstance(value, list):
        return None
    return {str(item) for item in value}


def _violates_hard_constraints(
    capability: CapabilitySpec,
    active: Mapping[str, object],
) -> bool:
    max_cost = _numeric_fact(active, "budget.max_cost")
    if max_cost is not None and capability.risk.estimated_cost > max_cost:
        return True
    max_latency = _numeric_fact(active, "runtime.max_latency_seconds")
    if max_latency is not None and capability.risk.estimated_latency_seconds > max_latency:
        return True
    allowed_side_effects = _string_set_fact(active, "policy.allowed_side_effects")
    if allowed_side_effects is not None and capability.risk.side_effect not in allowed_side_effects:
        return True
    forbidden_side_effects = _string_set_fact(active, "policy.forbidden_side_effects") or set()
    if capability.risk.side_effect in forbidden_side_effects:
        return True
    allowed_data_classes = _string_set_fact(active, "policy.allowed_data_classes")
    capability_data = set(capability.risk.data_classes)
    if allowed_data_classes is not None and not capability_data.issubset(allowed_data_classes):
        return True
    forbidden_data_classes = _string_set_fact(active, "policy.forbidden_data_classes") or set()
    return bool(capability_data & forbidden_data_classes)


def _selection_exceeds_limits(
    selected: list[RetrievedCandidate],
    active: Mapping[str, object],
) -> bool:
    max_cost = _numeric_fact(active, "budget.max_cost")
    total_cost = sum(item.capability.risk.estimated_cost for item in selected)
    if max_cost is not None and total_cost > max_cost:
        return True
    max_latency = _numeric_fact(active, "runtime.max_latency_seconds")
    total_latency = sum(item.capability.risk.estimated_latency_seconds for item in selected)
    return max_latency is not None and total_latency > max_latency


def _object_schema(properties: set[str], required: set[str]) -> dict[str, object]:
    return {
        "type": "object",
        "properties": {name: {} for name in sorted(properties)},
        "required": sorted(required),
        "additionalProperties": True,
    }


def _entry_input_schema(
    fields: set[str],
    selected: list[RetrievedCandidate],
) -> dict[str, object]:
    properties: dict[str, object] = {}
    for field_name in sorted(fields):
        metadata: dict[str, object] = {}
        for item in selected:
            candidate_properties = item.capability.input_schema.get("properties")
            if not isinstance(candidate_properties, dict):
                continue
            candidate_metadata = candidate_properties.get(field_name)
            if isinstance(candidate_metadata, dict):
                metadata = dict(candidate_metadata)
                break
        properties[field_name] = metadata
    return {
        "type": "object",
        "properties": properties,
        "required": sorted(fields),
        "additionalProperties": True,
    }


def _skill_as_capability(skill: SkillSpec) -> CapabilitySpec:
    return CapabilitySpec.model_validate(
        {
            "id": skill.id,
            "version": skill.version,
            "status": skill.status,
            "input_schema": skill.input_schema,
            "output_schema": skill.output_schema,
            "requires": [str(item) for item in skill.input_schema.get("required") or []],
            "provides": [
                str(item) for item in (skill.output_schema.get("properties") or {}).keys()
            ],
            "planning": skill.planning,
            "risk": skill.risk,
            "package_id": skill.package_id or f"skill:{skill.id}",
            "runtime_entrypoint": skill.runtime_entrypoint or skill.id,
            "display": skill.display,
        }
    )


def _template_score(template: WorkflowTemplateSpec, goal: GoalDAG) -> float:
    semantic = _jaccard(
        _terms(goal.description),
        _terms(" ".join([*template.goal_patterns, template.graph.name])),
    )
    outputs = {
        str(item)
        for entrypoint in template.graph.entrypoints
        for item in entrypoint.output_schema.get("required") or []
    }
    return 0.7 * semantic + 0.3 * _coverage(goal.required_outputs, outputs)


def _template_plan_score(
    template: WorkflowTemplateSpec,
    goal: GoalDAG,
    selected: list[RetrievedCandidate],
) -> float:
    risk = sum(item.risk.score for item in selected) / max(len(selected), 1)
    pending = sum(item.risk.decision != "allowed" for item in selected)
    return (
        0.55 * _template_score(template, goal)
        + 0.25 * template.reliability
        + 0.15
        - 0.20 * risk
        - 0.10 * pending
    )


def _composition_plan_score(
    goal: GoalDAG,
    selected: list[RetrievedCandidate],
) -> float:
    provided = {field for item in selected for field in item.capability.provides}
    coverage = _coverage(goal.required_outputs, provided)
    relevance = sum(item.score for item in selected) / max(len(selected), 1)
    reliability = sum(item.capability.risk.reliability for item in selected) / max(len(selected), 1)
    risk = sum(item.risk.score for item in selected) / max(len(selected), 1)
    reuse = sum(item.node_kind is WorkflowNodeKind.SKILL for item in selected) / max(
        len(selected), 1
    )
    return (
        0.35 * coverage
        + 0.25 * relevance
        + 0.15 * reliability
        + 0.10 * reuse
        - 0.10 * risk
        - 0.02 * len(selected)
    )


def _infer_node_kind(capability: CapabilitySpec) -> WorkflowNodeKind:
    if capability.id.startswith("adapter.") or capability.planning.stage == "adapter":
        return WorkflowNodeKind.ADAPTER
    if capability.id.startswith("evaluation.") or capability.planning.stage == "validation":
        return WorkflowNodeKind.VALIDATOR
    return WorkflowNodeKind.CAPABILITY
