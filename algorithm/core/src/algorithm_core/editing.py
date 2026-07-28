from __future__ import annotations

import re
from copy import deepcopy

from agent_contracts import (
    AgentAdvisorFocus,
    CapabilityKind,
    CapabilityManifest,
    CapabilityRef,
    DynamicAgentConfig,
    GraphCommand,
    SolutionManifest,
)
from agent_contracts.common import ApprovalPolicy
from agent_contracts.solutions import (
    AddDynamicAgentNodeCommand,
    AddNodeCommand,
    BindNodeResourceCommand,
    ConnectNodesCommand,
    CreateParallelGroupCommand,
    DisconnectNodesCommand,
    ManifestNode,
    RemoveBusinessBlockCommand,
    RemoveNodeCommand,
    ReplaceCapabilityCommand,
    SetAgentCapabilitiesCommand,
    SetEdgeConditionCommand,
    SetEntrypointCommand,
    SetNodeApprovalCommand,
    UpdateAgentConfigCommand,
    UpdateNodeConfigCommand,
    UpsertBusinessBlockCommand,
)
from pydantic import TypeAdapter

from algorithm_core.catalog import CapabilityCatalog
from algorithm_core.validation import AlgorithmManifestValidator

GRAPH_COMMANDS = TypeAdapter(list[GraphCommand])


