from __future__ import annotations

import re
from collections import defaultdict, deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Any, TypeVar
from uuid import uuid4

from agent_contracts import (
    AndJoinSpec,
    BlockAccessReport,
    BlockAccessState,
    BlockGraphProposal,
    BlockSubgraphDraft,
    BlueprintBlock,
    BlueprintBlockStatus,
    BlueprintEdge,
    BlueprintEdgeKind,
    BlueprintProposal,
    BranchPathSpec,
    BusinessBlockSpec,
    CandidatePlacement,
    CapabilityKind,
    CapabilityManifest,
    CapabilityRef,
    CapabilityStatus,
    GraphCommand,
    GraphValidationReport,
    NextNodeCandidate,
    RequirementReadinessReport,
    RequirementSpec,
    SolutionBlueprint,
    SolutionManifest,
    ValidationLevel,
)
from agent_contracts.common import ApprovalPolicy
from agent_contracts.solutions import (
    AddNodeCommand,
    ConditionOperator,
    ConnectNodesCommand,
    CreateAndJoinCommand,
    DisconnectNodesCommand,
    ManifestEdge,
    ManifestEntrypoint,
    ManifestNode,
)

from algorithm_core.catalog import CapabilityCatalog
from algorithm_core.planning import PlanningModel
from algorithm_core.validation import AlgorithmManifestValidator


class BlockAccessResolver:
    """Resolve construction-time access from blueprint topology and block status."""

    def resolve(
        self,
        blueprint: SolutionBlueprint,
        *,
        focused_block_id: str | None = None,
    ) -> list[BlockAccessReport]:
        block_by_id = {block.id: block for block in blueprint.blocks}
        predecessors: dict[str, set[str]] = {block.id: set() for block in blueprint.blocks}
        for edge in blueprint.edges:
            predecessors[edge.target].add(edge.source)
        for join in blueprint.and_joins:
            predecessors[join.target_id].update(join.source_ids)

        ancestor_cache: dict[str, set[str]] = {}

        def ancestors(block_id: str) -> set[str]:
            cached = ancestor_cache.get(block_id)
            if cached is not None:
                return cached
            resolved: set[str] = set()
            for predecessor_id in predecessors[block_id]:
                resolved.add(predecessor_id)
                resolved.update(ancestors(predecessor_id))
            ancestor_cache[block_id] = resolved
            return resolved

        reports: list[BlockAccessReport] = []
        for block in blueprint.blocks:
            blocked_by = sorted(
                ancestor_id
                for ancestor_id in ancestors(block.id)
                if block_by_id[ancestor_id].status is not BlueprintBlockStatus.CONFIRMED
            )
            if blocked_by:
                names = "、".join(block_by_id[item].display_name for item in blocked_by)
                reports.append(
                    BlockAccessReport(
                        block_id=block.id,
                        state=BlockAccessState.LOCKED,
                        allowed=False,
                        blocked_by=blocked_by,
                        reason=f"请先完成并确认前置业务块：{names}",
                    )
                )
                continue
            if focused_block_id == block.id:
                state = BlockAccessState.ACTIVE
            elif block.status is BlueprintBlockStatus.CONFIRMED:
                state = BlockAccessState.CONFIRMED
            elif block.status is BlueprintBlockStatus.AFFECTED:
                state = BlockAccessState.AFFECTED
            else:
                state = BlockAccessState.AVAILABLE
            reports.append(
                BlockAccessReport(
                    block_id=block.id,
                    state=state,
                    allowed=True,
                    reason=(
                        "前置业务块已确认，可以进入细化"
                        if predecessors[block.id]
                        else "起始业务块，可以进入细化"
                    ),
                )
            )
        return reports


ConstructionCandidateT = TypeVar("ConstructionCandidateT")


@dataclass(frozen=True)
class BlueprintValidationResult:
    report: GraphValidationReport
    affected_block_ids: tuple[str, ...] = ()


class BlueprintValidator:
    def validate(self, blueprint: SolutionBlueprint) -> BlueprintValidationResult:
        """Validate design-time interfaces in addition to Pydantic's topology checks."""

        blocks = {block.id: block for block in blueprint.blocks}
        incoming: dict[str, list[BlueprintEdge]] = defaultdict(list)
        outgoing: dict[str, list[BlueprintEdge]] = defaultdict(list)
        indegree = {block.id: 0 for block in blueprint.blocks}
        for edge in blueprint.edges:
            incoming[edge.target].append(edge)
            outgoing[edge.source].append(edge)
            indegree[edge.target] += 1
        for join in blueprint.and_joins:
            for source_id in join.source_ids:
                virtual_edge = BlueprintEdge(source=source_id, target=join.target_id)
                incoming[join.target_id].append(virtual_edge)
                outgoing[source_id].append(virtual_edge)
                indegree[join.target_id] += 1
        queue = deque(sorted(block_id for block_id, degree in indegree.items() if degree == 0))
        guaranteed_after: dict[str, set[str]] = {}
        errors: list[str] = []
        affected: set[str] = set()
        while queue:
            block_id = queue.popleft()
            block = blocks[block_id]
            predecessors = incoming[block_id]
            if not predecessors:
                available = set(blueprint.required_inputs)
            else:
                predecessor_states = [guaranteed_after[edge.source] for edge in predecessors]
                conditional_incoming = any(
                    edge.kind is BlueprintEdgeKind.CONDITIONAL for edge in predecessors
                )
                available = (
                    set.intersection(*predecessor_states)
                    if conditional_incoming
                    else set().union(*predecessor_states)
                )
            missing = set(block.required_inputs) - available
            if missing:
                errors.append(
                    f"block {block_id} requires fields not guaranteed by its predecessors: "
                    f"{sorted(missing)}"
                )
                affected.add(block_id)
            guaranteed_after[block_id] = available | set(block.required_outputs)
            for edge in outgoing[block_id]:
                indegree[edge.target] -= 1
                if indegree[edge.target] == 0:
                    queue.append(edge.target)
        terminals = [block.id for block in blueprint.blocks if not outgoing[block.id]]
        terminal_states = [guaranteed_after[block_id] for block_id in terminals]
        guaranteed_outputs = set.intersection(*terminal_states) if terminal_states else set()
        missing_outputs = set(blueprint.required_outputs) - guaranteed_outputs
        if missing_outputs:
            errors.append(
                "blueprint cannot guarantee required outputs on every terminal path: "
                f"{sorted(missing_outputs)}"
            )
        return BlueprintValidationResult(
            report=GraphValidationReport(valid=not errors, errors=errors),
            affected_block_ids=tuple(sorted(affected)),
        )


