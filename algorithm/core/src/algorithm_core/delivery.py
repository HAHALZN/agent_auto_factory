from __future__ import annotations

from collections import defaultdict, deque

from agent_contracts import (
    CapabilityKind,
    DeliveryManifest,
    ExecutionPlan,
    ExecutionSegment,
    ExecutionTarget,
    SolutionLock,
    SolutionManifest,
    content_sha256,
)
from agent_contracts.solutions import DeliveryCapability, DynamicAgentConfig, LockedCapability

from algorithm_core.catalog import CapabilityCatalog


class RuntimeClassifier:
    def __init__(
        self,
        catalog: CapabilityCatalog,
        *,
        interactive_budget_seconds: float = 30.0,
        fan_out_threshold: int = 20,
    ) -> None:
        self.catalog = catalog
        self.interactive_budget_seconds = interactive_budget_seconds
        self.fan_out_threshold = fan_out_threshold

    def classify(self, manifest: SolutionManifest) -> ExecutionPlan:
        ordered = _topological_order(manifest)
        segments: list[ExecutionSegment] = []
        active_target: ExecutionTarget | None = None
        active_nodes: list[str] = []
        active_p95 = 0.0
        active_timeout = 0
        active_reasons: set[str] = set()

        def flush() -> None:
            nonlocal active_target, active_nodes, active_p95, active_timeout, active_reasons
            if active_target is None:
                return
            segments.append(
                ExecutionSegment(
                    id=f"segment_{len(segments) + 1}",
                    target=active_target,
                    node_ids=active_nodes,
                    estimated_p95_seconds=active_p95,
                    hard_timeout_seconds=active_timeout,
                    reasons=sorted(active_reasons),
                )
            )
            active_target = None
            active_nodes = []
            active_p95 = 0.0
            active_timeout = 0
            active_reasons = set()

        for node_id in ordered:
            node = next(item for item in manifest.nodes if item.id == node_id)
            capability = self.catalog.require(node.capability.id, node.capability.version)
            profile = capability.execution_profile
            reasons: set[str] = set()
            target = ExecutionTarget.LANGGRAPH
            p95 = profile.p95_seconds
            timeout = profile.hard_timeout_seconds
            if node.capability.id == "control.dynamic-agent":
                config = DynamicAgentConfig.model_validate(node.config)
                p95 = float(config.max_total_seconds)
                timeout = config.max_total_seconds
                reasons.add("dynamic routing requires conversational execution")
            elif capability.kind is CapabilityKind.AGENT or profile.requires_interaction:
                reasons.add("capability requires interactive state")
            elif (
                profile.scheduling == "background"
                or profile.p95_seconds > self.interactive_budget_seconds
                or profile.expected_fan_out > self.fan_out_threshold
            ):
                target = ExecutionTarget.BACKGROUND_TASK
                if profile.scheduling == "background":
                    reasons.add("capability requests background scheduling")
                if profile.p95_seconds > self.interactive_budget_seconds:
                    reasons.add("p95 exceeds the interactive budget")
                if profile.expected_fan_out > self.fan_out_threshold:
                    reasons.add("fan-out exceeds the interactive threshold")
            else:
                reasons.add("capability fits the interactive LangGraph budget")
            if active_target is not None and active_target is not target:
                flush()
            active_target = target
            active_nodes.append(node.id)
            active_p95 += p95
            active_timeout += timeout
            active_reasons.update(reasons)
        flush()
        return ExecutionPlan(
            manifest_sha256=content_sha256(manifest),
            segments=segments,
            critical_path_p95_seconds=_critical_path_p95(manifest, self.catalog),
            interactive_budget_seconds=self.interactive_budget_seconds,
            fan_out_threshold=self.fan_out_threshold,
        )


