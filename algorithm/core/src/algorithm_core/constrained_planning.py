from __future__ import annotations

import re
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Mapping, Protocol

from agent_contracts import (
    CapabilityKind,
    CapabilityManifest,
    CapabilityRef,
    GoalDAG,
    GoalNode,
    GraphOperation,
    GraphSignature,
    PlanCandidate,
    RequirementDelta,
    RequirementSpec,
    RetrievalExplanation,
    SolutionManifest,
)
from agent_contracts.base import JsonObject
from agent_contracts.solutions import ManifestEdge, ManifestEntrypoint, ManifestNode
from packaging.specifiers import SpecifierSet
from packaging.version import Version

from algorithm_core.catalog import CapabilityCatalog
from algorithm_core.validation import AlgorithmManifestValidator, ManifestValidationError


class EmbeddingProvider(Protocol):
    """Optional semantic retrieval seam.

    The first release deliberately has no vector-store dependency. A Postgres
    adapter or an external embedding service can implement this protocol later
    without changing the planner's contract.
    """

    def similarity(self, query: str, document: str) -> float: ...


@dataclass(frozen=True)
class RetrievalContext:
    workspace_id: str | None
    permissions: frozenset[str] = frozenset()
    runtime_version: str = "1.0.0"
    allow_side_effects: bool = False
    allow_approval: bool = True


@dataclass(frozen=True)
class RetrievedCapability:
    capability: CapabilityManifest
    score: float
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class RetrievedGraph:
    manifest: SolutionManifest
    signature: GraphSignature
    score: float
    is_subgraph: bool
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class PlanningResult:
    requirement_delta: RequirementDelta
    goal_dag: GoalDAG
    recommended: PlanCandidate | None
    alternatives: list[PlanCandidate]
    retrieval_explanations: list[RetrievalExplanation]


class HybridRetriever:
    """Metadata-safe lexical retrieval with an optional semantic score.

    This is intentionally pure and deterministic. Persistence adapters can feed
    it PostgreSQL FTS candidates while unit tests can use the in-memory catalog.
    """

    def __init__(self, catalog: CapabilityCatalog, *, embedding: EmbeddingProvider | None = None) -> None:
        self.catalog = catalog
        self.embedding = embedding

    def capabilities(
        self,
        *,
        query: str,
        required_outputs: set[str],
        context: RetrievalContext,
        limit: int = 20,
    ) -> list[RetrievedCapability]:
        query_terms = _terms(query)
        results: list[RetrievedCapability] = []
        for capability in self.catalog.all():
            if not _capability_allowed(capability, context):
                continue
            document = _capability_document(capability)
            document_terms = _terms(document)
            lexical = _jaccard(query_terms, document_terms)
            output_score = _overlap(required_outputs, set(capability.provides))
            semantic = self.embedding.similarity(query, document) if self.embedding else 0.0
            score = 0.55 * lexical + 0.35 * output_score + 0.10 * semantic
            reasons: list[str] = []
            if lexical:
                reasons.append("业务目标与能力描述匹配")
            if output_score:
                reasons.append("可产生目标输出字段")
            if semantic:
                reasons.append("语义检索相似")
            if score > 0 or not query_terms:
                results.append(RetrievedCapability(capability, score, tuple(reasons)))
        results.sort(key=lambda item: (-item.score, item.capability.id, Version(item.capability.version)))
        return results[:limit]

    def graphs(
        self,
        *,
        query: str,
        required_outputs: set[str],
        manifests: list[SolutionManifest],
        context: RetrievalContext,
        reliability_overrides: Mapping[str, float] | None = None,
        limit: int = 20,
    ) -> list[RetrievedGraph]:
        query_terms = _terms(query)
        results: list[RetrievedGraph] = []
        for manifest in manifests:
            if not _manifest_allowed(manifest, self.catalog, context):
                continue
            signature = graph_signature(manifest, self.catalog)
            reliability_key = f"{manifest.id}@{manifest.version}"
            if reliability_overrides and (
                reliability_key in reliability_overrides or manifest.id in reliability_overrides
            ):
                signature = signature.model_copy(
                    update={
                        "reliability": (
                            reliability_overrides[reliability_key]
                            if reliability_key in reliability_overrides
                            else reliability_overrides[manifest.id]
                        )
                    }
                )
            document = " ".join(
                [
                    manifest.name,
                    manifest.description,
                    *signature.domains,
                    *signature.intents,
                    *signature.capability_ids,
                    *signature.output_fields,
                ]
            )
            lexical = _jaccard(query_terms, _terms(document))
            output_score = _overlap(required_outputs, set(signature.output_fields))
            reuse_score = signature.reliability
            score = 0.45 * lexical + 0.30 * output_score + 0.25 * reuse_score
            if score <= 0 and query_terms:
                continue
            reasons = []
            if lexical:
                reasons.append("历史流程与当前业务目标匹配")
            if output_score:
                reasons.append("历史流程覆盖目标输出")
            if signature.reliability > 0.5:
                reasons.append("历史运行可靠性较高")
            results.append(
                RetrievedGraph(
                    manifest=manifest,
                    signature=signature,
                    score=score,
                    is_subgraph=False,
                    reasons=tuple(reasons),
                )
            )
            subgraph = extract_reusable_subgraph(manifest, required_outputs, self.catalog)
            if subgraph is not None and subgraph != manifest:
                results.append(
                    RetrievedGraph(
                        manifest=subgraph,
                        signature=graph_signature(subgraph, self.catalog),
                        score=score * 0.97,
                        is_subgraph=True,
                        reasons=tuple([*reasons, "已裁剪无关执行路径"]),
                    )
                )
        results.sort(
            key=lambda item: (
                -item.score,
                item.is_subgraph,
                item.manifest.id,
                Version(item.manifest.version),
            )
        )
        return results[:limit]