class BlockDraftValidator:
    def __init__(self, catalog: CapabilityCatalog) -> None:
        self.catalog = catalog

    def validate(
        self,
        draft: BlockSubgraphDraft,
        *,
        initial_fields: Sequence[str],
        complete: bool = False,
    ) -> GraphValidationReport:
        errors: list[str] = []
        warnings: list[str] = []
        if not draft.nodes:
            if complete:
                errors.append(f"block {draft.block_id} has no atomic capabilities")
            return GraphValidationReport(valid=not errors, errors=errors, warnings=warnings)
        incoming: dict[str, list[ManifestEdge]] = defaultdict(list)
        outgoing: dict[str, list[ManifestEdge]] = defaultdict(list)
        indegree = {node.id: 0 for node in draft.nodes}
        capabilities: dict[str, CapabilityManifest] = {}
        node_by_id = {node.id: node for node in draft.nodes}
        for node in draft.nodes:
            try:
                capabilities[node.id] = self.catalog.require(
                    node.capability.id, node.capability.version
                )
            except KeyError as exc:
                errors.append(str(exc))
        for edge in draft.edges:
            incoming[edge.target].append(edge)
            outgoing[edge.source].append(edge)
            indegree[edge.target] += 1
        queue = deque(sorted(node_id for node_id, degree in indegree.items() if degree == 0))
        must_after: dict[str, set[str]] = {}
        while queue:
            node_id = queue.popleft()
            capability = capabilities.get(node_id)
            if capability is None:
                continue
            predecessors = incoming[node_id]
            if not predecessors:
                available = set(initial_fields)
            else:
                states = [must_after[edge.source] for edge in predecessors]
                conditional = any(edge.condition is not None for edge in predecessors)
                available = set.intersection(*states) if conditional else set().union(*states)
            missing = set(capability.requires) - available
            if missing:
                errors.append(
                    f"node {node_id} requires fields not guaranteed on every incoming path: "
                    f"{sorted(missing)}"
                )
            must_after[node_id] = available | set(capability.provides)
            if capability.resource_slots:
                missing_resources = [
                    slot.name
                    for slot in capability.resource_slots
                    if slot.required and slot.name not in node_by_id[node_id].resource_bindings
                ]
                if missing_resources:
                    warnings.append(
                        f"node {node_id} still requires resources: {sorted(missing_resources)}"
                    )
            for edge in outgoing[node_id]:
                indegree[edge.target] -= 1
                if indegree[edge.target] == 0:
                    queue.append(edge.target)
        if complete:
            sources_with_conditions = {
                edge.source for edge in draft.edges if edge.condition is not None
            }
            for source in sorted(sources_with_conditions):
                edges = outgoing[source]
                if any(edge.condition is None for edge in edges):
                    errors.append(f"node {source} mixes conditional and unconditional edges")
                defaults = [
                    edge
                    for edge in edges
                    if edge.condition is not None
                    and edge.condition.operator is ConditionOperator.ALWAYS
                ]
                if len(edges) < 2 or len(defaults) != 1:
                    errors.append(
                        f"node {source} conditional routing requires at least two paths and "
                        "exactly one default"
                    )
            terminals = [node.id for node in draft.nodes if not outgoing[node.id]]
            states = [must_after[node_id] for node_id in terminals if node_id in must_after]
            guaranteed = set.intersection(*states) if states else set()
            missing_outputs = set(draft.target_fields) - guaranteed
            if missing_outputs:
                errors.append(
                    f"block {draft.block_id} cannot guarantee target fields: "
                    f"{sorted(missing_outputs)}"
                )
        return GraphValidationReport(valid=not errors, errors=errors, warnings=warnings)