class DeliveryClosureResolver:
    def __init__(self, catalog: CapabilityCatalog, *, runtime_version: str = "1.0.0") -> None:
        self.catalog = catalog
        self.runtime_version = runtime_version

    def resolve(self, manifest: SolutionManifest) -> tuple[SolutionLock, DeliveryManifest]:
        reasons: dict[tuple[str, str], str] = {}
        queue: deque[tuple[str, str, str]] = deque()
        node_by_capability: dict[tuple[str, str], list[str]] = defaultdict(list)
        for node in manifest.nodes:
            key = (node.capability.id, node.capability.version)
            node_by_capability[key].append(node.id)
            reason = "control" if node.capability.id.startswith("control.") else "direct"
            queue.append((*key, reason))
            if node.capability.id == "control.dynamic-agent":
                config = DynamicAgentConfig.model_validate(node.config)
                for allowed in config.allowed_capabilities:
                    queue.append((allowed.id, allowed.version, "dynamic_allowlist"))

        while queue:
            capability_id, version, reason = queue.popleft()
            key = (capability_id, version)
            if key in reasons:
                continue
            capability = self.catalog.require(capability_id, version)
            reasons[key] = reason
            for dependency in capability.dependencies:
                dep_id, dep_version = _exact_dependency(dependency)
                queue.append((dep_id, dep_version, "dependency"))
            compensation = capability.side_effects.compensation_capability
            if compensation:
                dep_id, dep_version = _resolve_reference(compensation, self.catalog)
                queue.append((dep_id, dep_version, "compensation"))

        delivery_capabilities: list[DeliveryCapability] = []
        locked: list[LockedCapability] = []
        for capability_id, version in sorted(reasons):
            capability = self.catalog.require(capability_id, version)
            delivery_capabilities.append(
                DeliveryCapability(
                    capability={
                        "id": capability.id,
                        "version": capability.version,
                        "content_sha256": capability.content_sha256,
                    },
                    executor_ref=capability.executor_ref,
                    image_digest=capability.image_digest,
                    reason=reasons[(capability_id, version)],
                )
            )
            node_ids = node_by_capability.get((capability_id, version), [])
            if not node_ids:
                node_ids = [
                    (
                        f"closure_{reasons[(capability_id, version)]}_"
                        f"{capability_id.replace('.', '_').replace('-', '_')}"
                    )
                ]
            for node_id in sorted(node_ids):
                locked.append(
                    LockedCapability(
                        node_id=node_id,
                        capability={
                            "id": capability.id,
                            "version": capability.version,
                            "content_sha256": capability.content_sha256,
                        },
                        executor_ref=capability.executor_ref,
                        image_digest=capability.image_digest,
                    )
                )
        resources = [
            *manifest.schema_refs,
            *manifest.prompt_refs,
            *manifest.policy_refs,
            *manifest.knowledge_refs,
            *manifest.model_profile_refs,
            *manifest.evaluation_refs,
            *[resource for node in manifest.nodes for resource in node.resource_bindings.values()],
        ]
        resources = list(
            {
                (resource.id, resource.version, resource.content_sha256): resource
                for resource in resources
            }.values()
        )
        resources.sort(key=lambda item: (item.id, item.version, item.content_sha256))
        lock = SolutionLock(
            solution_id=manifest.id,
            solution_version=manifest.version,
            manifest_sha256=content_sha256(manifest),
            runtime_version=self.runtime_version,
            capabilities=locked,
            resources=resources,
        )
        provisional = DeliveryManifest(
            solution_id=manifest.id,
            solution_version=manifest.version,
            manifest_sha256=content_sha256(manifest),
            runtime_version=self.runtime_version,
            capabilities=delivery_capabilities,
            resources=resources,
            runtime_adapters=sorted(
                {item.executor_ref.split(":", 1)[0] for item in delivery_capabilities}
            ),
            environment_dependencies=sorted(
                {
                    dependency
                    for capability_id, version in reasons
                    for dependency in self.catalog.require(capability_id, version).secret_refs
                }
            ),
        )
        delivery = provisional.model_copy(update={"delivery_sha256": content_sha256(provisional)})
        return lock, delivery


def _topological_order(manifest: SolutionManifest) -> list[str]:
    incoming = {node.id: 0 for node in manifest.nodes}
    outgoing: dict[str, list[str]] = defaultdict(list)
    for edge in manifest.edges:
        incoming[edge.target] += 1
        outgoing[edge.source].append(edge.target)
    queue = deque(sorted(node_id for node_id, degree in incoming.items() if degree == 0))
    ordered: list[str] = []
    while queue:
        current = queue.popleft()
        ordered.append(current)
        for target in sorted(outgoing[current]):
            incoming[target] -= 1
            if incoming[target] == 0:
                queue.append(target)
    if len(ordered) != len(manifest.nodes):
        raise ValueError("manifest is not a DAG")
    return ordered


def _critical_path_p95(manifest: SolutionManifest, catalog: CapabilityCatalog) -> float:
    outgoing: dict[str, list[str]] = defaultdict(list)
    incoming: dict[str, list[str]] = defaultdict(list)
    for edge in manifest.edges:
        outgoing[edge.source].append(edge.target)
        incoming[edge.target].append(edge.source)
    distance: dict[str, float] = {}
    node_by_id = {node.id: node for node in manifest.nodes}
    for node_id in _topological_order(manifest):
        node = node_by_id[node_id]
        if node.capability.id == "control.dynamic-agent":
            duration = float(DynamicAgentConfig.model_validate(node.config).max_total_seconds)
        else:
            duration = catalog.require(
                node.capability.id, node.capability.version
            ).execution_profile.p95_seconds
        distance[node_id] = duration + max(
            (distance[source] for source in incoming[node_id]),
            default=0.0,
        )
    return max(distance.values(), default=0.0)


def _exact_dependency(reference: str) -> tuple[str, str]:
    if "@" not in reference:
        raise ValueError(f"dependency must pin an exact version: {reference}")
    capability_id, version = reference.rsplit("@", 1)
    if not capability_id or not version:
        raise ValueError(f"invalid dependency reference: {reference}")
    return capability_id, version


def _resolve_reference(reference: str, catalog: CapabilityCatalog) -> tuple[str, str]:
    if "@" in reference:
        return _exact_dependency(reference)
    matches = [item for item in catalog.all() if item.id == reference]
    if not matches:
        raise KeyError(f"unknown capability: {reference}")
    selected = matches[-1]
    return selected.id, selected.version
