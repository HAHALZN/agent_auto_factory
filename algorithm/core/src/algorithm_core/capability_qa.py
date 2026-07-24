from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Literal

from agent_contracts import (
    AgentAnswer,
    CapabilityAnswer,
    CapabilityKind,
    CapabilityManifest,
    CapabilityRef,
    ClassifiedDesignTurn,
    DesignTurnIntent,
    DynamicAgentConfig,
    RequirementSpec,
    SolutionManifest,
)
from agent_contracts.solutions import ManifestNode

from algorithm_core.catalog import CapabilityCatalog

_EDIT_OPERATIONS = {
    "删除": "remove",
    "移除": "remove",
    "去掉": "remove",
    "取消": "remove",
    "增加": "add",
    "添加": "add",
    "新增": "add",
    "插入": "add",
    "替换": "replace",
    "换成": "replace",
    "改成": "replace",
    "修改": "update",
    "调整": "update",
    "设置": "update",
    "连接": "connect",
    "断开": "disconnect",
    "remove": "remove",
    "delete": "remove",
    "add": "add",
    "replace": "replace",
    "update": "update",
    "connect": "connect",
    "disconnect": "disconnect",
}

_QUESTION_MARKERS = (
    "什么",
    "为什么",
    "为何",
    "怎么",
    "如何",
    "哪些",
    "是否",
    "能否",
    "能不能",
    "可不可以",
    "可以吗",
    "会怎样",
    "会怎么样",
    "会有什么",
    "有什么影响",
    "什么影响",
    "区别",
    "作用",
    "用途",
    "负责什么",
    "需要什么",
    "产出什么",
    "调用模型吗",
    "explain",
    "what",
    "why",
    "how",
    "could",
    "would",
    "impact",
    "difference",
)


class DesignTurnIntentClassifier:
    """Conservative design-turn router.

    Questions win over mutation verbs so hypothetical requests such as
    “what happens if this node is removed?” can never create graph commands.
    """

    def classify(
        self,
        message: str,
        *,
        selected_node_ids: list[str],
    ) -> ClassifiedDesignTurn:
        normalized = re.sub(r"\s+", " ", message.strip().lower())
        operations = list(
            dict.fromkeys(
                operation
                for marker, operation in _EDIT_OPERATIONS.items()
                if marker in normalized
            )
        )
        if selected_node_ids and self._is_question(normalized):
            return ClassifiedDesignTurn(
                intent=DesignTurnIntent.ASK_CAPABILITY,
                confidence=0.99,
                reason="selected-node turn contains an explanatory or hypothetical question",
                requested_operations=operations,
            )
        if operations:
            return ClassifiedDesignTurn(
                intent=DesignTurnIntent.EDIT_GRAPH,
                confidence=0.95,
                reason="turn contains an explicit graph mutation operation",
                requested_operations=operations,
            )
        if selected_node_ids and any(
            marker in normalized
            for marker in ("这个能力", "该能力", "这个节点", "该节点", "capability", "node")
        ):
            return ClassifiedDesignTurn(
                intent=DesignTurnIntent.ASK_CAPABILITY,
                confidence=0.8,
                reason="turn refers to the selected capability without an edit operation",
            )
        return ClassifiedDesignTurn(
            intent=DesignTurnIntent.UPDATE_REQUIREMENT,
            confidence=0.75,
            reason="turn contains no capability question or explicit graph mutation",
        )

    @staticmethod
    def _is_question(message: str) -> bool:
        return (
            "?" in message
            or "？" in message
            or re.search(r"(?:吗|么|嘛|呢)\s*$", message) is not None
            or any(marker in message for marker in _QUESTION_MARKERS)
        )