class GreedyConstructionPlanner:
    def __init__(
        self,
        catalog: CapabilityCatalog,
        *,
        model: PlanningModel | None = None,
        reliability: Mapping[str, float] | None = None,
    ) -> None:
        self.catalog = catalog
        self.model = model
        self.reliability = dict(reliability or {})
        self.blueprint_validator = BlueprintValidator()
        self.block_validator = BlockDraftValidator(catalog)

    async def propose_blueprints(
        self,
        requirement: RequirementSpec,
        *,
        solution_version: str,
        historical_manifests: Sequence[SolutionManifest],
    ) -> tuple[BlueprintProposal, list[BlueprintProposal]]:
        candidates = self._blueprint_candidates(
            requirement,
            solution_version=solution_version,
            historical_manifests=historical_manifests,
        )
        ordered, ranking_mode, reasons = await self._rerank_blueprints(requirement, candidates)
        proposals: list[BlueprintProposal] = []
        for index, blueprint in enumerate(ordered[:3]):
            validation = self.blueprint_validator.validate(blueprint).report
            proposals.append(
                BlueprintProposal(
                    proposal_id=str(uuid4()),
                    base_revision=0,
                    candidate=blueprint,
                    score=max(0.0, 1.0 - index * 0.1),
                    reason=reasons.get(
                        blueprint.id,
                        "模型重排" if ranking_mode == "model" else "确定性贪心排序",
                    ),
                    validation=validation,
                )
            )
        return proposals[0], proposals[1:3]

    def _blueprint_candidates(
        self,
        requirement: RequirementSpec,
        *,
        solution_version: str,
        historical_manifests: Sequence[SolutionManifest],
    ) -> list[SolutionBlueprint]:
        required_inputs = _required_fields(requirement.input_schema)
        required_outputs = _required_fields(requirement.output_schema)
        query_terms = _terms(" ".join([requirement.business_goal, *requirement.business_rules]))
        templates: list[tuple[float, SolutionBlueprint]] = []
        for manifest in historical_manifests:
            if not manifest.business_blocks:
                continue
            try:
                corpus = " ".join(
                    [
                        manifest.id,
                        manifest.name,
                        manifest.description,
                        *(block.display_name for block in manifest.business_blocks),
                        *(block.goal for block in manifest.business_blocks),
                        *(
                            text
                            for block in manifest.business_blocks
                            for localized in block.i18n.values()
                            for text in (
                                localized.display_name,
                                localized.goal,
                                localized.description,
                            )
                        ),
                        *(
                            _capability_corpus(
                                self.catalog.require(
                                    node.capability.id,
                                    node.capability.version,
                                )
                            )
                            for node in manifest.nodes
                        ),
                    ]
                )
                blueprint = _blueprint_from_manifest(
                    manifest,
                    requirement=requirement,
                    solution_version=solution_version,
                    catalog=self.catalog,
                )
            except KeyError:
                continue
            score = _overlap(query_terms, _terms(corpus)) + _template_intent_bonus(
                requirement.business_goal,
                manifest,
            )
            acquisition_block = next(
                (block for block in blueprint.blocks if block.id == "literature_acquisition"),
                None,
            )
            if acquisition_block is not None and _is_literature_acquisition_goal(
                requirement.business_goal
            ):
                acquisition_blueprint = SolutionBlueprint(
                    id="literature-acquisition.blueprint",
                    version=solution_version,
                    name="文献检索与下载",
                    description="仅获取并落地合法全文，不自动进入论文分析。",
                    required_inputs=acquisition_block.required_inputs,
                    required_outputs=acquisition_block.required_outputs,
                    blocks=[acquisition_block],
                )
                templates.append((score + 3.0, acquisition_blueprint))
            templates.append((score, blueprint))
        templates.sort(key=lambda item: (-item[0], item[1].id))
        candidates = [blueprint for score, blueprint in templates if score > 0][:3]
        fallback = self._clustered_blueprint(
            requirement,
            solution_version=solution_version,
            required_inputs=required_inputs,
            required_outputs=required_outputs,
        )
        if not candidates:
            candidates.append(fallback)
        elif all(candidate.id != fallback.id for candidate in candidates):
            candidates.append(fallback)
        while len(candidates) < 3:
            candidate = candidates[0].model_copy(
                update={
                    "id": f"{candidates[0].id}-option-{len(candidates) + 1}",
                    "name": f"{candidates[0].name}（方案 {len(candidates) + 1}）",
                }
            )
            candidates.append(candidate)
        return candidates[:3]

    def _clustered_blueprint(
        self,
        requirement: RequirementSpec,
        *,
        solution_version: str,
        required_inputs: list[str],
        required_outputs: list[str],
    ) -> SolutionBlueprint:
        hits = self.catalog.retrieve(
            query=" ".join([requirement.business_goal, *requirement.business_rules]),
            required_outputs=frozenset(required_outputs),
            limit=30,
        )
        groups: dict[str, list[CapabilityManifest]] = defaultdict(list)
        for capability in hits:
            groups[capability.id.split(".", 1)[0]].append(capability)
        if not groups:
            groups["business"] = []
        ordered_groups: list[tuple[str, list[CapabilityManifest]]] = []
        remaining = dict(groups)
        available = set(required_inputs)
        while remaining:
            eligible = [
                (domain, capabilities)
                for domain, capabilities in remaining.items()
                if (
                    {field for item in capabilities for field in item.requires}
                    - {field for item in capabilities for field in item.provides}
                ).issubset(available)
            ]
            choices = eligible or list(remaining.items())
            choices.sort(
                key=lambda item: (
                    -len(
                        {field for capability in item[1] for field in capability.provides}
                        & set(required_outputs)
                    ),
                    item[0],
                )
            )
            domain, capabilities = choices[0]
            ordered_groups.append((domain, capabilities))
            available.update(field for item in capabilities for field in item.provides)
            remaining.pop(domain)
        blocks: list[BlueprintBlock] = []
        for index, (domain, capabilities) in enumerate(ordered_groups[:12]):
            produced = sorted({field for item in capabilities for field in item.provides})
            required = sorted(
                {field for item in capabilities for field in item.requires} - set(produced)
            )
            blocks.append(
                BlueprintBlock(
                    id=_stable_id(domain or f"block_{index + 1}"),
                    display_name=(
                        _localized_capability_display_name(capabilities[0]).split("·", 1)[0]
                        if capabilities
                        else f"{domain.title()} 业务处理"
                    ),
                    goal=f"使用 {domain} 领域能力完成相关业务目标",
                    required_inputs=required,
                    required_outputs=produced,
                    capability_scope=sorted(item.id for item in capabilities),
                )
            )
        edges = [
            BlueprintEdge(source=source.id, target=target.id) for source, target in pairwise(blocks)
        ]
        return SolutionBlueprint(
            id=f"{_stable_id(requirement.business_goal, dotted=True)}.blueprint",
            version=solution_version,
            name=_workflow_display_name(requirement.business_goal),
            description="由已注册原子能力按领域和输入输出依赖生成的父业务图",
            required_inputs=required_inputs,
            required_outputs=required_outputs,
            blocks=blocks,
            edges=edges,
        )

    async def recommend_next(
        self,
        *,
        requirement: RequirementSpec,
        block: BlueprintBlock,
        draft: BlockSubgraphDraft,
        rejected_candidate_ids: Sequence[str] = (),
    ) -> list[NextNodeCandidate]:
        available = self.available_fields(block, draft)
        target = set(block.required_outputs)
        used = {(node.capability.id, node.capability.version) for node in draft.nodes}
        rejected = set(rejected_candidate_ids)
        query_terms = _terms(" ".join([requirement.business_goal, block.goal, block.description]))
        scored: list[tuple[float, CapabilityManifest, list[str], list[str]]] = []
        for capability in self.catalog.all():
            candidate_id = _candidate_id(capability)
            if candidate_id in rejected:
                continue
            if capability.status not in {CapabilityStatus.VERIFIED, CapabilityStatus.STABLE}:
                continue
            if capability.kind is CapabilityKind.EVALUATOR:
                continue
            if capability.id == "control.dynamic-agent":
                continue
            if block.capability_scope and capability.id not in block.capability_scope:
                continue
            if (capability.id, capability.version) in used:
                continue
            missing = sorted(set(capability.requires) - available)
            new_fields = set(capability.provides) - available
            if missing or not new_fields:
                continue
            covered = sorted(target & set(capability.provides))
            coverage = len(covered) / max(len(target), 1)
            relevance = _overlap(query_terms, _terms(_capability_corpus(capability)))
            novelty = len(new_fields) / max(len(capability.provides), 1)
            reliability = self.reliability.get(capability.id, 0.5)
            reachable = 1.0 if target.issubset(available | set(capability.provides)) else 0.5
            penalty = 0.0
            if capability.side_effects.mode in {"write", "external"}:
                penalty += 0.1
            if capability.permissions:
                penalty += min(0.02 * len(capability.permissions), 0.1)
            score = (
                0.40 * coverage
                + 0.25 * relevance
                + 0.15 * novelty
                + 0.10 * reliability
                + 0.10 * reachable
                - penalty
            )
            scored.append((max(score, 0.0), capability, covered, missing))
        scored.sort(key=lambda item: (-item[0], item[1].id, item[1].version))
        top = scored[:5]
        ordered, ranking_mode, reasons = await self._rerank_capabilities(block, top)
        candidates: list[NextNodeCandidate] = []
        by_key = {(item[1].id, item[1].version): item for item in top}
        for rank, capability in enumerate(ordered, start=1):
            score, _, covered, missing = by_key[(capability.id, capability.version)]
            candidate_id = _candidate_id(capability)
            candidates.append(
                NextNodeCandidate(
                    candidate_id=candidate_id,
                    capability=capability_ref(capability),
                    display_name=_localized_capability_display_name(capability),
                    greedy_score=round(score, 6),
                    final_rank=rank,
                    ranking_mode=ranking_mode,
                    reason=reasons.get(
                        candidate_id,
                        f"可新增字段 {', '.join(capability.provides) or '无'}",
                    ),
                    requires=capability.requires,
                    provides=capability.provides,
                    covered_outputs=covered,
                    missing_dependencies=missing,
                    warnings=(
                        [f"包含 {capability.side_effects.mode} 副作用"]
                        if capability.side_effects.mode in {"write", "external"}
                        else []
                    ),
                )
            )
        return candidates

    def propose_candidate(
        self,
        *,
        block: BlueprintBlock,
        draft: BlockSubgraphDraft,
        candidate: NextNodeCandidate,
        placement: CandidatePlacement,
        source_node_ids: Sequence[str],
        branch_paths: Sequence[BranchPathSpec] = (),
        parallel_branch_node_ids: Sequence[str] = (),
        parallel_join_target_id: str | None = None,
    ) -> BlockGraphProposal:
        capability = self.catalog.require(candidate.capability.id, candidate.capability.version)
        node_id = _unique_node_id(draft, capability.id)
        node = ManifestNode(
            id=node_id,
            capability=capability_ref(capability),
            timeout_seconds=capability.timeout_seconds,
            retry=capability.retry,
            approval=ApprovalPolicy(
                required=capability.side_effects.requires_approval,
                role="operator" if capability.side_effects.requires_approval else "Reviewer",
            ),
            allowed_capabilities=[] if capability.kind is CapabilityKind.AGENT else None,
        )
        commands: list[GraphCommand] = [AddNodeCommand(node=node)]
        edges = list(draft.edges)
        known_sources = {item.id for item in draft.nodes}
        requested_sources = list(source_node_ids)
        if not requested_sources and draft.nodes:
            outgoing = {edge.source for edge in draft.edges}
            requested_sources = sorted(node.id for node in draft.nodes if node.id not in outgoing)
        if set(requested_sources) - known_sources:
            raise ValueError("candidate placement references unknown source nodes")
        if placement is CandidatePlacement.AFTER:
            for source in requested_sources:
                edge = ManifestEdge(source=source, target=node_id)
                edges.append(edge)
                commands.append(ConnectNodesCommand(edge=edge))
        elif placement is CandidatePlacement.BRANCH:
            if len(requested_sources) != 1:
                raise ValueError("conditional placement requires exactly one fork source")
            paths = list(branch_paths)
            if len(paths) < 2:
                raise ValueError("conditional branches must be submitted as a complete group")
            source = requested_sources[0]
            existing_outgoing = [edge for edge in edges if edge.source == source]
            edges = [edge for edge in edges if edge.source != source]
            commands.extend(
                DisconnectNodesCommand(source=edge.source, target=edge.target)
                for edge in existing_outgoing
            )
            for path in paths:
                target = node_id if path.target_node_id == "$candidate" else path.target_node_id
                if target != node_id and target not in known_sources:
                    raise ValueError("conditional branch references an unknown target node")
                edge = ManifestEdge(source=source, target=target, condition=path.condition)
                edges.append(edge)
                commands.append(ConnectNodesCommand(edge=edge))
        else:
            if len(requested_sources) != 1:
                raise ValueError("parallel placement requires exactly one fork source")
            source = requested_sources[0]
            branch_targets = [*parallel_branch_node_ids, node_id]
            if len(branch_targets) < 2 or len(branch_targets) != len(set(branch_targets)):
                raise ValueError("parallel placement requires at least two unique branches")
            if set(parallel_branch_node_ids) - known_sources:
                raise ValueError("parallel placement references an unknown branch node")
            if parallel_join_target_id is None or parallel_join_target_id not in known_sources:
                raise ValueError("parallel placement requires a known AND join target")
            if parallel_join_target_id in branch_targets:
                raise ValueError("the AND join target cannot also be a parallel branch")
            group_id = f"parallel_{source}_{node_id}"
            for target in branch_targets:
                fork_edge = ManifestEdge(source=source, target=target)
                join_edge = ManifestEdge(source=target, target=parallel_join_target_id)
                for edge in (fork_edge, join_edge):
                    if edge not in edges:
                        edges.append(edge)
                        commands.append(ConnectNodesCommand(edge=edge))
            commands.append(
                CreateAndJoinCommand(
                    parallel_group_id=group_id,
                    source_node_ids=branch_targets,
                    target_node_id=parallel_join_target_id,
                )
            )
        candidate_draft = draft.model_copy(
            update={
                "revision": draft.revision,
                "nodes": [*draft.nodes, node],
                "edges": edges,
                "start_nodes": draft.start_nodes or [node_id],
                "target_fields": block.required_outputs,
                "and_joins": [
                    *draft.and_joins,
                    *(
                        [
                            AndJoinSpec(
                                id=f"join_{node_id}",
                                parallel_group_id=f"parallel_{requested_sources[0]}_{node_id}",
                                source_ids=[*parallel_branch_node_ids, node_id],
                                target_id=parallel_join_target_id,
                            )
                        ]
                        if placement is CandidatePlacement.PARALLEL
                        and parallel_join_target_id is not None
                        else []
                    ),
                ],
            }
        )
        validation = self.block_validator.validate(
            candidate_draft,
            initial_fields=block.required_inputs,
        )
        return BlockGraphProposal(
            proposal_id=str(uuid4()),
            block_id=block.id,
            base_revision=draft.revision,
            commands=commands,
            candidate=candidate_draft,
            change_summary=[f"增加原子能力 {capability.display_name or capability.id}"],
            validation=validation,
        )

    def available_fields(self, block: BlueprintBlock, draft: BlockSubgraphDraft) -> set[str]:
        available = set(block.required_inputs)
        for node in draft.nodes:
            capability = self.catalog.require(node.capability.id, node.capability.version)
            available.update(capability.provides)
        return available

    async def _rerank_blueprints(
        self,
        requirement: RequirementSpec,
        candidates: list[SolutionBlueprint],
    ) -> tuple[list[SolutionBlueprint], str, dict[str, str]]:
        compact: list[dict[str, Any]] = [
            {
                "candidate_id": item.id,
                "blocks": [
                    {
                        "id": block.id,
                        "goal": block.goal,
                        "required_inputs": block.required_inputs,
                        "required_outputs": block.required_outputs,
                    }
                    for block in item.blocks
                ],
            }
            for item in candidates
        ]
        return await self._closed_set_rerank(
            goal=requirement.business_goal,
            candidates=candidates,
            compact=compact,
            ids=[item.id for item in candidates],
        )

    async def _rerank_capabilities(
        self,
        block: BlueprintBlock,
        scored: list[tuple[float, CapabilityManifest, list[str], list[str]]],
    ) -> tuple[list[CapabilityManifest], str, dict[str, str]]:
        candidates = [item[1] for item in scored]
        compact: list[dict[str, Any]] = [
            {
                "candidate_id": _candidate_id(item),
                "display_name": item.display_name,
                "requires": item.requires,
                "provides": item.provides,
                "greedy_score": scored[index][0],
            }
            for index, item in enumerate(candidates)
        ]
        return await self._closed_set_rerank(
            goal=block.goal,
            candidates=candidates,
            compact=compact,
            ids=[_candidate_id(item) for item in candidates],
        )

    async def _closed_set_rerank(
        self,
        *,
        goal: str,
        candidates: list[ConstructionCandidateT],
        compact: list[dict[str, Any]],
        ids: list[str],
    ) -> tuple[list[ConstructionCandidateT], str, dict[str, str]]:
        rerank = getattr(self.model, "rerank_candidates", None)
        if rerank is None or not candidates:
            return candidates, "greedy", {}
        try:
            ranking = await rerank(goal=goal, candidates=compact)
            ordered_ids = list(ranking.ordered_candidate_ids)
            if len(ordered_ids) != len(ids) or set(ordered_ids) != set(ids):
                raise ValueError("model changed the closed candidate set")
            by_id = dict(zip(ids, candidates, strict=True))
            return [by_id[item] for item in ordered_ids], "model", dict(ranking.reasons)
        except Exception:
            return candidates, "model_fallback", {}