class GraphCommandCompiler:
    def __init__(self, catalog: CapabilityCatalog) -> None:
        self.catalog = catalog

    def apply(
        self,
        manifest: SolutionManifest,
        commands: list[GraphCommand],
    ) -> tuple[SolutionManifest, list[dict[str, object]], list[str]]:
        data = deepcopy(manifest.model_dump(mode="json"))
        patches: list[dict[str, object]] = []
        affected: set[str] = set()
        for command in commands:
            if isinstance(command, AddNodeCommand):
                self.catalog.require(command.node.capability.id, command.node.capability.version)
                if any(node["id"] == command.node.id for node in data["nodes"]):
                    raise ValueError(f"node already exists: {command.node.id}")
                value = command.node.model_dump(mode="json")
                data["nodes"].append(value)
                patches.append({"op": "add", "path": "/nodes/-", "value": value})
                affected.add(command.node.id)
            elif isinstance(command, RemoveNodeCommand):
                index = _node_index(data, command.node_id)
                data["nodes"].pop(index)
                data["edges"] = [
                    edge
                    for edge in data["edges"]
                    if edge["source"] != command.node_id and edge["target"] != command.node_id
                ]
                for entrypoint in data["entrypoints"]:
                    entrypoint["start_nodes"] = [
                        item for item in entrypoint["start_nodes"] if item != command.node_id
                    ]
                data["business_blocks"] = [
                    {
                        **block,
                        "node_ids": [item for item in block["node_ids"] if item != command.node_id],
                    }
                    for block in data.get("business_blocks", [])
                    if any(item != command.node_id for item in block["node_ids"])
                ]
                patches.extend(
                    [
                        {"op": "remove", "path": f"/nodes/{index}"},
                        {"op": "replace", "path": "/edges", "value": deepcopy(data["edges"])},
                        {
                            "op": "replace",
                            "path": "/entrypoints",
                            "value": deepcopy(data["entrypoints"]),
                        },
                        {
                            "op": "replace",
                            "path": "/business_blocks",
                            "value": deepcopy(data["business_blocks"]),
                        },
                    ]
                )
                affected.add(command.node_id)
            elif isinstance(command, ConnectNodesCommand):
                _node_index(data, command.edge.source)
                _node_index(data, command.edge.target)
                value = command.edge.model_dump(mode="json")
                if not any(
                    edge["source"] == command.edge.source and edge["target"] == command.edge.target
                    for edge in data["edges"]
                ):
                    data["edges"].append(value)
                    patches.append({"op": "add", "path": "/edges/-", "value": value})
                affected.update({command.edge.source, command.edge.target})
            elif isinstance(command, DisconnectNodesCommand):
                previous = list(data["edges"])
                data["edges"] = [
                    edge
                    for edge in previous
                    if not (edge["source"] == command.source and edge["target"] == command.target)
                ]
                if len(previous) == len(data["edges"]):
                    raise ValueError(f"edge does not exist: {command.source}->{command.target}")
                patches.append({"op": "replace", "path": "/edges", "value": data["edges"]})
                affected.update({command.source, command.target})
            elif isinstance(command, ReplaceCapabilityCommand):
                self.catalog.require(command.capability.id, command.capability.version)
                index = _node_index(data, command.node_id)
                value = command.capability.model_dump(mode="json")
                data["nodes"][index]["capability"] = value
                patches.append(
                    {"op": "replace", "path": f"/nodes/{index}/capability", "value": value}
                )
                affected.add(command.node_id)
            elif isinstance(command, UpdateNodeConfigCommand):
                index = _node_index(data, command.node_id)
                value = deepcopy(command.config)
                capability_ref = data["nodes"][index]["capability"]
                capability = self.catalog.require(
                    str(capability_ref["id"]),
                    str(capability_ref["version"]),
                )
                changed = _changed_pointers(data["nodes"][index].get("config", {}), value)
                forbidden = [
                    pointer
                    for pointer in changed
                    if not any(
                        pointer == allowed or pointer.startswith(f"{allowed}/")
                        for allowed in capability.customer_overridable_fields
                    )
                ]
                if forbidden:
                    raise ValueError(
                        f"node {command.node_id} config fields are not customer-overridable: "
                        f"{sorted(forbidden)}"
                    )
                data["nodes"][index]["config"] = value
                patches.append({"op": "replace", "path": f"/nodes/{index}/config", "value": value})
                if command.timeout_seconds is not None:
                    data["nodes"][index]["timeout_seconds"] = command.timeout_seconds
                    patches.append(
                        {
                            "op": "replace",
                            "path": f"/nodes/{index}/timeout_seconds",
                            "value": command.timeout_seconds,
                        }
                    )
                affected.add(command.node_id)
            elif isinstance(command, SetNodeApprovalCommand):
                index = _node_index(data, command.node_id)
                value = command.approval.model_dump(mode="json")
                data["nodes"][index]["approval"] = value
                patches.append(
                    {
                        "op": "replace",
                        "path": f"/nodes/{index}/approval",
                        "value": value,
                    }
                )
                affected.add(command.node_id)
            elif isinstance(command, SetEdgeConditionCommand):
                index = _edge_index(data, command.source, command.target)
                value = command.condition.model_dump(mode="json")
                data["edges"][index]["condition"] = value
                patches.append(
                    {"op": "replace", "path": f"/edges/{index}/condition", "value": value}
                )
                affected.update({command.source, command.target})
            elif isinstance(command, SetEntrypointCommand):
                entry_index: int | None = next(
                    (
                        index
                        for index, entry in enumerate(data["entrypoints"])
                        if entry["name"] == command.entrypoint.name
                    ),
                    None,
                )
                value = command.entrypoint.model_dump(mode="json")
                if entry_index is None:
                    data["entrypoints"].append(value)
                    patches.append({"op": "add", "path": "/entrypoints/-", "value": value})
                else:
                    data["entrypoints"][entry_index] = value
                    patches.append(
                        {
                            "op": "replace",
                            "path": f"/entrypoints/{entry_index}",
                            "value": value,
                        }
                    )
                affected.update(command.entrypoint.start_nodes)
            elif isinstance(command, AddDynamicAgentNodeCommand):
                dynamic = self.catalog.require("control.dynamic-agent", "1.0.0")
                node = ManifestNode(
                    id=command.node_id,
                    capability={
                        "id": dynamic.id,
                        "version": dynamic.version,
                        "content_sha256": dynamic.content_sha256,
                    },
                    config=command.config.model_dump(mode="json"),
                    timeout_seconds=command.config.max_total_seconds,
                    allowed_capabilities=command.config.allowed_capabilities,
                ).model_dump(mode="json")
                data["nodes"].append(node)
                patches.append({"op": "add", "path": "/nodes/-", "value": node})
                affected.add(command.node_id)
            elif isinstance(command, UpdateAgentConfigCommand):
                index = _node_index(data, command.node_id)
                capability_ref = data["nodes"][index]["capability"]
                if capability_ref["id"] != "control.dynamic-agent":
                    raise ValueError(
                        f"node {command.node_id} is not a configurable dynamic Agent"
                    )
                config = DynamicAgentConfig.model_validate(command.config)
                for allowed in config.allowed_capabilities:
                    self.catalog.require(allowed.id, allowed.version)
                value = config.model_dump(mode="json")
                data["nodes"][index]["config"] = value
                data["nodes"][index]["allowed_capabilities"] = [
                    item.model_dump(mode="json") for item in config.allowed_capabilities
                ]
                data["nodes"][index]["timeout_seconds"] = config.max_total_seconds
                patches.extend(
                    [
                        {
                            "op": "replace",
                            "path": f"/nodes/{index}/config",
                            "value": value,
                        },
                        {
                            "op": "replace",
                            "path": f"/nodes/{index}/allowed_capabilities",
                            "value": deepcopy(data["nodes"][index]["allowed_capabilities"]),
                        },
                        {
                            "op": "replace",
                            "path": f"/nodes/{index}/timeout_seconds",
                            "value": config.max_total_seconds,
                        },
                    ]
                )
                affected.add(command.node_id)
            elif isinstance(command, SetAgentCapabilitiesCommand):
                index = _node_index(data, command.node_id)
                capability_ref = data["nodes"][index]["capability"]
                capability = self.catalog.require(
                    str(capability_ref["id"]),
                    str(capability_ref["version"]),
                )
                if capability.kind is not CapabilityKind.AGENT:
                    raise ValueError(f"node {command.node_id} is not an Agent")
                for allowed in command.allowed_capabilities:
                    self.catalog.require(allowed.id, allowed.version)
                allowed_value = [
                    item.model_dump(mode="json") for item in command.allowed_capabilities
                ]
                data["nodes"][index]["allowed_capabilities"] = allowed_value
                patches.append(
                    {
                        "op": "replace",
                        "path": f"/nodes/{index}/allowed_capabilities",
                        "value": deepcopy(allowed_value),
                    }
                )
                if capability.id == "control.dynamic-agent":
                    config = DynamicAgentConfig.model_validate(
                        {
                            **data["nodes"][index]["config"],
                            "allowed_capabilities": allowed_value,
                        }
                    )
                    config_value = config.model_dump(mode="json")
                    data["nodes"][index]["config"] = config_value
                    patches.append(
                        {
                            "op": "replace",
                            "path": f"/nodes/{index}/config",
                            "value": config_value,
                        }
                    )
                affected.add(command.node_id)
            elif isinstance(command, CreateParallelGroupCommand):
                parallel_affected, parallel_patches = _create_parallel_group(
                    data,
                    command.node_ids,
                )
                affected.update(parallel_affected)
                patches.extend(parallel_patches)
            elif isinstance(command, UpsertBusinessBlockCommand):
                block = command.block.model_dump(mode="json")
                blocks = data.setdefault("business_blocks", [])
                block_index = next(
                    (
                        index
                        for index, current in enumerate(blocks)
                        if current["id"] == command.block.id
                    ),
                    None,
                )
                if block_index is None:
                    blocks.append(block)
                    patches.append({"op": "add", "path": "/business_blocks/-", "value": block})
                else:
                    blocks[block_index] = block
                    patches.append(
                        {
                            "op": "replace",
                            "path": f"/business_blocks/{block_index}",
                            "value": block,
                        }
                    )
                affected.update(command.block.node_ids)
            elif isinstance(command, RemoveBusinessBlockCommand):
                blocks = data.setdefault("business_blocks", [])
                block_index = next(
                    (
                        index
                        for index, current in enumerate(blocks)
                        if current["id"] == command.block_id
                    ),
                    None,
                )
                if block_index is None:
                    raise ValueError(f"unknown business block: {command.block_id}")
                removed = blocks.pop(block_index)
                patches.append({"op": "remove", "path": f"/business_blocks/{block_index}"})
                affected.update(str(item) for item in removed["node_ids"])
            elif isinstance(command, BindNodeResourceCommand):
                index = _node_index(data, command.node_id)
                capability_ref = data["nodes"][index]["capability"]
                capability = self.catalog.require(
                    str(capability_ref["id"]),
                    str(capability_ref["version"]),
                )
                slots = {slot.name: slot for slot in capability.resource_slots}
                if command.slot not in slots:
                    raise ValueError(
                        f"capability {capability.id} has no resource slot {command.slot}"
                    )
                value = command.resource.model_dump(mode="json")
                bindings = data["nodes"][index].setdefault("resource_bindings", {})
                operation = "replace" if command.slot in bindings else "add"
                bindings[command.slot] = value
                patches.append(
                    {
                        "op": operation,
                        "path": (
                            f"/nodes/{index}/resource_bindings/{_escape_pointer(command.slot)}"
                        ),
                        "value": value,
                    }
                )
                affected.add(command.node_id)
            else:
                raise TypeError(f"unsupported graph command: {type(command).__name__}")
        candidate = SolutionManifest.model_validate(data)
        AlgorithmManifestValidator(self.catalog).validate(candidate)
        return candidate, patches, sorted(affected)


