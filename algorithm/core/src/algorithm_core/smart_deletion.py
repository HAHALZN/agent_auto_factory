from __future__ import annotations

from collections import deque
from collections.abc import Awaitable
from copy import deepcopy
from typing import Literal

from agent_contracts import (
    CapabilityKind,
    CapabilityStatus,
    RequirementSpec,
    SmartDeleteAnalysis,
    SmartDeleteImpact,
    SmartDeleteOption,
    SmartDeleteStrategy,
    SolutionManifest,
    content_sha256,
)
from agent_contracts.base import JsonObject
from agent_contracts.solutions import (
    AddNodeCommand,
    ConnectNodesCommand,
    GraphCommand,
    ManifestEdge,
    ManifestNode,
    RemoveNodeCommand,
    ReplaceCapabilityCommand,
    UpsertBusinessBlockCommand,
)

from algorithm_core.catalog import CapabilityCatalog
from algorithm_core.editing import GraphCommandCompiler
from algorithm_core.paper_solution import build_section_paper_manifest
from algorithm_core.planning import DeletePreference
from algorithm_core.validation import AlgorithmManifestValidator, ManifestValidationError

_FIXED_BOUNDARY_CAPABILITIES = {
    "paper.normalize",
    "paper.structure-parse",
    "paper.export",
}
_PAPER_KNOWLEDGE_CAPABILITIES = {
    "paper.relation-analyze",
    "paper.extraction-build",
    "paper.knowledge-build",
    "paper.graph-build",
}
_REDUCED_PAPER_REMOVALS = {
    *_PAPER_KNOWLEDGE_CAPABILITIES,
    "paper.synthesize",
}