class BlueprintCompiler:
    def __init__(self, catalog: CapabilityCatalog) -> None:
        self.catalog = catalog
        self.validator = AlgorithmManifestValidator(catalog)

    def compile(
        self,
        *,
        blueprint: SolutionBlueprint,
        drafts: Sequence[BlockSubgraphDraft],
        level: ValidationLevel = ValidationLevel.RELEASE,
    ) -> SolutionManifest:
        draft_by_block = {draft.block_id: draft for draft in drafts}
        missing = [block.id for block in blueprint.blocks if block.id not in draft_by_block]
        empty = [block_id for block_id, draft in draft_by_block.items() if not draft.nodes]
        if missing or empty:
            raise ValueError(f"cannot compile unconfigured blocks: {sorted(set(missing + empty))}")
        nodes = [node for block in blueprint.blocks for node in draft_by_block[block.id].nodes]
        node_ids = [node.id for node in nodes]
        if len(node_ids) != len(set(node_ids)):
            raise ValueError("an atomic node may belong to only one blueprint block")
        if len(nodes) > 30:
            raise ValueError("compiled manifest exceeds the 30 node limit")
        edges = [edge for block in blueprint.blocks for edge in draft_by_block[block.id].edges]
        incoming_blocks = {edge.target for edge in blueprint.edges}
        start_nodes = [
            node_id
            for block in blueprint.blocks
            if block.id not in incoming_blocks
            for node_id in draft_by_block[block.id].start_nodes
        ]
        for edge in blueprint.edges:
            source_draft = draft_by_block[edge.source]
            target_draft = draft_by_block[edge.target]
            terminals = _terminal_nodes(source_draft)
            for source in terminals:
                for target in target_draft.start_nodes:
                    edges.append(
                        ManifestEdge(
                            source=source,
                            target=target,
                            condition=(
                                edge.condition
                                if edge.kind is BlueprintEdgeKind.CONDITIONAL
                                else None
                            ),
                        )
                    )
        for join in blueprint.and_joins:
            target_draft = draft_by_block[join.target_id]
            for source_block_id in join.source_ids:
                for source in _terminal_nodes(draft_by_block[source_block_id]):
                    for target in target_draft.start_nodes:
                        manifest_join_edge = ManifestEdge(source=source, target=target)
                        if manifest_join_edge not in edges:
                            edges.append(manifest_join_edge)
        manifest = SolutionManifest(
            id=blueprint.id.removesuffix(".blueprint"),
            version=blueprint.version,
            name=blueprint.name,
            description=blueprint.description,
            entrypoints=[
                ManifestEntrypoint(
                    name="main",
                    input_schema_ref="schemas/generic-structured-input.v1.json",
                    output_schema_ref="schemas/generic-structured-output.v1.json",
                    start_nodes=sorted(set(start_nodes)),
                )
            ],
            nodes=nodes,
            edges=edges,
            business_blocks=[
                BusinessBlockSpec(
                    id=block.id,
                    display_name=block.display_name,
                    goal=block.goal,
                    description=block.description,
                    node_ids=[node.id for node in draft_by_block[block.id].nodes],
                )
                for block in blueprint.blocks
            ],
        )
        self.validator.validate(
            manifest,
            level=level,
            required_outputs=blueprint.required_outputs,
        )
        return manifest


