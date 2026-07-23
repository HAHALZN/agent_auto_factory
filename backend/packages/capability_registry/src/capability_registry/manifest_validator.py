from __future__ import annotations

from collections import defaultdict, deque

from agent_contracts.capabilities import CapabilityKind, CapabilityStatus
from agent_contracts.solutions import SolutionManifest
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
            if capability.kind is CapabilityKind.AGENT:
                if node.allowed_capabilities is None:
                    errors.append(f"agent node {node.id} requires an explicit capability allowlist")
                for allowed_ref in node.allowed_capabilities or []:
                    try:
                        self.registry.require(allowed_ref.id, allowed_ref.version)
                    except CapabilityNotFound as exc:
                        errors.append(f"agent node {node.id}: {exc}")

        for edge in manifest.edges:
            source = capabilities.get(edge.source)
            target = capabilities.get(edge.target)
            if source is None or target is None:
                continue
            try:
                source_schema = resolve_schema_port(source.output_schema, edge.source_port)
                target_schema = resolve_schema_port(target.input_schema, edge.target_port)
            except (KeyError, TypeError) as exc:
                errors.append(f"edge {edge.source}->{edge.target}: {exc}")
                continue
            compatible, reasons = is_schema_compatible(source_schema, target_schema)
            if not compatible:
                errors.extend(
                    f"edge {edge.source}->{edge.target}: {reason}" for reason in reasons
                )

        if errors:
            raise ManifestValidationError(errors)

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