class CapabilityQuestionService:
    def __init__(self, catalog: CapabilityCatalog) -> None:
        self.catalog = catalog
        self.classifier = DesignTurnIntentClassifier()

    def classify(
        self,
        message: str,
        *,
        selected_node_ids: list[str],
    ) -> ClassifiedDesignTurn:
        return self.classifier.classify(
            message,
            selected_node_ids=selected_node_ids,
        )

    def answer(
        self,
        *,
        manifest: SolutionManifest,
        requirement: RequirementSpec,
        selected_node_ids: list[str],
        question: str,
    ) -> CapabilityAnswer:
        if not selected_node_ids:
            raise ValueError("capability questions require at least one selected node")
        nodes = {node.id: node for node in manifest.nodes}
        missing = sorted(set(selected_node_ids) - nodes.keys())
        if missing:
            raise ValueError(f"selected nodes are not in the current manifest: {missing}")

        selected_nodes = [nodes[node_id] for node_id in selected_node_ids]
        capabilities = [
            self.catalog.require(node.capability.id, node.capability.version)
            for node in selected_nodes
        ]
        upstream = sorted(
            {
                edge.source
                for edge in manifest.edges
                if edge.target in selected_node_ids and edge.source not in selected_node_ids
            }
        )
        downstream = sorted(
            {
                edge.target
                for edge in manifest.edges
                if edge.source in selected_node_ids and edge.target not in selected_node_ids
            }
        )
        required_inputs = _unique(
            item for capability in capabilities for item in capability.requires
        )
        produced_outputs = _unique(
            item for capability in capabilities for item in capability.provides
        )
        removal_impact = self._removal_impact(
            manifest=manifest,
            requirement=requirement,
            selected_node_ids=set(selected_node_ids),
        )
        business_value = _unique(
            example for capability in capabilities for example in capability.business_examples
        )
        limitations = _limitations(capabilities)
        uses_model = any(_uses_model(capability) for capability in capabilities)
        execution_mode = _execution_mode(capabilities)
        purpose = "；".join(
            capability.description or capability.display_name or capability.id
            for capability in capabilities
        )
        answer = _compose_answer(
            question=question,
            selected_node_ids=selected_node_ids,
            capabilities=capabilities,
            purpose=purpose,
            required_inputs=required_inputs,
            produced_outputs=produced_outputs,
            upstream=upstream,
            downstream=downstream,
            removal_impact=removal_impact,
            uses_model=uses_model,
        )
        return CapabilityAnswer(
            selected_node_ids=selected_node_ids,
            capability_refs=[
                CapabilityRef(
                    id=capability.id,
                    version=capability.version,
                    content_sha256=capability.content_sha256,
                )
                for capability in capabilities
            ],
            answer=answer,
            purpose=purpose,
            business_value=business_value,
            required_inputs=required_inputs,
            produced_outputs=produced_outputs,
            upstream_nodes=upstream,
            downstream_nodes=downstream,
            removal_impact=removal_impact,
            limitations=limitations,
            uses_model=uses_model,
            execution_mode=execution_mode,
        )

    def selected_nodes_are_agents(
        self,
        *,
        manifest: SolutionManifest,
        selected_node_ids: list[str],
    ) -> bool:
        if not selected_node_ids:
            return False
        nodes = {node.id: node for node in manifest.nodes}
        return all(
            node_id in nodes
            and self.catalog.require(
                nodes[node_id].capability.id,
                nodes[node_id].capability.version,
            ).kind
            is CapabilityKind.AGENT
            for node_id in selected_node_ids
        )

    def answer_agent(
        self,
        *,
        manifest: SolutionManifest,
        requirement: RequirementSpec,
        selected_node_ids: list[str],
        question: str,
    ) -> AgentAnswer:
        base = self.answer(
            manifest=manifest,
            requirement=requirement,
            selected_node_ids=selected_node_ids,
            question=question,
        )
        nodes = {node.id: node for node in manifest.nodes}
        selected = [nodes[node_id] for node_id in selected_node_ids]
        goals: list[str] = []
        allowed: list[CapabilityRef] = []
        max_steps: list[int] = []
        max_total_seconds: list[int] = []
        max_model_tokens: list[int] = []
        editable = True
        for node in selected:
            if node.capability.id == "control.dynamic-agent":
                config = DynamicAgentConfig.model_validate(node.config)
                goals.append(config.goal)
                allowed.extend(config.allowed_capabilities)
                max_steps.append(config.max_steps)
                max_total_seconds.append(config.max_total_seconds)
                max_model_tokens.append(config.max_model_tokens)
            else:
                capability = self.catalog.require(
                    node.capability.id,
                    node.capability.version,
                )
                goals.append(capability.description)
                allowed.extend(node.allowed_capabilities or [])
                editable = editable and node.allowed_capabilities is not None
        allowed = _unique_refs(allowed)
        answer_lines = [
            f"当前选中 Agent：{'、'.join(selected_node_ids)}。",
            f"职责目标：{'；'.join(goals)}。",
            (
                "可调用能力："
                + (
                    "、".join(f"{item.id}@{item.version}" for item in allowed)
                    if allowed
                    else "当前没有配置下级能力白名单"
                )
                + "。"
            ),
            (
                f"直接上游：{'、'.join(base.upstream_nodes) or '无'}；"
                f"直接下游：{'、'.join(base.downstream_nodes) or '无'}。"
            ),
        ]
        if max_steps:
            answer_lines.append(
                "运行预算：最大步骤 "
                f"{min(max_steps)}，最长 {min(max_total_seconds)} 秒，"
                f"模型 Token 上限 {min(max_model_tokens)}。"
            )
        if _asks_about_removal(question):
            answer_lines.append("删除影响：" + "；".join(base.removal_impact) + "。")
        return AgentAnswer(
            selected_node_ids=selected_node_ids,
            answer="\n".join(answer_lines),
            goals=goals,
            allowed_capabilities=allowed,
            upstream_nodes=base.upstream_nodes,
            downstream_nodes=base.downstream_nodes,
            removal_impact=base.removal_impact,
            max_steps=min(max_steps) if max_steps else None,
            max_total_seconds=min(max_total_seconds) if max_total_seconds else None,
            max_model_tokens=min(max_model_tokens) if max_model_tokens else None,
            editable=editable,
        )

    def _removal_impact(
        self,
        *,
        manifest: SolutionManifest,
        requirement: RequirementSpec,
        selected_node_ids: set[str],
    ) -> list[str]:
        nodes = {node.id: node for node in manifest.nodes}
        reverse_edges: dict[str, set[str]] = {node_id: set() for node_id in nodes}
        direct_downstream: set[str] = set()
        for edge in manifest.edges:
            reverse_edges.setdefault(edge.target, set()).add(edge.source)
            if edge.source in selected_node_ids and edge.target not in selected_node_ids:
                direct_downstream.add(edge.target)

        external_inputs = set(_schema_fields(requirement.input_schema))
        impacts: list[str] = []
        for node_id in sorted(nodes.keys() - selected_node_ids):
            capability = self.catalog.require(
                nodes[node_id].capability.id,
                nodes[node_id].capability.version,
            )
            before = external_inputs | self._ancestor_outputs(
                node_id,
                reverse_edges=reverse_edges,
                nodes=nodes,
                excluded=set(),
            )
            after = external_inputs | self._ancestor_outputs(
                node_id,
                reverse_edges=reverse_edges,
                nodes=nodes,
                excluded=selected_node_ids,
            )
            newly_missing = sorted(
                (set(capability.requires) - after)
                - (set(capability.requires) - before)
            )
            if newly_missing:
                impacts.append(
                    f"节点 {node_id} 将缺少输入：{', '.join(newly_missing)}"
                )
            elif node_id in direct_downstream:
                impacts.append(f"节点 {node_id} 与所选节点之间的执行路径将被断开")

        required_outputs = set(_required_schema_fields(requirement.output_schema))
        selected_outputs = {
            field
            for node_id in selected_node_ids
            for field in self.catalog.require(
                nodes[node_id].capability.id,
                nodes[node_id].capability.version,
            ).provides
        }
        remaining_outputs = {
            field
            for node_id in nodes.keys() - selected_node_ids
            for field in self.catalog.require(
                nodes[node_id].capability.id,
                nodes[node_id].capability.version,
            ).provides
        }
        lost_targets = sorted(required_outputs & selected_outputs - remaining_outputs)
        if lost_targets:
            impacts.append(f"流程将无法产出目标字段：{', '.join(lost_targets)}")
        if not impacts:
            impacts.append("未发现直接字段缺失，但删除后仍必须重新执行完整图校验")
        return _unique(impacts)

    def _ancestor_outputs(
        self,
        node_id: str,
        *,
        reverse_edges: dict[str, set[str]],
        nodes: dict[str, ManifestNode],
        excluded: set[str],
    ) -> set[str]:
        pending = list(reverse_edges.get(node_id, set()) - excluded)
        visited: set[str] = set()
        outputs: set[str] = set()
        while pending:
            current = pending.pop()
            if current in visited or current in excluded:
                continue
            visited.add(current)
            node = nodes[current]
            capability_ref = node.capability
            capability = self.catalog.require(capability_ref.id, capability_ref.version)
            outputs.update(capability.provides)
            pending.extend(reverse_edges.get(current, set()) - visited - excluded)
        return outputs