def _blueprint_from_manifest(
    manifest: SolutionManifest,
    *,
    requirement: RequirementSpec,
    solution_version: str,
    catalog: CapabilityCatalog,
) -> SolutionBlueprint:
    node_by_id = {node.id: node for node in manifest.nodes}
    block_by_node = {
        node_id: block for block in manifest.business_blocks for node_id in block.node_ids
    }
    # Interface inference follows the registered capability schemas and the seed's
    # internal edge order; capability scope remains the stable IDs from the manifest.
    blocks: list[BlueprintBlock] = []
    for block in manifest.business_blocks:
        display_name, goal, description = _localized_business_block_copy(block)
        block_node_ids = [node_id for node_id in block.node_ids if node_id in node_by_id]
        capabilities = [
            catalog.require(
                node_by_id[node_id].capability.id,
                node_by_id[node_id].capability.version,
            )
            for node_id in block_node_ids
        ]
        required, produced = _infer_block_interface(
            node_ids=block_node_ids,
            node_by_id=node_by_id,
            edges=manifest.edges,
            catalog=catalog,
        )
        blocks.append(
            BlueprintBlock(
                id=block.id,
                display_name=display_name,
                goal=goal,
                description=description,
                required_inputs=sorted(required),
                required_outputs=sorted(produced),
                capability_scope=sorted(capability.id for capability in capabilities),
            )
        )
    seen: set[tuple[str, str]] = set()
    edges: list[BlueprintEdge] = []
    for edge in manifest.edges:
        source_block = block_by_node.get(edge.source)
        target_block = block_by_node.get(edge.target)
        if source_block is None or target_block is None or source_block.id == target_block.id:
            continue
        key = (source_block.id, target_block.id)
        if key in seen:
            continue
        seen.add(key)
        edges.append(BlueprintEdge(source=key[0], target=key[1]))
    return SolutionBlueprint(
        id=f"{manifest.id}.blueprint",
        version=solution_version,
        name=_workflow_display_name(requirement.business_goal),
        description="基于高质量历史流程模板生成的父级业务流程。",
        required_inputs=sorted(
            set(_required_fields(requirement.input_schema))
            | {
                field
                for block in blocks
                if not any(edge.target == block.id for edge in edges)
                for field in block.required_inputs
            }
        ),
        required_outputs=_required_fields(requirement.output_schema),
        blocks=blocks,
        edges=edges,
    )