class SmartDeletionPlanner:
    """Generate validated graph-surgery options without letting a model mutate the graph."""

    def __init__(
        self,
        catalog: CapabilityCatalog,
        *,
        preference_model: object | None = None,
    ) -> None:
        self.catalog = catalog
        self.compiler = GraphCommandCompiler(catalog)
        self.validator = AlgorithmManifestValidator(catalog)
        self.preference_model = preference_model

    async def analyze(
        self,
        *,
        manifest: SolutionManifest,
        requirement: RequirementSpec,
        selected_node_ids: list[str],
        instruction: str,
    ) -> SmartDeleteAnalysis:
        selected = self._require_selected_nodes(manifest, selected_node_ids)
        impact = self._impact(manifest, requirement, selected)
        preference = await self._preference(
            manifest=manifest,
            selected=selected,
            impact=impact,
            instruction=instruction,
        )
        options: list[SmartDeleteOption] = []
        if not impact.protected_reasons:
            options.extend(
                self._generic_options(
                    manifest=manifest,
                    requirement=requirement,
                    selected=selected,
                    preference=preference,
                )
            )
            paper_option = self._paper_reduction_option(
                manifest=manifest,
                requirement=requirement,
                selected=selected,
                preference=preference,
            )
            if paper_option is not None:
                options.append(paper_option)
        options = self._deduplicate_and_rank(options, preference)
        return SmartDeleteAnalysis(
            instruction=instruction,
            impact=impact,
            options=options,
        )

    def _require_selected_nodes(
        self,
        manifest: SolutionManifest,
        selected_node_ids: list[str],
    ) -> list[ManifestNode]:
        if not selected_node_ids:
            raise ValueError("smart deletion requires at least one selected node")
        nodes = {node.id: node for node in manifest.nodes}
        unknown = set(selected_node_ids) - set(nodes)
        if unknown:
            raise ValueError(f"selected nodes are not in the manifest: {sorted(unknown)}")
        return [nodes[node_id] for node_id in selected_node_ids]

    def _impact(
        self,
        manifest: SolutionManifest,
        requirement: RequirementSpec,
        selected: list[ManifestNode],
    ) -> SmartDeleteImpact:
        selected_ids = {node.id for node in selected}
        node_by_id = {node.id: node for node in manifest.nodes}
        outgoing, incoming = _graph_indexes(manifest)
        direct = sorted(
            {
                target
                for node_id in selected_ids
                for target in outgoing[node_id]
                if target not in selected_ids
            }
        )
        descendants = _descendants(outgoing, selected_ids) - selected_ids
        external_inputs = _schema_fields(requirement.input_schema)
        missing_inputs: dict[str, list[str]] = {}
        for node_id, node in node_by_id.items():
            if node_id in selected_ids:
                continue
            capability = self.catalog.require(node.capability.id, node.capability.version)
            before = external_inputs | self._ancestor_outputs(
                node_id,
                incoming=incoming,
                node_by_id=node_by_id,
                excluded=set(),
            )
            after = external_inputs | self._ancestor_outputs(
                node_id,
                incoming=incoming,
                node_by_id=node_by_id,
                excluded=selected_ids,
            )
            newly_missing = sorted(
                (set(capability.requires) - after)
                - (set(capability.requires) - before)
            )
            if newly_missing:
                missing_inputs[node_id] = newly_missing
        disconnected = sorted(
            set(node_by_id)
            - selected_ids
            - _reachable_without(manifest, selected_ids)
        )
        required_outputs = _required_schema_fields(requirement.output_schema)
        remaining_outputs = {
            field
            for node in manifest.nodes
            if node.id not in selected_ids
            for field in self.catalog.require(
                node.capability.id,
                node.capability.version,
            ).provides
        }
        lost_outputs = sorted(required_outputs - remaining_outputs)
        protected_reasons: list[str] = []
        start_nodes = {
            node_id
            for entrypoint in manifest.entrypoints
            for node_id in entrypoint.start_nodes
        }
        terminal_nodes = {
            node.id for node in manifest.nodes if not outgoing[node.id]
        }
        for node in selected:
            capability = self.catalog.require(node.capability.id, node.capability.version)
            if node.id in start_nodes:
                protected_reasons.append(f"{node.id} 是流程入口，不能通过级联删除移除")
            if node.id in terminal_nodes:
                protected_reasons.append(f"{node.id} 是结果出口，必须先提供替代出口")
            if (
                node.capability.id in _FIXED_BOUNDARY_CAPABILITIES
                or capability.kind is CapabilityKind.EVALUATOR
            ):
                protected_reasons.append(
                    f"{node.id} 是平台边界节点，只允许修改开放配置"
                )
        summary = [
            f"直接影响 {len(direct)} 个下游节点",
            f"传递影响 {len(descendants)} 个节点",
        ]
        if missing_inputs:
            summary.append(f"{len(missing_inputs)} 个节点将缺少输入")
        if disconnected:
            summary.append(f"{len(disconnected)} 个节点将不可达")
        if lost_outputs:
            summary.append(f"将丢失目标输出：{', '.join(lost_outputs)}")
        if protected_reasons:
            summary.extend(protected_reasons)
        return SmartDeleteImpact(
            selected_node_ids=[node.id for node in selected],
            directly_affected_nodes=direct,
            transitively_affected_nodes=sorted(descendants),
            missing_inputs=missing_inputs,
            disconnected_nodes=disconnected,
            lost_outputs=lost_outputs,
            protected_reasons=protected_reasons,
            summary=summary,
        )

    async def _preference(
        self,
        *,
        manifest: SolutionManifest,
        selected: list[ManifestNode],
        impact: SmartDeleteImpact,
        instruction: str,
    ) -> DeletePreference:
        fallback = _preference_from_instruction(instruction)
        classify = getattr(self.preference_model, "classify_delete_preference", None)
        if not callable(classify):
            return fallback
        selected_payload = [
            {
                "node_id": node.id,
                "capability_id": node.capability.id,
                "requires": self.catalog.require(
                    node.capability.id,
                    node.capability.version,
                ).requires,
                "provides": self.catalog.require(
                    node.capability.id,
                    node.capability.version,
                ).provides,
            }
            for node in selected
        ]
        try:
            call = classify(
                instruction=instruction,
                selected_nodes=selected_payload,
                impact=impact.model_dump(mode="json"),
            )
            if not isinstance(call, Awaitable):
                return fallback
            model_preference = await call
            return DeletePreference.model_validate(model_preference)
        except Exception:
            return fallback

    def _generic_options(
        self,
        *,
        manifest: SolutionManifest,
        requirement: RequirementSpec,
        selected: list[ManifestNode],
        preference: DeletePreference,
    ) -> list[SmartDeleteOption]:
        options: list[SmartDeleteOption] = []
        selected_ids = {node.id for node in selected}
        bypass = self._bypass_commands(manifest, selected_ids)
        bypass_option = self._validated_option(
            manifest=manifest,
            requirement=requirement,
            commands=bypass,
            strategy=SmartDeleteStrategy.BYPASS,
            title="删除并自动重连",
            summary="删除所选节点，并在输入输出兼容时直接连接其上下游。",
            replacement_nodes=[],
        )
        if bypass_option is not None:
            options.append(bypass_option)

        replacement = self._replacement_option(
            manifest=manifest,
            requirement=requirement,
            selected=selected,
        )
        if replacement is not None:
            options.append(replacement)

        cascade_ids = self._cascade_removals(manifest, selected_ids)
        if cascade_ids != selected_ids and len(cascade_ids) < len(manifest.nodes):
            cascade_option = self._validated_option(
                manifest=manifest,
                requirement=requirement,
                commands=self._bypass_commands(manifest, cascade_ids),
                strategy=SmartDeleteStrategy.CASCADE_REMOVE,
                title="级联删除失效分支",
                summary=(
                    "删除所选节点，并裁剪因输入缺失而不再可执行的关联节点。"
                ),
                replacement_nodes=[],
            )
            if cascade_option is not None:
                options.append(cascade_option)
        return options

    def _bypass_commands(
        self,
        manifest: SolutionManifest,
        removed: set[str],
    ) -> list[GraphCommand]:
        predecessors = sorted(
            {
                edge.source
                for edge in manifest.edges
                if edge.target in removed and edge.source not in removed
            }
        )
        successors = sorted(
            {
                edge.target
                for edge in manifest.edges
                if edge.source in removed and edge.target not in removed
            }
        )
        commands: list[GraphCommand] = [
            RemoveNodeCommand(node_id=node.id)
            for node in manifest.nodes
            if node.id in removed
        ]
        existing = {
            (edge.source, edge.target)
            for edge in manifest.edges
            if edge.source not in removed and edge.target not in removed
        }
        for source in predecessors:
            for target in successors:
                if source == target or (source, target) in existing:
                    continue
                commands.append(
                    ConnectNodesCommand(
                        edge=ManifestEdge(source=source, target=target)
                    )
                )
        return commands

    def _replacement_option(
        self,
        *,
        manifest: SolutionManifest,
        requirement: RequirementSpec,
        selected: list[ManifestNode],
    ) -> SmartDeleteOption | None:
        if len(selected) != 1:
            return None
        node = selected[0]
        current = self.catalog.require(node.capability.id, node.capability.version)
        candidates = [
            capability
            for capability in self.catalog.all()
            if capability.id != current.id
            and capability.status in {CapabilityStatus.VERIFIED, CapabilityStatus.STABLE}
            and set(current.provides).issubset(capability.provides)
            and not any(slot.required for slot in capability.resource_slots)
        ]
        candidates.sort(
            key=lambda capability: (
                len(set(capability.requires) - set(current.requires)),
                len(set(capability.provides) - set(current.provides)),
                capability.id,
            )
        )
        for capability in candidates[:5]:
            option = self._validated_option(
                manifest=manifest,
                requirement=requirement,
                commands=[
                    ReplaceCapabilityCommand(
                        node_id=node.id,
                        capability={
                            "id": capability.id,
                            "version": capability.version,
                            "content_sha256": capability.content_sha256,
                        },
                    )
                ],
                strategy=SmartDeleteStrategy.REPLACE,
                title=f"替换为 {capability.display_name}",
                summary=(
                    f"保留节点位置和业务产出，使用 {capability.display_name} "
                    "替代当前能力。"
                ),
                replacement_nodes=[node.id],
            )
            if option is not None:
                return option
        return None

    def _cascade_removals(
        self,
        manifest: SolutionManifest,
        selected_ids: set[str],
    ) -> set[str]:
        removed = set(selected_ids)
        node_by_id = {node.id: node for node in manifest.nodes}
        _, incoming = _graph_indexes(manifest)
        while True:
            expanded = set(removed)
            for node_id, node in node_by_id.items():
                if node_id in removed:
                    continue
                capability = self.catalog.require(node.capability.id, node.capability.version)
                before = self._ancestor_outputs(
                    node_id,
                    incoming=incoming,
                    node_by_id=node_by_id,
                    excluded=set(),
                )
                after = self._ancestor_outputs(
                    node_id,
                    incoming=incoming,
                    node_by_id=node_by_id,
                    excluded=removed,
                )
                if (set(capability.requires) - after) - (
                    set(capability.requires) - before
                ):
                    expanded.add(node_id)
            if expanded == removed:
                return removed
            removed = expanded

    def _paper_reduction_option(
        self,
        *,
        manifest: SolutionManifest,
        requirement: RequirementSpec,
        selected: list[ManifestNode],
        preference: DeletePreference,
    ) -> SmartDeleteOption | None:
        selected_capabilities = {node.capability.id for node in selected}
        if not selected_capabilities & _PAPER_KNOWLEDGE_CAPABILITIES:
            return None
        if preference.preferred_strategy == "BYPASS" or {
            "knowledge_statements",
            "evidence_links",
            "lineage_dag",
        } & set(preference.preserve_outputs):
            return None
        by_capability = {node.capability.id: node for node in manifest.nodes}
        section = by_capability.get("paper.section-analyze")
        export = by_capability.get("paper.export")
        if section is None or export is None:
            return None
        reduced_template = build_section_paper_manifest(
            self.catalog,
            solution_version=manifest.version,
        )
        template_node = next(
            node
            for node in reduced_template.nodes
            if node.capability.id == "paper.section-synthesize"
        )
        node_id = "paper_section_synthesize"
        suffix = 2
        known_ids = {node.id for node in manifest.nodes}
        while node_id in known_ids:
            node_id = f"paper_section_synthesize_{suffix}"
            suffix += 1
        replacement = template_node.model_copy(
            update={"id": node_id, "config": deepcopy(section.config)}
        )
        removed = [
            node
            for node in manifest.nodes
            if node.capability.id in _REDUCED_PAPER_REMOVALS
        ]
        commands: list[GraphCommand] = [
            RemoveNodeCommand(node_id=node.id) for node in removed
        ]
        commands.extend(
            [
                AddNodeCommand(node=replacement),
                ConnectNodesCommand(
                    edge=ManifestEdge(source=section.id, target=replacement.id)
                ),
                ConnectNodesCommand(
                    edge=ManifestEdge(source=replacement.id, target=export.id)
                ),
            ]
        )
        result_block = next(
            (
                block
                for block in manifest.business_blocks
                if export.id in block.node_ids
            ),
            None,
        )
        if result_block is not None:
            commands.append(
                UpsertBusinessBlockCommand(
                    block=result_block.model_copy(
                        update={"node_ids": [replacement.id, export.id]}
                    )
                )
            )
        return self._validated_option(
            manifest=manifest,
            requirement=requirement,
            commands=commands,
            strategy=SmartDeleteStrategy.RELAX_OUTPUT,
            title="改为轻量章节分析",
            summary=(
                "删除关系、证据、知识和溯源链路，改用章节汇总能力；"
                "仍输出可导出的论文分析结果，但不再包含知识解析。"
            ),
            replacement_nodes=[replacement.id],
        )

    def _validated_option(
        self,
        *,
        manifest: SolutionManifest,
        requirement: RequirementSpec,
        commands: list[GraphCommand],
        strategy: SmartDeleteStrategy,
        title: str,
        summary: str,
        replacement_nodes: list[str],
    ) -> SmartDeleteOption | None:
        if not commands:
            return None
        try:
            candidate, _, _ = self.compiler.apply(manifest, commands)
            required_outputs = _required_schema_fields(requirement.output_schema)
            self.validator.validate(candidate, required_outputs=required_outputs)
        except (ManifestValidationError, ValueError, KeyError):
            return None
        old_ids = {node.id for node in manifest.nodes}
        new_ids = {node.id for node in candidate.nodes}
        removed_nodes = sorted(old_ids - new_ids)
        changed_edges = _changed_edges(manifest, candidate)
        produced_outputs = {
            field
            for node in candidate.nodes
            for field in self.catalog.require(
                node.capability.id,
                node.capability.version,
            ).provides
        }
        required_outputs = _required_schema_fields(requirement.output_schema)
        lost_outputs = sorted(required_outputs - produced_outputs)
        score = _score_option(
            node_count=len(manifest.nodes),
            removed_count=len(removed_nodes),
            replacement_count=len(replacement_nodes),
            changed_edge_count=len(changed_edges),
            required_output_count=len(required_outputs),
            lost_output_count=len(lost_outputs),
            strategy=strategy,
        )
        return SmartDeleteOption(
            option_id=f"{strategy.value.lower()}_{content_sha256(candidate)[:8]}",
            title=title,
            strategy=strategy,
            commands=commands,
            manifest=candidate,
            removed_nodes=removed_nodes,
            replacement_nodes=replacement_nodes,
            changed_edges=changed_edges,
            preserved_outputs=sorted(required_outputs & produced_outputs),
            lost_outputs=lost_outputs,
            business_summary=summary,
            validation={"valid": True, "errors": [], "warnings": []},
            score=score,
        )

    def _deduplicate_and_rank(
        self,
        options: list[SmartDeleteOption],
        preference: DeletePreference,
    ) -> list[SmartDeleteOption]:
        unique: dict[str, SmartDeleteOption] = {}
        for option in options:
            manifest_hash = content_sha256(option.manifest)
            current = unique.get(manifest_hash)
            if current is None or option.score > current.score:
                unique[manifest_hash] = option
        preferred = preference.preferred_strategy
        ranked = sorted(
            unique.values(),
            key=lambda option: (
                -(
                    option.score
                    + (8 if preferred and option.strategy.value == preferred else 0)
                    + (
                        6
                        if preference.allow_output_relaxation
                        and option.strategy is SmartDeleteStrategy.RELAX_OUTPUT
                        else 0
                    )
                ),
                option.option_id,
            ),
        )[:3]
        return [
            option.model_copy(update={"recommended": index == 0})
            for index, option in enumerate(ranked)
        ]

    def _ancestor_outputs(
        self,
        node_id: str,
        *,
        incoming: dict[str, set[str]],
        node_by_id: dict[str, ManifestNode],
        excluded: set[str],
    ) -> set[str]:
        pending = list(incoming[node_id] - excluded)
        visited: set[str] = set()
        outputs: set[str] = set()
        while pending:
            current = pending.pop()
            if current in visited or current in excluded:
                continue
            visited.add(current)
            node = node_by_id[current]
            capability = self.catalog.require(node.capability.id, node.capability.version)
            outputs.update(capability.provides)
            pending.extend(incoming[current] - visited - excluded)
        return outputs


