from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Collection

from agent_contracts import (
    CapabilityKind,
    CapabilityManifest,
    CapabilityStatus,
    DynamicAgentConfig,
    ValidationLevel,
)
from agent_contracts.solutions import ConditionOperator, ManifestEdge, SolutionManifest
from algorithm_runtime_engine import RuntimeGraphCompiler
from jsonschema import Draft202012Validator

from algorithm_core.catalog import CapabilityCatalog


class ManifestValidationError(ValueError):
    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors


class AlgorithmManifestValidator:
    def __init__(
        self,
        catalog: CapabilityCatalog,
        *,
        max_nodes: int = 30,
        max_dynamic_nodes: int = 3,
    ) -> None:
        self.catalog = catalog
        self.max_nodes = max_nodes
        self.max_dynamic_nodes = max_dynamic_nodes

    def validate(
        self,
        manifest: SolutionManifest,
        *,
        level: ValidationLevel = ValidationLevel.TEST,
        required_outputs: Collection[str] = (),
    ) -> None:
        errors: list[str] = []
        if len(manifest.nodes) > self.max_nodes:
            errors.append(f"manifest exceeds the {self.max_nodes} node limit")
        dynamic_nodes = [
            node for node in manifest.nodes if node.capability.id == "control.dynamic-agent"
        ]
        if len(dynamic_nodes) > self.max_dynamic_nodes:
            errors.append(f"manifest exceeds the {self.max_dynamic_nodes} dynamic node limit")

        reachable = self._reachable(manifest)
        unreachable = sorted({node.id for node in manifest.nodes} - reachable)
        if unreachable:
            errors.append(f"unreachable nodes: {', '.join(unreachable)}")

        capability_by_node = {}
        for node in manifest.nodes:
            try:
                capability = self.catalog.require(node.capability.id, node.capability.version)
            except KeyError as exc:
                errors.append(str(exc))
                continue
            capability_by_node[node.id] = capability
            if capability.status not in {CapabilityStatus.VERIFIED, CapabilityStatus.STABLE}:
                errors.append(f"node {node.id} references an unpublished capability")
            if (
                node.capability.content_sha256
                and node.capability.content_sha256 != capability.content_sha256
            ):
                errors.append(f"node {node.id} capability hash mismatch")
            config_errors = [
                error.message
                for error in Draft202012Validator(capability.config_schema).iter_errors(node.config)
            ]
            if config_errors:
                errors.extend(f"node {node.id} config: {message}" for message in config_errors)
            slot_by_name = {slot.name: slot for slot in capability.resource_slots}
            unknown_bindings = set(node.resource_bindings) - set(slot_by_name)
            if unknown_bindings:
                errors.append(
                    f"node {node.id} has unknown resource slots: {sorted(unknown_bindings)}"
                )
            missing_bindings = {
                name
                for name, slot in slot_by_name.items()
                if slot.required and name not in node.resource_bindings
            }
            if missing_bindings:
                errors.append(
                    f"node {node.id} is missing required resources: {sorted(missing_bindings)}"
                )
            if capability.side_effects.mode in {"write", "external"}:
                if capability.idempotency == "none":
                    errors.append(f"node {node.id} has a non-idempotent side effect")
                if capability.side_effects.requires_approval and not node.approval.required:
                    errors.append(f"node {node.id} requires an explicit approval policy")
                if not node.approval.required and not (
                    capability.side_effects.compensation_capability
                ):
                    errors.append(f"node {node.id} side effect lacks approval or compensation")
            if node.capability.id == "control.dynamic-agent":
                self._validate_dynamic_node(node.id, node.config, errors)
            elif capability.kind is CapabilityKind.AGENT and node.allowed_capabilities is None:
                errors.append(f"agent node {node.id} requires an explicit capability allowlist")

        outgoing = defaultdict(list)
        for edge in manifest.edges:
            outgoing[edge.source].append(edge)
        for source, edges in outgoing.items():
            conditional = [edge for edge in edges if edge.condition is not None]
            if conditional and len(conditional) != len(edges):
                errors.append(f"node {source} mixes conditional and unconditional edges")
            defaults = [
                edge
                for edge in conditional
                if edge.condition and edge.condition.operator is ConditionOperator.ALWAYS
            ]
            if len(defaults) > 1:
                errors.append(f"node {source} has more than one default edge")
            if level is ValidationLevel.RELEASE and conditional and not defaults:
                errors.append(f"node {source} conditional routing has no default edge")

        if not errors and level is not ValidationLevel.DRAFT:
            self._validate_state_flow(
                manifest,
                capability_by_node,
                errors,
                required_outputs=required_outputs,
            )

        if not errors and level is not ValidationLevel.DRAFT:
            try:
                RuntimeGraphCompiler().compile(
                    manifest=manifest,
                    entrypoint=manifest.entrypoints[0].name,
                    invoker=_unreachable_invoker,
                )
            except Exception as exc:
                errors.append(f"langgraph compile failed: {exc}")
        if level is ValidationLevel.RELEASE:
            terminals = {
                node.id
                for node in manifest.nodes
                if not any(edge.source == node.id for edge in manifest.edges)
            }
            if not terminals:
                errors.append("manifest has no terminal path")
            for node in manifest.nodes:
                release_capability = capability_by_node.get(node.id)
                if release_capability is None:
                    continue
                if release_capability.side_effects.requires_approval and not node.approval.required:
                    errors.append(f"node {node.id} is missing release approval")
        if errors:
            raise ManifestValidationError(errors)

    @staticmethod
    def _validate_state_flow(
        manifest: SolutionManifest,
        capability_by_node: dict[str, CapabilityManifest],
        errors: list[str],
        *,
        required_outputs: Collection[str],
    ) -> None:
        incoming: dict[str, set[str]] = defaultdict(set)
        incoming_edges: dict[str, list[ManifestEdge]] = defaultdict(list)
        outgoing: dict[str, set[str]] = defaultdict(set)
        for edge in manifest.edges:
            incoming[edge.target].add(edge.source)
            incoming_edges[edge.target].append(edge)
            outgoing[edge.source].add(edge.target)
        start_nodes = {
            node_id for entrypoint in manifest.entrypoints for node_id in entrypoint.start_nodes
        }
        node_by_id = {node.id: node for node in manifest.nodes}
        indegree = {node.id: len(incoming[node.id]) for node in manifest.nodes}
        queue = deque(sorted(node_id for node_id, degree in indegree.items() if degree == 0))
        must_after: dict[str, set[str]] = {}
        may_after: dict[str, set[str]] = {}
        while queue:
            node_id = queue.popleft()
            capability = capability_by_node.get(node_id)
            if capability is not None:
                predecessors = sorted(incoming[node_id])
                if not predecessors:
                    # The entrypoint schema is checked by the API. A start node may
                    # consume any declared runtime input, but it cannot satisfy a
                    # non-start node on a different path.
                    must_before = set(capability.requires)
                    may_before = set(capability.requires)
                else:
                    predecessor_must = [must_after[source] for source in predecessors]
                    predecessor_may = [may_after[source] for source in predecessors]
                    all_predecessors_required = all(
                        edge.condition is None for edge in incoming_edges[node_id]
                    )
                    must_before = (
                        set().union(*predecessor_must)
                        if all_predecessors_required
                        else set.intersection(*predecessor_must)
                    )
                    may_before = set().union(*predecessor_may)
                missing = set(capability.requires) - must_before
                if missing and node_id not in start_nodes:
                    errors.append(
                        f"node {node_id} requires fields not guaranteed on every incoming path: "
                        f"{sorted(missing)}"
                    )
                must_after[node_id] = must_before | set(capability.provides)
                may_after[node_id] = may_before | set(capability.provides)
                if capability.id == "control.dynamic-agent":
                    dynamic_config = DynamicAgentConfig.model_validate(node_by_id[node_id].config)
                    completion_required = dynamic_config.completion_schema.get(
                        "required",
                        [],
                    )
                    if isinstance(completion_required, list):
                        dynamic_fields = {str(item) for item in completion_required}
                        must_after[node_id].update(dynamic_fields)
                        may_after[node_id].update(dynamic_fields)
            for target in sorted(outgoing[node_id]):
                indegree[target] -= 1
                if indegree[target] == 0:
                    queue.append(target)
        terminals = [node.id for node in manifest.nodes if not outgoing[node.id]]
        terminal_states = [must_after[node_id] for node_id in terminals if node_id in must_after]
        guaranteed_outputs = set.intersection(*terminal_states) if terminal_states else set()
        missing_outputs = set(required_outputs) - guaranteed_outputs
        if missing_outputs:
            errors.append(
                "workflow cannot produce required outputs on every terminal path: "
                f"{sorted(missing_outputs)}"
            )

    def _validate_dynamic_node(
        self,
        node_id: str,
        config_data: dict[str, object],
        errors: list[str],
    ) -> None:
        try:
            config = DynamicAgentConfig.model_validate(config_data)
        except ValueError as exc:
            errors.append(f"dynamic node {node_id}: {exc}")
            return
        for allowed in config.allowed_capabilities:
            if allowed.id == "control.dynamic-agent":
                errors.append(f"dynamic node {node_id} cannot recursively allow itself")
                continue
            try:
                capability = self.catalog.require(allowed.id, allowed.version)
            except KeyError as exc:
                errors.append(f"dynamic node {node_id}: {exc}")
                continue
            if capability.id in {
                "paper.normalize",
                "paper.structure-parse",
                "paper.export",
            }:
                errors.append(
                    f"dynamic node {node_id} cannot allow fixed-boundary capability {capability.id}"
                )
            if capability.execution_profile.scheduling == "background":
                errors.append(
                    f"dynamic node {node_id} cannot allow background-only capability "
                    f"{capability.id}"
                )
            if allowed.content_sha256 and allowed.content_sha256 != capability.content_sha256:
                errors.append(f"dynamic node {node_id}: capability hash mismatch for {allowed.id}")

    @staticmethod
    def _reachable(manifest: SolutionManifest) -> set[str]:
        adjacency: dict[str, list[str]] = defaultdict(list)
        for edge in manifest.edges:
            adjacency[edge.source].append(edge.target)
        queue = deque(
            node_id for entrypoint in manifest.entrypoints for node_id in entrypoint.start_nodes
        )
        reachable: set[str] = set()
        while queue:
            node_id = queue.popleft()
            if node_id in reachable:
                continue
            reachable.add(node_id)
            queue.extend(adjacency[node_id])
        return reachable


async def _unreachable_invoker(*_: object) -> dict[str, object]:
    raise AssertionError("compile smoke test must not invoke a node")