def _infer_block_interface(
    *,
    node_ids: Sequence[str],
    node_by_id: Mapping[str, ManifestNode],
    edges: Sequence[ManifestEdge],
    catalog: CapabilityCatalog,
) -> tuple[set[str], set[str]]:
    """Infer block inputs without hiding fields consumed before they are produced.

    A plain ``all requires - all provides`` calculation is incorrect when an
    atomic capability reads and then rewrites a state field. Such a field must
    still be supplied at the block boundary for the first node to be eligible.
    """

    ordered_ids = [node_id for node_id in node_ids if node_id in node_by_id]
    known = set(ordered_ids)
    node_order = {node_id: index for index, node_id in enumerate(ordered_ids)}
    capabilities = {
        node_id: catalog.require(
            node_by_id[node_id].capability.id,
            node_by_id[node_id].capability.version,
        )
        for node_id in ordered_ids
    }
    incoming: dict[str, list[ManifestEdge]] = defaultdict(list)
    outgoing: dict[str, list[ManifestEdge]] = defaultdict(list)
    indegree = {node_id: 0 for node_id in ordered_ids}
    for edge in edges:
        if edge.source not in known or edge.target not in known:
            continue
        incoming[edge.target].append(edge)
        outgoing[edge.source].append(edge)
        indegree[edge.target] += 1

    queue = deque(
        sorted(
            (node_id for node_id, degree in indegree.items() if degree == 0),
            key=node_order.__getitem__,
        )
    )
    required_inputs: set[str] = set()
    guaranteed_after: dict[str, set[str]] = {}
    while queue:
        node_id = queue.popleft()
        predecessors = incoming[node_id]
        if not predecessors:
            available: set[str] = set(required_inputs)
        else:
            states = [guaranteed_after[edge.source] for edge in predecessors]
            conditional = any(edge.condition is not None for edge in predecessors)
            available = set.intersection(*states) if conditional else set().union(*states)
            available.update(required_inputs)
        capability = capabilities[node_id]
        required_inputs.update(set(capability.requires) - available)
        guaranteed_after[node_id] = available | required_inputs | set(capability.provides)
        for edge in outgoing[node_id]:
            indegree[edge.target] -= 1
            if indegree[edge.target] == 0:
                queue.append(edge.target)
        queue = deque(sorted(queue, key=node_order.__getitem__))

    produced_outputs = {
        field for capability in capabilities.values() for field in capability.provides
    }
    return required_inputs, produced_outputs


def capability_ref(capability: CapabilityManifest) -> CapabilityRef:
    return CapabilityRef(
        id=capability.id,
        version=capability.version,
        content_sha256=capability.content_sha256,
    )


def _required_fields(schema: Mapping[str, object]) -> list[str]:
    required = schema.get("required", [])
    return sorted(str(item) for item in required) if isinstance(required, list) else []


def _terminal_nodes(draft: BlockSubgraphDraft) -> list[str]:
    sources = {edge.source for edge in draft.edges}
    return sorted(node.id for node in draft.nodes if node.id not in sources)


def _candidate_id(capability: CapabilityManifest) -> str:
    return _stable_id(f"candidate_{capability.id}_{capability.version}")


def _unique_node_id(draft: BlockSubgraphDraft, capability_id: str) -> str:
    base = _stable_id(capability_id.replace(".", "_"))
    known = {node.id for node in draft.nodes}
    if base not in known:
        return base
    index = 2
    while f"{base}_{index}" in known:
        index += 1
    return f"{base}_{index}"


def _stable_id(value: str, *, dotted: bool = False) -> str:
    pattern = r"[^a-z0-9._-]+" if dotted else r"[^a-z0-9_-]+"
    normalized = re.sub(pattern, "_", value.lower()).strip("_.-")
    if not normalized or not normalized[0].isalpha():
        normalized = f"workflow_{normalized}"
    return normalized[:120]