def commands_from_instruction(
    manifest: SolutionManifest,
    instruction: str,
    *,
    selected_node_ids: list[str] | None = None,
    catalog: CapabilityCatalog | None = None,
    agent_advisor_focus: AgentAdvisorFocus | None = None,
) -> list[GraphCommand]:
    selected = selected_node_ids or []
    lowered = instruction.lower()
    node_ids = [node.id for node in manifest.nodes]
    mentioned = [node_id for node_id in node_ids if node_id in instruction]
    target = mentioned[0] if mentioned else selected[0] if selected else None

    if len(selected) >= 2 and any(
        marker in lowered for marker in ("并行", "同时执行", "parallel")
    ):
        return [CreateParallelGroupCommand(node_ids=selected)]

    if _requests_consultation_removal(instruction):
        removable_capabilities = {
            "mronj.consultation-generate",
            "response.compose",
        }
        removable_nodes = [
            node.id for node in manifest.nodes if node.capability.id in removable_capabilities
        ]
        if not removable_nodes:
            raise ValueError("manifest does not contain a consultation output path")
        return [RemoveNodeCommand(node_id=node_id) for node_id in removable_nodes]

    if any(
        marker in lowered
        for marker in (
            "人工复核",
            "人工审核",
            "human review",
            "manual review",
        )
    ):
        selected_nodes = [node for node in manifest.nodes if node.id in selected]
        review_target = next(
            (
                node
                for node in [*selected_nodes, *manifest.nodes]
                if node.capability.id == "paper.knowledge-build"
            ),
            selected_nodes[0] if selected_nodes else None,
        )
        if review_target is None:
            raise ValueError("manifest does not contain a node that can require review")
        return [
            SetNodeApprovalCommand(
                node_id=review_target.id,
                approval=ApprovalPolicy(required=True, role="Reviewer"),
            )
        ]

    if catalog is not None:
        configuration_commands = _open_configuration_commands(
            manifest,
            instruction,
            selected_node_ids=selected,
            catalog=catalog,
        )
        if configuration_commands:
            return configuration_commands

    if target:
        target_node = next(node for node in manifest.nodes if node.id == target)
        if (
            any(marker in lowered for marker in ("删除", "移除", "去掉", "remove", "delete"))
            and any(marker in lowered for marker in ("这个", "该", "agent", "节点"))
        ):
            return [RemoveNodeCommand(node_id=target)]
        if target_node.capability.id == "control.dynamic-agent":
            config = DynamicAgentConfig.model_validate(target_node.config)
            if (
                agent_advisor_focus is AgentAdvisorFocus.GOAL
                and not any(
                    marker in lowered
                    for marker in (
                        "最大步骤",
                        "步骤上限",
                        "最多",
                        "最长时间",
                        "时间上限",
                        "token",
                        "允许",
                        "能力",
                        "删除",
                        "移除",
                    )
                )
            ):
                goal = instruction.strip("。 ")
                if not goal:
                    raise ValueError("请描述这个 Agent 希望承担的业务职责")
                return [
                    UpdateAgentConfigCommand(
                        node_id=target,
                        config=config.model_copy(update={"goal": goal}),
                    )
                ]
            config_updates: dict[str, object] = {}
            budget_patterns = {
                "max_steps": (
                    r"(?:最大步骤|步骤上限)(?:改为|设置为|为|是)?\s*(\d+)",
                    r"最多\s*(\d+)\s*(?:个)?步骤",
                ),
                "max_total_seconds": (
                    r"(?:最长时间|最大时间|时间上限)(?:改为|设置为|为|是)?\s*(\d+)\s*秒",
                    r"最多运行\s*(\d+)\s*秒",
                ),
                "max_model_tokens": (
                    r"(?:token|模型token)(?:上限|预算)?(?:改为|设置为|为|是)?\s*(\d+)",
                ),
                "max_consecutive_failures": (
                    r"(?:连续失败|失败上限)(?:改为|设置为|为|是)?\s*(\d+)\s*次?",
                ),
                "max_calls_per_capability": (
                    r"(?:单能力|每个能力)(?:最多调用|调用上限)?\s*(\d+)\s*次?",
                ),
            }
            for field_name, patterns in budget_patterns.items():
                for pattern in patterns:
                    match = re.search(pattern, lowered)
                    if match:
                        config_updates[field_name] = int(match.group(1))
                        break
            goal_match = re.search(
                r"(?:目标|职责)(?:改为|设置为|调整为|是)\s*[：:]?\s*(.+)",
                instruction,
            )
            if goal_match:
                config_updates["goal"] = goal_match.group(1).strip("。 ")
            if config_updates:
                return [
                    UpdateAgentConfigCommand(
                        node_id=target,
                        config=config.model_copy(update=config_updates),
                    )
                ]

            if agent_advisor_focus is AgentAdvisorFocus.BUDGET:
                raise ValueError(
                    "请明确最大步骤、最长时间、Token 上限或连续失败次数中的至少一项"
                )

        if (
            catalog is not None
            and (
                any(
                    marker in lowered
                    for marker in (
                        "允许使用",
                        "只允许",
                        "仅允许",
                        "增加能力",
                        "添加能力",
                        "禁止使用",
                        "移除能力",
                    )
                )
                or agent_advisor_focus is AgentAdvisorFocus.CAPABILITIES
            )
        ):
            if (
                agent_advisor_focus is not None
                and target_node.capability.id != "control.dynamic-agent"
            ):
                raise ValueError("配置顾问当前只支持受控动态 Agent")
            referenced = _referenced_capabilities(catalog, lowered)
            if not referenced:
                raise ValueError("请明确需要保留、增加或移除的原子能力名称")
            current = list(target_node.allowed_capabilities or [])
            by_key = {(item.id, item.version): item for item in current}
            remove_capability = any(
                marker in lowered for marker in ("禁止使用", "移除能力")
            )
            replace_capabilities = (
                agent_advisor_focus is AgentAdvisorFocus.CAPABILITIES
                and not remove_capability
            )
            if replace_capabilities:
                by_key = {}
            for capability in referenced:
                key = (capability.id, capability.version)
                if remove_capability:
                    by_key.pop(key, None)
                else:
                    by_key[key] = CapabilityRef(
                        id=capability.id,
                        version=capability.version,
                        content_sha256=capability.content_sha256,
                    )
            return [
                SetAgentCapabilitiesCommand(
                    node_id=target,
                    allowed_capabilities=list(by_key.values()),
                )
            ]

    if target and ("超时" in instruction or "timeout" in lowered):
        match = re.search(r"(\d{1,4})\s*(?:秒|seconds?|s)?", instruction)
        if match:
            timeout = int(match.group(1))
            if not 1 <= timeout <= 3600:
                raise ValueError("node timeout must be between 1 and 3600 seconds")
            return [
                UpdateNodeConfigCommand(
                    node_id=target,
                    config=next(node.config for node in manifest.nodes if node.id == target),
                    timeout_seconds=timeout,
                )
            ]
    remove = re.search(r"(?:删除|移除|remove|delete)\s*([a-z][a-z0-9_-]*)", lowered)
    if remove:
        return [RemoveNodeCommand(node_id=remove.group(1))]
    connect = re.search(
        r"([a-z][a-z0-9_-]*)\s*(?:连接到|连到|->|to)\s*([a-z][a-z0-9_-]*)",
        lowered,
    )
    if connect:
        from agent_contracts.solutions import ManifestEdge

        return [
            ConnectNodesCommand(edge=ManifestEdge(source=connect.group(1), target=connect.group(2)))
        ]
    raise ValueError(
        "instruction requires a configured planning model or an explicit graph command"
    )