def _graph_indexes(
    manifest: SolutionManifest,
) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    outgoing: dict[str, set[str]] = {node.id: set() for node in manifest.nodes}
    incoming: dict[str, set[str]] = {node.id: set() for node in manifest.nodes}
    for edge in manifest.edges:
        outgoing[edge.source].add(edge.target)
        incoming[edge.target].add(edge.source)
    return outgoing, incoming


def _descendants(
    outgoing: dict[str, set[str]],
    start: set[str],
) -> set[str]:
    visited: set[str] = set()
    pending = list(start)
    while pending:
        node_id = pending.pop()
        if node_id in visited:
            continue
        visited.add(node_id)
        pending.extend(outgoing[node_id] - visited)
    return visited


def _reachable_without(
    manifest: SolutionManifest,
    removed: set[str],
) -> set[str]:
    outgoing, _ = _graph_indexes(manifest)
    starts = {
        node_id
        for entrypoint in manifest.entrypoints
        for node_id in entrypoint.start_nodes
        if node_id not in removed
    }
    reachable: set[str] = set()
    queue = deque(starts)
    while queue:
        node_id = queue.popleft()
        if node_id in reachable or node_id in removed:
            continue
        reachable.add(node_id)
        queue.extend(outgoing[node_id] - removed - reachable)
    return reachable