def _terms(text: str) -> set[str]:
    lowered = text.lower()
    latin = set(re.findall(r"[a-z0-9_.-]{2,}", lowered))
    chinese_runs = re.findall(r"[\u4e00-\u9fff]+", lowered)
    chinese = {
        run[index : index + 2] for run in chinese_runs for index in range(max(len(run) - 1, 1))
    }
    return latin | chinese


def _overlap(left: set[str], right: set[str]) -> float:
    return len(left & right) / max(len(left | right), 1)


def _capability_corpus(capability: CapabilityManifest) -> str:
    localized = [
        text
        for item in capability.i18n.values()
        for text in [item.display_name, item.description, *item.business_examples]
    ]
    return " ".join(
        [
            capability.id,
            capability.display_name,
            capability.description,
            *capability.tags,
            *capability.business_examples,
            *capability.requires,
            *capability.provides,
            *localized,
        ]
    )


def _localized_capability_display_name(
    capability: CapabilityManifest,
    *,
    locale: str = "zh-CN",
) -> str:
    localized = capability.i18n.get(locale)
    if localized is not None:
        return localized.display_name
    return capability.display_name or capability.id


def _localized_business_block_copy(
    block: BusinessBlockSpec,
    *,
    locale: str = "zh-CN",
) -> tuple[str, str, str]:
    localized = block.i18n.get(locale)
    if localized is None:
        return (
            block.display_name,
            block.goal or block.display_name,
            block.description,
        )
    return (
        localized.display_name,
        localized.goal or localized.display_name,
        localized.description,
    )


def _template_intent_bonus(goal: str, manifest: SolutionManifest) -> float:
    normalized = goal.lower()
    template_text = " ".join(
        [manifest.id, manifest.name, *(block.id for block in manifest.business_blocks)]
    ).lower()
    paper_intent = any(marker in normalized for marker in ("论文", "文献", "paper"))
    acquisition_intent = any(
        marker in normalized
        for marker in ("下载", "检索", "搜索", "爬取", "获取", "download", "search")
    )
    analysis_intent = any(marker in normalized for marker in ("分析", "解析", "知识", "analysis"))
    if paper_intent and acquisition_intent and "literature" in template_text:
        return 2.0
    excludes_knowledge = any(
        marker in normalized for marker in ("不包含知识", "不要知识", "只需要结构", "仅结构")
    )
    if paper_intent and analysis_intent:
        if excludes_knowledge and "section" in template_text:
            return 3.0
        if not excludes_knowledge and "paper-analysis-standard" in template_text:
            return 1.5
        if "paper" in template_text:
            return 1.0
    return 0.0


def _workflow_display_name(goal: str, *, limit: int = 28) -> str:
    first_line = goal.strip().splitlines()[0] if goal.strip() else "业务处理"
    normalized = re.sub(r"^业务目标\s*[:：]\s*", "", first_line).strip()
    lowered = normalized.lower()
    paper_intent = any(marker in lowered for marker in ("论文", "文献", "paper"))
    acquisition_intent = any(
        marker in lowered
        for marker in ("下载", "检索", "搜索", "爬取", "获取", "download", "search")
    )
    analysis_intent = any(
        marker in lowered for marker in ("分析", "解析", "知识", "证据", "analysis")
    )
    if paper_intent and acquisition_intent and analysis_intent:
        return "文献获取与论文分析"
    if paper_intent and analysis_intent:
        return "论文分析与知识构建"
    if paper_intent and acquisition_intent:
        return "文献检索与下载"
    characters = list(normalized or "业务处理")
    concise = "".join(characters[:limit])
    if len(characters) > limit:
        concise += "…"
    return concise if concise.endswith("流程") else f"{concise}流程"


def _is_literature_acquisition_goal(goal: str) -> bool:
    normalized = goal.lower()
    return any(marker in normalized for marker in ("论文", "文献", "paper")) and any(
        marker in normalized
        for marker in ("下载", "检索", "搜索", "爬取", "获取", "download", "search")
    )


def construction_readiness() -> RequirementReadinessReport:
    return RequirementReadinessReport(
        ready_for_draft=True,
        ready_for_test=False,
        ready_for_release=False,
        test_gaps=["complete and confirm every blueprint block"],
        release_gaps=["compile and validate the final SolutionManifest"],
    )