def _compose_answer(
    *,
    question: str,
    selected_node_ids: list[str],
    capabilities: list[CapabilityManifest],
    purpose: str,
    required_inputs: list[str],
    produced_outputs: list[str],
    upstream: list[str],
    downstream: list[str],
    removal_impact: list[str],
    uses_model: bool,
) -> str:
    references = "、".join(
        f"{capability.id}@{capability.version}" for capability in capabilities
    )
    lines = [
        f"当前选中节点：{'、'.join(selected_node_ids)}。",
        f"对应原子能力：{references}。",
        f"能力职责：{purpose}",
        f"需要的数据：{'、'.join(required_inputs) or '无前置状态字段'}。",
        f"产生的数据：{'、'.join(produced_outputs) or '由节点内部控制'}。",
        f"直接上游：{'、'.join(upstream) or '无'}；直接下游：{'、'.join(downstream) or '无'}。",
        f"执行特征：{'包含模型调用' if uses_model else '确定性执行，不依赖模型生成'}。",
    ]
    configurable_fields = _unique(
        pointer.removeprefix("/")
        for capability in capabilities
        for pointer in capability.customer_overridable_fields
    )
    if configurable_fields:
        lines.append(
            "开放配置："
            + "、".join(_editable_field_name(field) for field in configurable_fields)
            + "；可通过对话生成配置修改 Proposal。"
        )
    else:
        lines.append("开放配置：该能力没有向业务人员开放配置字段。")
    lines.append(
        "结构修改：连接、替换或删除必须生成 Proposal 并通过依赖、Schema 和可达性校验；"
        "流程入口、结果出口及被下游依赖的节点不能单独删除。"
    )
    if _asks_about_removal(question):
        lines.append("删除影响：" + "；".join(removal_impact) + "。")
    return "\n".join(lines)