class ConstrainedGraphPlanner:
    """Searches constrained capability combinations instead of asking an LLM for a DAG."""

    def __init__(
        self,
        catalog: CapabilityCatalog,
        *,
        runtime_version: str = "1.0.0",
        beam_width: int = 20,
        embedding: EmbeddingProvider | None = None,
        reliability_overrides: Mapping[str, float] | None = None,
    ) -> None:
        self.catalog = catalog
        self.runtime_version = runtime_version
        self.beam_width = beam_width
        self.retriever = HybridRetriever(catalog, embedding=embedding)
        self.validator = AlgorithmManifestValidator(catalog)
        self.reliability_overrides = dict(reliability_overrides or {})

    def plan(
        self,
        requirement: RequirementSpec,
        *,
        solution_version: str,
        user_message: str,
        historical_manifests: list[SolutionManifest],
        historical_reliability: Mapping[str, float] | None = None,
        workspace_id: str | None,
        permissions: frozenset[str],
    ) -> PlanningResult:
        delta = requirement_delta(requirement, user_message)
        goals = goal_dag(requirement)
        required_outputs = set(delta.output_fields)
        context = RetrievalContext(
            workspace_id=workspace_id,
            permissions=permissions,
            runtime_version=self.runtime_version,
            allow_side_effects="side_effects" not in delta.excluded_actions,
            allow_approval="approval" not in delta.excluded_actions,
        )
        query = " ".join(
            [requirement.business_goal, user_message, *requirement.business_rules, *delta.constraints]
        )
        capability_hits = self.retriever.capabilities(
            query=query,
            required_outputs=required_outputs,
            context=context,
        )
        graph_hits = self.retriever.graphs(
            query=query,
            required_outputs=required_outputs,
            manifests=historical_manifests,
            context=context,
            reliability_overrides={
                **self.reliability_overrides,
                **dict(historical_reliability or {}),
            },
        )
        explanations = [
            RetrievalExplanation(
                source_type="capability",
                source_id=hit.capability.id,
                score=hit.score,
                reasons=list(hit.reasons),
            )
            for hit in capability_hits[:5]
        ] + [
            RetrievalExplanation(
                source_type="subgraph" if hit.is_subgraph else "full_graph",
                source_id=f"{hit.manifest.id}@{hit.manifest.version}",
                score=hit.score,
                reasons=list(hit.reasons),
            )
            for hit in graph_hits[:5]
        ]
        candidates = self._historical_candidates(
            graph_hits,
            required_outputs,
            max_latency_seconds=requirement.budget.max_latency_seconds,
        )
        candidates.extend(
            self._compose_candidates(
                requirement=requirement,
                solution_version=solution_version,
                capability_hits=capability_hits,
                required_outputs=required_outputs,
            )
        )
        candidates = _deduplicate_candidates(candidates)
        candidates.sort(key=lambda item: (-item.score, item.manifest.id, item.manifest.version))
        if not candidates:
            return PlanningResult(delta, goals, None, [], explanations)
        recommended = candidates[0].model_copy(update={"is_recommended": True})
        alternatives = [
            item
            for item in candidates[1:]
            if _materially_different(recommended, item)
        ][:2]
        return PlanningResult(delta, goals, recommended, alternatives, explanations)

    def _historical_candidates(
        self,
        hits: list[RetrievedGraph],
        required_outputs: set[str],
        *,
        max_latency_seconds: float | None,
    ) -> list[PlanCandidate]:
        candidates: list[PlanCandidate] = []
        for index, hit in enumerate(hits):
            if not required_outputs.issubset(set(hit.signature.output_fields)):
                continue
            if (
                max_latency_seconds is not None
                and hit.signature.estimated_latency_seconds > max_latency_seconds
            ):
                continue
            try:
                self.validator.validate(hit.manifest, required_outputs=required_outputs)
            except ManifestValidationError:
                continue
            score_breakdown = {
                "coverage": 1.0,
                "reuse": 1.0,
                "schema": 1.0,
                "reliability": hit.signature.reliability,
                "risk": 0.0,
            }
            candidates.append(
                PlanCandidate(
                    id=f"history-{index + 1}",
                    manifest=hit.manifest,
                    score=0.60 + 0.30 * hit.score + 0.10 * hit.signature.reliability,
                    score_breakdown=score_breakdown,
                    operations=[],
                    retrieval_explanations=[
                        RetrievalExplanation(
                            source_type="subgraph" if hit.is_subgraph else "full_graph",
                            source_id=f"{hit.manifest.id}@{hit.manifest.version}",
                            score=hit.score,
                            reasons=list(hit.reasons),
                        )
                    ],
                )
            )
        return candidates

    def _compose_candidates(
        self,
        *,
        requirement: RequirementSpec,
        solution_version: str,
        capability_hits: list[RetrievedCapability],
        required_outputs: set[str],
    ) -> list[PlanCandidate]:
        initial = _SearchState(available=set(_required_fields(requirement.input_schema)))
        beam = [initial]
        completed: list[_SearchState] = []
        capabilities = [
            hit
            for hit in capability_hits
            if hit.capability.kind is not CapabilityKind.EVALUATOR
            and hit.capability.id != "control.dynamic-agent"
        ]
        for _ in range(min(30, max(len(capabilities), 1))):
            next_beam: list[_SearchState] = []
            for state in beam:
                if required_outputs.issubset(state.available):
                    completed.append(state)
                    continue
                for hit in capabilities:
                    capability = hit.capability
                    key = (capability.id, capability.version)
                    if key in state.used:
                        continue
                    requires = set(capability.requires)
                    provides = set(capability.provides)
                    if not requires.issubset(state.available) or not provides - state.available:
                        continue
                    next_state = state.add(capability, hit.score)
                    max_latency = requirement.budget.max_latency_seconds
                    if max_latency is not None and next_state.latency_seconds > max_latency:
                        continue
                    next_beam.append(next_state)
            if not next_beam:
                break
            next_beam.sort(key=lambda item: (-item.heuristic(required_outputs), item.node_ids))
            beam = _deduplicate_states(next_beam)[: self.beam_width]
        completed.extend(state for state in beam if required_outputs.issubset(state.available))
        result: list[PlanCandidate] = []
        for index, state in enumerate(_deduplicate_states(completed)[: self.beam_width]):
            manifest = state.manifest(requirement, solution_version)
            try:
                self.validator.validate(manifest, required_outputs=required_outputs)
            except ManifestValidationError:
                continue
            coverage = _overlap(required_outputs, state.available)
            compatibility = 1.0
            average_retrieval = state.retrieval_score / len(state.nodes) if state.nodes else 0.0
            change_penalty = min(len(state.nodes) / 30, 1.0)
            score_breakdown = {
                "coverage": coverage,
                "reuse": 0.0,
                "schema": compatibility,
                "reliability": average_retrieval,
                "change_penalty": change_penalty,
            }
            score = (
                0.35 * coverage
                + 0.25 * compatibility
                + 0.25 * average_retrieval
                - 0.10 * change_penalty
            )
            operations = [
                GraphOperation(
                    op="insert_after",
                    target_node_id=node.id,
                    source_node_id=(manifest.nodes[index - 1].id if index else None),
                    payload={"capability": node.capability.model_dump(mode="json")},
                    reason="使用已注册能力补齐业务目标",
                )
                for index, node in enumerate(manifest.nodes)
            ] + [
                GraphOperation(
                    op="connect_nodes",
                    source_node_id=edge.source,
                    target_node_id=edge.target,
                    reason="满足下游能力的输入契约",
                )
                for edge in manifest.edges
            ]
            result.append(
                PlanCandidate(
                    id=f"compose-{index + 1}",
                    manifest=manifest,
                    score=max(score, 0),
                    score_breakdown=score_breakdown,
                    operations=operations,
                    retrieval_explanations=[
                        RetrievalExplanation(
                            source_type="capability",
                            source_id=node.capability.id,
                            score=state.node_scores[node.id],
                            reasons=["满足当前目标的数据契约"],
                        )
                        for node in manifest.nodes
                    ],
                )
            )
        return result