def migrate_manifest_design(
    *,
    manifest: SolutionManifest,
    requirement: RequirementSpec,
    catalog: CapabilityCatalog,
) -> tuple[SolutionBlueprint, list[BlockSubgraphDraft], bool]:
    """Create deterministic design artifacts without changing the source manifest."""

    node_by_id = {node.id: node for node in manifest.nodes}
    placeholders: list[CapabilityManifest] = []
    for node in manifest.nodes:
        try:
            catalog.require(node.capability.id, node.capability.version)
        except KeyError:
            placeholders.append(
                CapabilityManifest(
                    id=node.capability.id,
                    version=node.capability.version,
                    owner="legacy-migration",
                    kind=CapabilityKind.TOOL,
                    status=CapabilityStatus.DEPRECATED,
                    display_name=node.capability.id,
                    description="迁移时目录中已不存在的历史能力占位信息",
                    input_schema={"type": "object", "properties": {}},
                    output_schema={"type": "object", "properties": {}},
                    executor_ref=f"legacy:{node.capability.id}",
                )
            )
    migration_catalog = CapabilityCatalog([*catalog.all(), *placeholders])
    memberships: list[tuple[str, str, str, str, list[str]]] = (
        [
            (
                block.id,
                _localized_business_block_copy(block)[0],
                _localized_business_block_copy(block)[1],
                _localized_business_block_copy(block)[2],
                list(block.node_ids),
            )
            for block in manifest.business_blocks
        ]
        if manifest.business_blocks
        else _legacy_memberships(manifest, migration_catalog)
    )
    assigned = {node_id for *_, node_ids in memberships for node_id in node_ids}
    unassigned = sorted(set(node_by_id) - assigned)
    if unassigned:
        memberships.append(
            (
                "legacy_unassigned" if memberships else "legacy_workflow",
                "待整理的历史流程" if memberships else "历史流程",
                "保留迁移前的原子能力与连接关系",
                "由一次性迁移生成，请在后续设计中确认业务边界。",
                unassigned,
            )
        )
    if not memberships:
        raise ValueError("cannot migrate a manifest without nodes")
    block_by_node = {
        node_id: block_id for block_id, *_, node_ids in memberships for node_id in node_ids
    }
    blocks: list[BlueprintBlock] = []
    drafts: list[BlockSubgraphDraft] = []
    needs_review = bool(placeholders)
    draft_validator = BlockDraftValidator(migration_catalog)
    for block_id, display_name, goal, description, node_ids in memberships:
        capabilities = [
            migration_catalog.require(
                node_by_id[node_id].capability.id,
                node_by_id[node_id].capability.version,
            )
            for node_id in node_ids
        ]
        internal_edges = [
            edge for edge in manifest.edges if edge.source in node_ids and edge.target in node_ids
        ]
        required, produced = _infer_block_interface(
            node_ids=node_ids,
            node_by_id=node_by_id,
            edges=internal_edges,
            catalog=migration_catalog,
        )
        internal_targets = {edge.target for edge in internal_edges}
        draft = BlockSubgraphDraft(
            block_id=block_id,
            revision=1,
            nodes=[node_by_id[node_id] for node_id in node_ids],
            edges=internal_edges,
            start_nodes=sorted(set(node_ids) - internal_targets),
            target_fields=sorted(produced),
        )
        validation = draft_validator.validate(
            draft,
            initial_fields=sorted(required | set(_required_fields(requirement.input_schema))),
            complete=True,
        )
        status = (
            BlueprintBlockStatus.CONFIRMED if validation.valid else BlueprintBlockStatus.AFFECTED
        )
        needs_review = needs_review or not validation.valid
        blocks.append(
            BlueprintBlock(
                id=block_id,
                display_name=display_name,
                goal=goal,
                description=description,
                required_inputs=sorted(required),
                required_outputs=sorted(produced),
                capability_scope=sorted(capability.id for capability in capabilities),
                status=status,
                child_graph_revision=1,
            )
        )
        drafts.append(draft)
    seen_edges: set[tuple[str, str, str]] = set()
    blueprint_edges: list[BlueprintEdge] = []
    for edge in manifest.edges:
        source = block_by_node.get(edge.source)
        target = block_by_node.get(edge.target)
        if source is None or target is None or source == target:
            continue
        kind = (
            BlueprintEdgeKind.CONDITIONAL
            if edge.condition is not None
            else BlueprintEdgeKind.SERIAL
        )
        key = (source, target, kind)
        if key in seen_edges:
            continue
        seen_edges.add(key)
        if kind is BlueprintEdgeKind.CONDITIONAL:
            # Historical manifests do not carry branch-group IDs. A group is reconstructed
            # per source; invalid/incomplete groups remain visible as NEEDS_REVIEW.
            group_id = f"legacy_branch_{source}"
            assert edge.condition is not None
            is_default = edge.condition.operator is ConditionOperator.ALWAYS
            blueprint_edges.append(
                BlueprintEdge(
                    source=source,
                    target=target,
                    kind=kind,
                    branch_group_id=group_id,
                    condition=edge.condition,
                    is_default=is_default,
                )
            )
        else:
            blueprint_edges.append(BlueprintEdge(source=source, target=target))
    try:
        blueprint = SolutionBlueprint(
            id=f"{manifest.id}.blueprint",
            version=manifest.version,
            name=manifest.name,
            description=manifest.description,
            required_inputs=_required_fields(requirement.input_schema),
            required_outputs=_required_fields(requirement.output_schema),
            blocks=blocks,
            edges=blueprint_edges,
        )
        interface_validation = BlueprintValidator().validate(blueprint)
        needs_review = needs_review or not interface_validation.report.valid
    except ValueError:
        # Preserve all migrated blocks if legacy conditional metadata cannot form a complete
        # branch group. Removing those parent edges is safer than inventing routing semantics.
        blueprint = SolutionBlueprint(
            id=f"{manifest.id}.blueprint",
            version=manifest.version,
            name=manifest.name,
            description=manifest.description,
            required_inputs=_required_fields(requirement.input_schema),
            required_outputs=_required_fields(requirement.output_schema),
            blocks=[
                block.model_copy(update={"status": BlueprintBlockStatus.AFFECTED})
                for block in blocks
            ],
            edges=[edge for edge in blueprint_edges if edge.kind is BlueprintEdgeKind.SERIAL],
        )
        needs_review = True
    return blueprint, drafts, needs_review


def _legacy_memberships(
    manifest: SolutionManifest,
    catalog: CapabilityCatalog,
) -> list[tuple[str, str, str, str, list[str]]]:
    """Cluster a legacy graph by dependency connectivity, with stable domain labels."""

    node_ids = {node.id for node in manifest.nodes}
    adjacency: dict[str, set[str]] = {node_id: set() for node_id in node_ids}
    for edge in manifest.edges:
        adjacency[edge.source].add(edge.target)
        adjacency[edge.target].add(edge.source)
    components: list[list[str]] = []
    remaining = set(node_ids)
    while remaining:
        start = min(remaining)
        queue = deque([start])
        component: set[str] = set()
        while queue:
            node_id = queue.popleft()
            if node_id in component:
                continue
            component.add(node_id)
            queue.extend(sorted(adjacency[node_id] - component))
        remaining.difference_update(component)
        components.append(sorted(component))
    if len(components) == 1:
        return [
            (
                "legacy_workflow",
                "历史流程",
                "保留迁移前的原子能力与连接关系",
                "依赖图无法安全拆分，迁移为单个业务块。",
                components[0],
            )
        ]
    node_by_id = {node.id: node for node in manifest.nodes}
    memberships: list[tuple[str, str, str, str, list[str]]] = []
    used_ids: set[str] = set()
    for index, connected_component in enumerate(components, start=1):
        domains = sorted(
            {
                catalog.require(
                    node_by_id[node_id].capability.id,
                    node_by_id[node_id].capability.version,
                ).id.split(".", 1)[0]
                for node_id in connected_component
            }
        )
        domain = domains[0] if len(domains) == 1 else f"group_{index}"
        base_id = _stable_id(f"legacy_{domain}")
        block_id = base_id
        suffix = 2
        while block_id in used_ids:
            block_id = f"{base_id}_{suffix}"
            suffix += 1
        used_ids.add(block_id)
        memberships.append(
            (
                block_id,
                f"历史流程 · {domain}",
                f"保留 {domain} 相关的历史能力与依赖",
                "按依赖连通分量和能力领域确定性迁移。",
                connected_component,
            )
        )
    return memberships