def _asks_about_removal(question: str) -> bool:
    lowered = question.lower()
    return any(marker in lowered for marker in ("删除", "移除", "去掉", "remove", "delete"))


def _editable_field_name(field: str) -> str:
    return {
        "analysis_goal": "分析目标",
        "output_language": "输出语言",
        "analysis_depth": "分析深度",
        "enable_block_llm": "片段模型分析",
        "enable_section_llm": "章节模型分析",
        "enable_relation_llm": "关系模型分析",
        "enable_knowledge_llm": "知识模型分析",
        "confidence_threshold": "置信度阈值",
        "max_evidence_links": "最大证据数量",
    }.get(field, field)


def _uses_model(capability: CapabilityManifest) -> bool:
    return capability.kind is CapabilityKind.AGENT or any(
        slot.resource_type == "model" for slot in capability.resource_slots
    )


def _execution_mode(
    capabilities: list[CapabilityManifest],
) -> Literal["deterministic", "model", "mixed"]:
    model_flags = {_uses_model(capability) for capability in capabilities}
    if len(model_flags) > 1:
        return "mixed"
    return "model" if model_flags == {True} else "deterministic"


def _limitations(capabilities: list[CapabilityManifest]) -> list[str]:
    values: list[str] = []
    for capability in capabilities:
        if _uses_model(capability):
            values.append(f"{capability.id} 的模型生成结果必须通过输出 Schema 校验")
        if capability.resource_slots:
            values.append(f"{capability.id} 依赖已绑定且版本锁定的资源")
        if capability.side_effects.mode in {"write", "external"}:
            values.append(f"{capability.id} 包含外部副作用，执行时需要幂等与审批约束")
    return _unique(values)


def _schema_fields(schema: dict[str, object]) -> list[str]:
    properties = schema.get("properties")
    return list(properties) if isinstance(properties, dict) else []


def _required_schema_fields(schema: dict[str, object]) -> list[str]:
    required = schema.get("required")
    return [str(item) for item in required] if isinstance(required, list) else []


def _unique(values: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(value for value in values if value))


def _unique_refs(values: Iterable[CapabilityRef]) -> list[CapabilityRef]:
    unique: dict[tuple[str, str, str | None], CapabilityRef] = {}
    for value in values:
        unique[(value.id, value.version, value.content_sha256)] = value
    return list(unique.values())