@dataclass
class _SearchState:
    available: set[str]
    nodes: list[ManifestNode] = field(default_factory=list)
    edges: list[ManifestEdge] = field(default_factory=list)
    used: set[tuple[str, str]] = field(default_factory=set)
    producers: dict[str, str] = field(default_factory=dict)
    retrieval_score: float = 0.0
    node_scores: dict[str, float] = field(default_factory=dict)
    latency_seconds: float = 0.0

    @property
    def node_ids(self) -> tuple[str, ...]:
        return tuple(node.id for node in self.nodes)

    def add(self, capability: CapabilityManifest, score: float) -> _SearchState:
        copied = _SearchState(
            available=set(self.available),
            nodes=list(self.nodes),
            edges=list(self.edges),
            used=set(self.used),
            producers=dict(self.producers),
            retrieval_score=self.retrieval_score,
            node_scores=dict(self.node_scores),
            latency_seconds=self.latency_seconds,
        )
        node_id = _unique_node_id(capability.id, {node.id for node in copied.nodes})
        node = ManifestNode(
            id=node_id,
            capability=CapabilityRef(
                id=capability.id,
                version=capability.version,
                content_sha256=capability.content_sha256,
            ),
            allowed_capabilities=[] if capability.kind is CapabilityKind.AGENT else None,
        )
        copied.nodes.append(node)
        for field_name in capability.requires:
            producer = copied.producers.get(field_name)
            if producer and producer != node_id:
                copied.edges.append(ManifestEdge(source=producer, target=node_id))
        copied.available.update(capability.provides)
        copied.used.add((capability.id, capability.version))
        copied.retrieval_score += score
        copied.latency_seconds += capability.execution_profile.p95_seconds
        copied.node_scores[node_id] = score
        for field_name in capability.provides:
            copied.producers[field_name] = node_id
        return copied

    def heuristic(self, targets: set[str]) -> float:
        coverage = _overlap(targets, self.available)
        return 0.8 * coverage + 0.2 * (self.retrieval_score / max(len(self.nodes), 1))

    def manifest(self, requirement: RequirementSpec, solution_version: str) -> SolutionManifest:
        produced = {edge.target for edge in self.edges}
        starts = [node.id for node in self.nodes if node.id not in produced]
        return SolutionManifest(
            id=_slug(requirement.business_goal),
            version=solution_version,
            name=requirement.business_goal[:200],
            description="Constrained workflow composed from registered capabilities",
            entrypoints=[
                ManifestEntrypoint(
                    name="default",
                    input_schema_ref="inline://requirement/input",
                    output_schema_ref="inline://requirement/output",
                    start_nodes=starts,
                )
            ],
            nodes=self.nodes,
            edges=self.edges,
        )