def _referenced_capabilities(
    catalog: CapabilityCatalog,
    instruction: str,
) -> list[CapabilityManifest]:
    aliases = {
        "提取患者风险画像": "mronj.profile-extract",
        "校验结构化信息": "structured-data.validate",
        "计算颌骨坏死风险": "mronj.risk-score",
        "生成会诊建议": "mronj.consultation-generate",
        "整理最终业务结果": "response.compose",
        "按结构生成内容": "llm.structured-generate",
        "接收并整理论文": "paper.ingest",
        "解析论文结构": "paper.structure-parse",
        "理解论文片段": "paper.chunk-understand",
        "分析论文章节": "paper.section-analyze",
        "生成章节分析报告": "paper.section-synthesize",
        "生成论文分析报告": "paper.synthesize",
        "导出论文分析结果": "paper.export",
    }
    selected_ids = {
        capability_id
        for alias, capability_id in aliases.items()
        if alias.lower() in instruction
    }
    values = [
        item
        for item in catalog.all()
        if item.id != "control.dynamic-agent"
        and (
            item.id.lower() in instruction
            or item.display_name.lower() in instruction
            or item.id in selected_ids
        )
    ]
    return values


def _open_configuration_commands(
    manifest: SolutionManifest,
    instruction: str,
    *,
    selected_node_ids: list[str],
    catalog: CapabilityCatalog,
) -> list[GraphCommand]:
    changes: dict[str, object] = {}
    explicit_values = {
        match.group(1): match.group(2).strip("\"'")
        for match in re.finditer(
            r"\b([a-z][a-z0-9_]*)\s*=\s*(\"[^\"]*\"|'[^']*'|[^，,；;\s]+)",
            instruction,
            re.IGNORECASE,
        )
    }
    lowered = instruction.lower()

    threshold = re.search(
        r"(?:confidence|置信度(?:阈值)?|阈值)[^\d]{0,12}(\d+(?:\.\d+)?)\s*%?",
        instruction,
        re.IGNORECASE,
    )
    if threshold:
        value = float(threshold.group(1))
        changes["confidence_threshold"] = value / 100 if value > 1 else value
    if any(marker in lowered for marker in ("中文", "chinese", "zh-cn")):
        changes["output_language"] = "zh-CN"
    elif any(marker in lowered for marker in ("英文", "english")):
        changes["output_language"] = "en"
    if any(marker in lowered for marker in ("深度分析", "深度模式", "deep")):
        changes["analysis_depth"] = "deep"
    elif any(marker in lowered for marker in ("精简分析", "精简模式", "compact")):
        changes["analysis_depth"] = "compact"
    elif any(marker in lowered for marker in ("标准分析", "标准模式", "standard")):
        changes["analysis_depth"] = "standard"
    evidence = re.search(
        r"(?:最多|maximum|max)?\s*([1-3])\s*(?:个|条)?\s*(?:证据|evidence)",
        instruction,
        re.IGNORECASE,
    )
    if evidence:
        changes["max_evidence_links"] = int(evidence.group(1))
    goal = re.search(
        r"(?:分析目标|analysis_goal)(?:改为|设置为|为|=)\s*(.+)",
        instruction,
    )
    if goal:
        changes["analysis_goal"] = goal.group(1).strip("。 ")

    node_by_id = {node.id: node for node in manifest.nodes}
    target_ids = selected_node_ids or list(node_by_id)
    commands: list[GraphCommand] = []
    for node_id in target_ids:
        node = node_by_id.get(node_id)
        if node is None:
            continue
        capability = catalog.require(node.capability.id, node.capability.version)
        allowed_names = {
            pointer.removeprefix("/")
            for pointer in capability.customer_overridable_fields
            if pointer.count("/") == 1
        }
        properties = capability.config_schema.get("properties", {})
        if not isinstance(properties, dict):
            properties = {}
        applicable = {
            name: value
            for name, value in changes.items()
            if name in allowed_names
        }
        for name, raw_value in explicit_values.items():
            if name not in allowed_names:
                continue
            schema = properties.get(name, {})
            applicable[name] = _coerce_open_config_value(
                raw_value,
                schema if isinstance(schema, dict) else {},
            )
        if applicable:
            commands.append(
                UpdateNodeConfigCommand(
                    node_id=node_id,
                    config={**node.config, **applicable},
                )
            )
    return commands


