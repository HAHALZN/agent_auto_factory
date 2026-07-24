from __future__ import annotations

from collections import defaultdict, deque

from agent_contracts.capabilities import (
    CapabilityKind,
    CapabilityManifest,
    CapabilityStatus,
)
from agent_contracts.solutions import SolutionManifest
from jsonschema import Draft202012Validator
from packaging.specifiers import SpecifierSet
from packaging.version import Version

from capability_registry.errors import CapabilityNotFound, ManifestValidationError
from capability_registry.registry import CapabilityRegistry
from capability_registry.schema_compatibility import (
    is_schema_compatible,
    resolve_schema_port,
)


class ManifestValidator:
    def __init__(self, registry: CapabilityRegistry, *, runtime_version: str) -> None:
        self.registry = registry
        self.runtime_version = runtime_version

    def validate(self, manifest: SolutionManifest) -> None:
        errors: list[str] = []
        capabilities = {}
        reachable = self._reachable_nodes(manifest)
        unreachable = sorted({node.id for node in manifest.nodes} - reachable)
        if unreachable:
            errors.append(
                "manifest contains nodes unreachable from every entrypoint: "
                + ", ".join(unreachable)
            )
        for node in manifest.nodes:
            try:
                capability = self.registry.require(node.capability.id, node.capability.version)
            except CapabilityNotFound as exc:
                errors.append(str(exc))
                continue
            capabilities[node.id] = capability
            if capability.status not in {CapabilityStatus.VERIFIED, CapabilityStatus.STABLE}:
                errors.append(f"node {node.id} references unpublished capability")
            if Version(self.runtime_version) not in SpecifierSet(capability.runtime_compatibility):
                errors.append(f"node {node.id} is incompatible with runtime {self.runtime_version}")
            if node.capability.content_sha256 and (
                node.capability.content_sha256 != capability.content_sha256
            ):
                errors.append(f"node {node.id} capability hash does not match registry")
            errors.extend(
                f"node {node.id} config: {error.message}"
                for error in Draft202012Validator(capability.config_schema).iter_errors(
                    node.config
                )
            )
            slot_by_name = {slot.name: slot for slot in capability.resource_slots}
            unknown_slots = set(node.resource_bindings) - set(slot_by_name)
            if unknown_slots:
                errors.append(
                    f"node {node.id} has unknown resource bindings: {sorted(unknown_slots)}"
                )
            missing_slots = {
                name
                for name, slot in slot_by_name.items()
                if slot.required and name not in node.resource_bindings
            }
            if missing_slots:
                errors.append(
                    f"node {node.id} is missing required resources: {sorted(missing_slots)}"
                )
            if capability.kind is CapabilityKind.AGENT:
                if node.allowed_capabilities is None:
                    errors.append(f"agent node {node.id} requires an explicit capability allowlist")
                for allowed_ref in node.allowed_capabilities or []:
                    try:
                        self.registry.require(allowed_ref.id, allowed_ref.version)
                    except CapabilityNotFound as exc:
                        errors.append(f"agent node {node.id}: {exc}")

        self._validate_state_flow(manifest, capabilities, errors)

        if errors:
            raise ManifestValidationError(errors)

    @staticmethod
    def _validate_state_flow(
        manifest: SolutionManifest,
        capabilities: dict[str, CapabilityManifest],
        errors: list[str],
    ) -> None:
        """Validate edges against the cumulative runtime state.

        Executors return a state object containing upstream fields plus their
        declared outputs. Comparing only one capability's direct output to the
        next input rejects valid pipelines as soon as a downstream node needs a
        field produced more than one hop earlier.
        """

        incoming = defaultdict(list)
        outgoing = defaultdict(list)
        indegree = {node.id: 0 for node in manifest.nodes}
        for edge in manifest.edges:
            incoming[edge.target].append(edge)
            outgoing[edge.source].append(edge)
            indegree[edge.target] += 1
        queue = deque(sorted(node_id for node_id, degree in indegree.items() if degree == 0))
        cumulative: dict[str, dict[str, object]] = {}
        while queue:
            node_id = queue.popleft()
            capability = capabilities.get(node_id)
            if capability is not None:
                state_schema: dict[str, object] = {"type": "object", "properties": {}}
                default_edges = [
                    edge
                    for edge in incoming[node_id]
                    if edge.source_port in {"", "output"}
                    and edge.target_port in {"", "input"}
                    and edge.source in cumulative
                ]
                for edge in default_edges:
                    state_schema = _merge_object_schemas(
                        state_schema,
                        cumulative[edge.source],
                    )
                if default_edges:
                    target_schema = capability.input_schema
                    compatible, reasons = is_schema_compatible(
                        state_schema,
                        target_schema,
                    )
                    if not compatible:
                        sources = ",".join(sorted(edge.source for edge in default_edges))
                        errors.extend(
                            f"edge {sources}->{node_id}: {reason}" for reason in reasons
                        )
                for edge in incoming[node_id]:
                    if edge in default_edges:
                        continue
                    source = capabilities.get(edge.source)
                    if source is None:
                        continue
                    try:
                        source_schema = resolve_schema_port(
                            source.output_schema,
                            edge.source_port,
                        )
                        target_schema = resolve_schema_port(
                            capability.input_schema,
                            edge.target_port,
                        )
                    except (KeyError, TypeError) as exc:
                        errors.append(f"edge {edge.source}->{edge.target}: {exc}")
                        continue
                    compatible, reasons = is_schema_compatible(
                        source_schema,
                        target_schema,
                    )
                    if not compatible:
                        errors.extend(
                            f"edge {edge.source}->{edge.target}: {reason}"
                            for reason in reasons
                        )
                cumulative[node_id] = _merge_object_schemas(
                    state_schema,
                    capability.output_schema,
                )
            for edge in outgoing[node_id]:
                indegree[edge.target] -= 1
                if indegree[edge.target] == 0:
                    queue.append(edge.target)

    @staticmethod
    def _reachable_nodes(manifest: SolutionManifest) -> set[str]:
        adjacency: dict[str, list[str]] = defaultdict(list)
        for edge in manifest.edges:
            adjacency[edge.source].append(edge.target)
        queue = deque(
            start_node
            for entrypoint in manifest.entrypoints
            for start_node in entrypoint.start_nodes
        )
        reachable: set[str] = set()
        while queue:
            node_id = queue.popleft()
            if node_id in reachable:
                continue
            reachable.add(node_id)
            queue.extend(adjacency[node_id])
        return reachable


def _merge_object_schemas(
    left: dict[str, object],
    right: dict[str, object],
) -> dict[str, object]:
    if left.get("type") != "object" or right.get("type") != "object":
        return dict(right)
    left_properties = left.get("properties")
    right_properties = right.get("properties")
    properties = {
        **(left_properties if isinstance(left_properties, dict) else {}),
        **(right_properties if isinstance(right_properties, dict) else {}),
    }
    left_required = left.get("required")
    right_required = right.get("required")
    required = list(
        dict.fromkeys(
            [
                *(left_required if isinstance(left_required, list) else []),
                *(right_required if isinstance(right_required, list) else []),
            ]
        )
    )
    merged: dict[str, object] = {
        "type": "object",
        "properties": properties,
    }
    if required:
        merged["required"] = required
    if left.get("additionalProperties") is True or right.get("additionalProperties") is True:
        merged["additionalProperties"] = True
    return merged