def requirement_delta(requirement: RequirementSpec, message: str) -> RequirementDelta:
    normalized = re.sub(r"\s+", "", message.lower())
    excluded: list[str] = []
    if any(marker in normalized for marker in ("不写入", "不要写入", "只读", "不发送", "不要发送")):
        excluded.append("side_effects")
    if any(marker in normalized for marker in ("不审批", "跳过审批", "不要审批")):
        excluded.append("approval")
    confidence = {"business_goal": 1.0 if requirement.business_goal else 0.0}
    return RequirementDelta(
        business_goal=requirement.business_goal or None,
        input_fields=_required_fields(requirement.input_schema),
        output_fields=_required_fields(requirement.output_schema),
        constraints=[*requirement.business_rules, *requirement.approval_requirements],
        excluded_actions=excluded,
        confidence=confidence,
        source_message=message,
    )


def goal_dag(requirement: RequirementSpec) -> GoalDAG:
    inputs = _required_fields(requirement.input_schema)
    outputs = _required_fields(requirement.output_schema)
    goals = [
        GoalNode(
            id=_unique_goal_id(output, index),
            description=f"生成输出：{output}",
            required_fields=inputs,
            produced_fields=[output],
        )
        for index, output in enumerate(outputs)
    ]
    return GoalDAG(goals=goals)