def _schema_fields(schema: JsonObject) -> set[str]:
    properties = schema.get("properties", {})
    return set(properties) if isinstance(properties, dict) else set()


def _required_schema_fields(schema: JsonObject) -> set[str]:
    required = schema.get("required", [])
    return {str(field) for field in required} if isinstance(required, list) else set()


def _changed_edges(
    previous: SolutionManifest,
    candidate: SolutionManifest,
) -> list[str]:
    previous_edges = {(edge.source, edge.target) for edge in previous.edges}
    candidate_edges = {(edge.source, edge.target) for edge in candidate.edges}
    removed = sorted(previous_edges - candidate_edges)
    added = sorted(candidate_edges - previous_edges)
    return [
        *(f"删除 {source} → {target}" for source, target in removed),
        *(f"新增 {source} → {target}" for source, target in added),
    ]


def _preference_from_instruction(instruction: str) -> DeletePreference:
    normalized = "".join(instruction.lower().split())
    preferred: Literal["BYPASS", "REPLACE", "CASCADE_REMOVE", "RELAX_OUTPUT"] | None = None
    if any(marker in normalized for marker in ("替换", "换成", "替代")):
        preferred = "REPLACE"
    elif any(marker in normalized for marker in ("一起删除", "相关节点", "级联", "全部删除")):
        preferred = "CASCADE_REMOVE"
    elif any(
        marker in normalized
        for marker in (
            "不包含",
            "不需要",
            "只保留",
            "仅保留",
            "轻量",
            "可以减少",
        )
    ):
        preferred = "RELAX_OUTPUT"
    elif any(marker in normalized for marker in ("保留完整", "保持输出", "不要改变结果")):
        preferred = "BYPASS"
    allow_relaxation = preferred == "RELAX_OUTPUT" or any(
        marker in normalized for marker in ("允许减少", "可以缺少", "降低目标")
    )
    preserve_outputs: list[str] = []
    if any(marker in normalized for marker in ("保留知识", "保持知识")):
        preserve_outputs.append("knowledge_statements")
    if any(marker in normalized for marker in ("保留证据", "保持证据")):
        preserve_outputs.append("evidence_links")
    if any(marker in normalized for marker in ("保留溯源", "保持溯源")):
        preserve_outputs.append("lineage_dag")
    return DeletePreference(
        preferred_strategy=preferred,
        preserve_outputs=preserve_outputs,
        allow_output_relaxation=allow_relaxation,
        remove_related_nodes=True,
        rationale="由业务指令中的删除范围和输出保留语义确定",
    )


def _score_option(
    *,
    node_count: int,
    removed_count: int,
    replacement_count: int,
    changed_edge_count: int,
    required_output_count: int,
    lost_output_count: int,
    strategy: SmartDeleteStrategy,
) -> float:
    output_ratio = (
        1.0
        if required_output_count == 0
        else max(0.0, 1 - lost_output_count / required_output_count)
    )
    changes = removed_count + replacement_count + changed_edge_count
    minimal_change = max(0.0, 1 - changes / max(node_count * 2, 1))
    cost_improvement = min(1.0, removed_count / max(node_count, 1))
    explainability = {
        SmartDeleteStrategy.BYPASS: 1.0,
        SmartDeleteStrategy.REPLACE: 0.9,
        SmartDeleteStrategy.CASCADE_REMOVE: 0.85,
        SmartDeleteStrategy.RELAX_OUTPUT: 0.8,
    }[strategy]
    score = (
        output_ratio * 40
        + output_ratio * 30
        + minimal_change * 15
        + cost_improvement * 10
        + explainability * 5
    )
    return round(min(max(score, 0), 100), 2)