def _coerce_open_config_value(raw_value: str, schema: dict[str, object]) -> object:
    value_type = schema.get("type")
    if value_type == "boolean":
        lowered = raw_value.lower()
        if lowered in {"true", "1", "yes", "on", "是", "开启"}:
            return True
        if lowered in {"false", "0", "no", "off", "否", "关闭"}:
            return False
        raise ValueError(f"invalid boolean configuration value: {raw_value}")
    if value_type == "integer":
        return int(raw_value)
    if value_type == "number":
        return float(raw_value)
    return raw_value


def _requests_consultation_removal(instruction: str) -> bool:
    normalized = re.sub(r"\s+", "", instruction.lower())
    return any(
        marker in normalized
        for marker in (
            "不需要会诊",
            "不要会诊",
            "不生成会诊",
            "不想生成会诊",
            "不想要会诊",
            "不用生成会诊",
            "删除会诊",
            "移除会诊",
            "去掉会诊",
            "取消会诊",
            "只输出风险评估",
            "仅输出风险评估",
            "只需要风险评估",
            "仅需要风险评估",
        )
    )


def _node_index(data: dict[str, object], node_id: str) -> int:
    nodes = data["nodes"]
    assert isinstance(nodes, list)
    for index, node in enumerate(nodes):
        if isinstance(node, dict) and node.get("id") == node_id:
            return index
    raise ValueError(f"unknown node: {node_id}")