def graph_signature(manifest: SolutionManifest, catalog: CapabilityCatalog) -> GraphSignature:
    capabilities = [catalog.require(node.capability.id, node.capability.version) for node in manifest.nodes]
    output_fields = sorted({field for item in capabilities for field in item.provides})
    input_fields = sorted({field for item in capabilities for field in item.requires})
    side_effects = sorted({item.side_effects.mode for item in capabilities})
    domains = sorted({tag for item in capabilities for tag in item.tags})
    latency = sum(item.execution_profile.p95_seconds for item in capabilities)
    return GraphSignature(
        manifest_id=manifest.id,
        manifest_version=manifest.version,
        domains=domains,
        intents=[manifest.name, manifest.description],
        input_fields=input_fields,
        output_fields=output_fields,
        capability_ids=[item.id for item in capabilities],
        side_effect_modes=side_effects,
        estimated_latency_seconds=latency,
    )


def extract_reusable_subgraph(
    manifest: SolutionManifest,
    required_outputs: set[str],
    catalog: CapabilityCatalog,
) -> SolutionManifest | None:
    if not required_outputs:
        return None
    node_by_id = {node.id: node for node in manifest.nodes}
    producers = {
        node.id
        for node in manifest.nodes
        if required_outputs & set(catalog.require(node.capability.id, node.capability.version).provides)
    }
    if not producers:
        return None
    incoming: dict[str, set[str]] = defaultdict(set)
    for edge in manifest.edges:
        incoming[edge.target].add(edge.source)
    selected = set(producers)
    queue = deque(producers)
    while queue:
        current = queue.popleft()
        for parent in incoming[current]:
            if parent not in selected:
                selected.add(parent)
                queue.append(parent)
    nodes = [node for node in manifest.nodes if node.id in selected]
    edges = [edge for edge in manifest.edges if edge.source in selected and edge.target in selected]
    targets = {edge.target for edge in edges}
    starts = [node.id for node in nodes if node.id not in targets]
    if not starts:
        return None
    return manifest.model_copy(
        update={
            "id": f"{manifest.id}-subgraph",
            "nodes": nodes,
            "edges": edges,
            "entrypoints": [
                entry.model_copy(update={"start_nodes": starts}) for entry in manifest.entrypoints
            ],
            "business_blocks": [
                block.model_copy(update={"node_ids": [node_id for node_id in block.node_ids if node_id in selected]})
                for block in manifest.business_blocks
                if any(node_id in selected for node_id in block.node_ids)
            ],
        }
    )


