from __future__ import annotations

import re
from copy import deepcopy

from agent_contracts import GraphCommand, SolutionManifest
from agent_contracts.common import ApprovalPolicy
from agent_contracts.solutions import (
    AddDynamicAgentNodeCommand,
    AddNodeCommand,
    BindNodeResourceCommand,
    ConnectNodesCommand,
    DisconnectNodesCommand,
    ManifestNode,
    RemoveBusinessBlockCommand,
    RemoveNodeCommand,
    ReplaceCapabilityCommand,
    SetEdgeConditionCommand,
    SetEntrypointCommand,
    SetNodeApprovalCommand,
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
) -> list[GraphCommand]:
    selected = selected_node_ids or []
    lowered = instruction.lower()
    node_ids = [node.id for node in manifest.nodes]
    mentioned = [node_id for node_id in node_ids if node_id in instruction]
    target = mentioned[0] if mentioned else selected[0] if selected else None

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