def _edge_index(data: dict[str, object], source: str, target: str) -> int:
    edges = data["edges"]
    assert isinstance(edges, list)
    for index, edge in enumerate(edges):
        if isinstance(edge, dict) and edge.get("source") == source and edge.get("target") == target:
            return index
    raise ValueError(f"unknown edge: {source}->{target}")


def _changed_pointers(before: object, after: object, prefix: str = "") -> set[str]:
    if isinstance(before, dict) and isinstance(after, dict):
        changed: set[str] = set()
        for key in set(before) | set(after):
            pointer = f"{prefix}/{_escape_pointer(str(key))}"
            if key not in before or key not in after:
                changed.add(pointer)
            else:
                changed.update(_changed_pointers(before[key], after[key], pointer))
        return changed
    if before != after:
        return {prefix or "/"}
    return set()


def _escape_pointer(value: str) -> str:
    return value.replace("~", "~0").replace("/", "~1")


def _create_parallel_group(
    data: dict[str, object],
    node_ids: list[str],
) -> tuple[set[str], list[dict[str, object]]]:
    selected = set(node_ids)
    if len(selected) != len(node_ids):
        raise ValueError("parallel group contains duplicate nodes")
    for node_id in selected:
        _node_index(data, node_id)
    edges = data["edges"]
    entrypoints = data["entrypoints"]
    assert isinstance(edges, list)
    assert isinstance(entrypoints, list)
    internal = [
        edge
        for edge in edges
        if isinstance(edge, dict)
        and edge.get("source") in selected
        and edge.get("target") in selected
    ]
    incoming_count = {node_id: 0 for node_id in selected}
    outgoing_count = {node_id: 0 for node_id in selected}
    for edge in internal:
        incoming_count[str(edge["target"])] += 1
        outgoing_count[str(edge["source"])] += 1
    starts = [node_id for node_id in node_ids if incoming_count[node_id] == 0]
    ends = [node_id for node_id in node_ids if outgoing_count[node_id] == 0]
    if (
        len(starts) != 1
        or len(ends) != 1
        or len(internal) != len(selected) - 1
        or any(value > 1 for value in incoming_count.values())
        or any(value > 1 for value in outgoing_count.values())
    ):
        raise ValueError("selected nodes must form one linear chain before parallelization")
    start = starts[0]
    end = ends[0]
    incoming = [
        edge
        for edge in edges
        if isinstance(edge, dict)
        and edge.get("target") == start
        and edge.get("source") not in selected
    ]
    outgoing = [
        edge
        for edge in edges
        if isinstance(edge, dict)
        and edge.get("source") == end
        and edge.get("target") not in selected
    ]
    if any(edge.get("condition") is not None for edge in [*incoming, *outgoing]):
        raise ValueError("conditional paths cannot be converted to a parallel group automatically")

    retained = [
        edge
        for edge in edges
        if not (
            isinstance(edge, dict)
            and (
                (
                    edge.get("source") in selected
                    and edge.get("target") in selected
                )
                or (
                    edge.get("target") == start
                    and edge.get("source") not in selected
                )
                or (
                    edge.get("source") == end
                    and edge.get("target") not in selected
                )
            )
        )
    ]
    for source_edge in incoming:
        for node_id in node_ids:
            retained.append(
                {
                    **deepcopy(source_edge),
                    "target": node_id,
                }
            )
    for target_edge in outgoing:
        for node_id in node_ids:
            retained.append(
                {
                    **deepcopy(target_edge),
                    "source": node_id,
                }
            )
    data["edges"] = _deduplicate_edges(retained)

    for entrypoint in entrypoints:
        if not isinstance(entrypoint, dict):
            continue
        current = list(entrypoint.get("start_nodes") or [])
        if start in current:
            entrypoint["start_nodes"] = list(
                dict.fromkeys(
                    item
                    for existing in current
                    for item in (node_ids if existing == start else [existing])
                )
            )
    boundary = {
        str(edge["source"]) for edge in incoming
    } | {
        str(edge["target"]) for edge in outgoing
    }
    return (
        selected | boundary,
        [
            {"op": "replace", "path": "/edges", "value": deepcopy(data["edges"])},
            {
                "op": "replace",
                "path": "/entrypoints",
                "value": deepcopy(data["entrypoints"]),
            },
        ],
    )


def _deduplicate_edges(edges: list[object]) -> list[object]:
    unique: dict[tuple[str, str, str], object] = {}
    for edge in edges:
        if not isinstance(edge, dict):
            continue
        key = (
            str(edge.get("source")),
            str(edge.get("target")),
            repr(edge.get("condition")),
        )
        unique[key] = edge
    return list(unique.values())