def _capability_allowed(capability: CapabilityManifest, context: RetrievalContext) -> bool:
    if capability.status.value not in {"VERIFIED", "STABLE"}:
        return False
    if capability.workspace_id and capability.workspace_id != context.workspace_id:
        return False
    if not set(capability.permissions).issubset(context.permissions):
        return False
    if Version(context.runtime_version) not in SpecifierSet(capability.runtime_compatibility):
        return False
    if not context.allow_approval and capability.side_effects.requires_approval:
        return False
    return context.allow_side_effects or capability.side_effects.mode not in {"write", "external"}


def _manifest_allowed(
    manifest: SolutionManifest,
    catalog: CapabilityCatalog,
    context: RetrievalContext,
) -> bool:
    try:
        return all(
            _capability_allowed(catalog.require(node.capability.id, node.capability.version), context)
            for node in manifest.nodes
        )
    except KeyError:
        return False


def _capability_document(capability: CapabilityManifest) -> str:
    return " ".join(
        [
            capability.id,
            capability.display_name,
            capability.description,
            *capability.tags,
            *capability.business_examples,
            *capability.requires,
            *capability.provides,
        ]
    )


def _required_fields(schema: JsonObject) -> list[str]:
    required = schema.get("required", [])
    return [str(value) for value in required] if isinstance(required, list) else []


def _terms(text: str) -> set[str]:
    lowered = text.lower()
    latin = set(re.findall(r"[a-z0-9_.-]{2,}", lowered))
    chinese_runs = re.findall(r"[\u4e00-\u9fff]+", lowered)
    chinese = {run[index : index + 2] for run in chinese_runs for index in range(max(len(run) - 1, 1))}
    return latin | chinese


def _jaccard(left: set[str], right: set[str]) -> float:
    return len(left & right) / len(left | right) if left and right else 0.0


def _overlap(required: set[str], available: set[str]) -> float:
    return len(required & available) / len(required) if required else 1.0


def _unique_node_id(capability_id: str, used: set[str]) -> str:
    base = _slug(capability_id.replace(".", "-"))
    candidate = base
    index = 2
    while candidate in used:
        candidate = f"{base}-{index}"
        index += 1
    return candidate


def _unique_goal_id(field_name: str, index: int) -> str:
    return f"goal-{_slug(field_name)}-{index + 1}"


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug or "workflow"


def _deduplicate_states(states: list[_SearchState]) -> list[_SearchState]:
    deduplicated: dict[tuple[tuple[str, ...], tuple[tuple[str, str], ...]], _SearchState] = {}
    for state in states:
        key = (state.node_ids, tuple(sorted((edge.source, edge.target) for edge in state.edges)))
        current = deduplicated.get(key)
        if current is None or state.retrieval_score > current.retrieval_score:
            deduplicated[key] = state
    return list(deduplicated.values())


def _deduplicate_candidates(candidates: list[PlanCandidate]) -> list[PlanCandidate]:
    deduplicated: dict[tuple[tuple[str, ...], tuple[tuple[str, str], ...]], PlanCandidate] = {}
    for candidate in candidates:
        key = (
            tuple(node.capability.id for node in candidate.manifest.nodes),
            tuple(sorted((edge.source, edge.target) for edge in candidate.manifest.edges)),
        )
        current = deduplicated.get(key)
        if current is None or candidate.score > current.score:
            deduplicated[key] = candidate
    return list(deduplicated.values())


def _materially_different(recommended: PlanCandidate, alternative: PlanCandidate) -> bool:
    recommended_capabilities = {node.capability.id for node in recommended.manifest.nodes}
    alternative_capabilities = {node.capability.id for node in alternative.manifest.nodes}
    return recommended_capabilities != alternative_capabilities or bool(
        recommended.retrieval_explanations and alternative.retrieval_explanations
        and recommended.retrieval_explanations[0].source_type
        != alternative.retrieval_explanations[0].source_type
    )
