from __future__ import annotations

import pytest
from agent_contracts.capabilities import (
    CapabilityKind,
    CapabilityManifest,
    CapabilityRef,
    CapabilityStatus,
)
from agent_contracts.solutions import (
    ManifestEdge,
    ManifestEntrypoint,
    ManifestNode,
    SolutionManifest,
)
from capability_registry import (
    CapabilityQuery,
    CapabilityRegistry,
    ManifestValidationError,
    ManifestValidator,
    is_schema_compatible,
)


def capability(
    name: str,
    *,
    input_schema: dict | None = None,
    output_schema: dict | None = None,
    kind: CapabilityKind = CapabilityKind.TASK,
    permissions: list[str] | None = None,
) -> CapabilityManifest:
    return CapabilityManifest(
        id=name,
        version="1.0.0",
        owner="platform",
        kind=kind,
        status=CapabilityStatus.STABLE,
        input_schema=input_schema or {"type": "object"},
        output_schema=output_schema or {"type": "object"},
        permissions=permissions or [],
        executor_ref=name,
    )


def test_schema_compatibility_requires_target_fields() -> None:
    compatible, errors = is_schema_compatible(
        {"type": "object", "properties": {"name": {"type": "string"}}},
        {
            "type": "object",
            "properties": {"name": {"type": "string"}, "age": {"type": "integer"}},
            "required": ["name", "age"],
        },
    )
    assert compatible is False
    assert any("age" in error for error in errors)


def test_query_applies_permissions_before_returning_candidates() -> None:
    registry = CapabilityRegistry(
        [capability("safe"), capability("restricted", permissions=["patient.read"])]
    )
    result = registry.query(CapabilityQuery(workspace_id="workspace-a", runtime_version="1.0.0"))
    assert [item.id for item in result] == ["safe"]


def test_manifest_validator_checks_edge_contracts() -> None:
    registry = CapabilityRegistry(
        [
            capability(
                "source",
                output_schema={
                    "type": "object",
                    "properties": {"profile": {"type": "string"}},
                    "required": ["profile"],
                },
            ),
            capability(
                "target",
                input_schema={
                    "type": "object",
                    "properties": {"profile": {"type": "object"}},
                    "required": ["profile"],
                },
            ),
        ]
    )
    manifest = SolutionManifest(
        id="test.solution",
        version="1.0.0",
        name="Test",
        entrypoints=[
            ManifestEntrypoint(
                name="start",
                input_schema_ref="input.json",
                output_schema_ref="output.json",
                start_nodes=["source"],
            )
        ],
        nodes=[
            ManifestNode(id="source", capability=CapabilityRef(id="source", version="1.0.0")),
            ManifestNode(id="target", capability=CapabilityRef(id="target", version="1.0.0")),
        ],
        edges=[ManifestEdge(source="source", target="target")],
    )
    with pytest.raises(ManifestValidationError, match="not compatible"):
        ManifestValidator(registry, runtime_version="1.0.0").validate(manifest)


def test_manifest_validator_carries_upstream_state_across_multiple_edges() -> None:
    registry = CapabilityRegistry(
        [
            capability(
                "source",
                output_schema={
                    "type": "object",
                    "properties": {"document": {"type": "string"}},
                    "required": ["document"],
                    "additionalProperties": True,
                },
            ),
            capability(
                "middle",
                input_schema={
                    "type": "object",
                    "properties": {"document": {"type": "string"}},
                    "required": ["document"],
                    "additionalProperties": True,
                },
                output_schema={
                    "type": "object",
                    "properties": {"chunks": {"type": "array"}},
                    "required": ["chunks"],
                    "additionalProperties": True,
                },
            ),
            capability(
                "target",
                input_schema={
                    "type": "object",
                    "properties": {
                        "document": {"type": "string"},
                        "chunks": {"type": "array"},
                    },
                    "required": ["document", "chunks"],
                    "additionalProperties": True,
                },
            ),
        ]
    )
    manifest = SolutionManifest(
        id="stateful.solution",
        version="1.0.0",
        name="Stateful",
        entrypoints=[
            ManifestEntrypoint(
                name="start",
                input_schema_ref="input.json",
                output_schema_ref="output.json",
                start_nodes=["source"],
            )
        ],
        nodes=[
            ManifestNode(id=name, capability=CapabilityRef(id=name, version="1.0.0"))
            for name in ("source", "middle", "target")
        ],
        edges=[
            ManifestEdge(source="source", target="middle"),
            ManifestEdge(source="middle", target="target"),
        ],
    )

    ManifestValidator(registry, runtime_version="1.0.0").validate(manifest)


def test_agent_requires_explicit_allowlist() -> None:
    registry = CapabilityRegistry([capability("planner", kind=CapabilityKind.AGENT)])
    manifest = SolutionManifest(
        id="agent.solution",
        version="1.0.0",
        name="Agent",
        entrypoints=[
            ManifestEntrypoint(
                name="start",
                input_schema_ref="input.json",
                output_schema_ref="output.json",
                start_nodes=["planner"],
            )
        ],
        nodes=[ManifestNode(id="planner", capability=CapabilityRef(id="planner", version="1.0.0"))],
    )
    with pytest.raises(ManifestValidationError, match="allowlist"):
        ManifestValidator(registry, runtime_version="1.0.0").validate(manifest)


def test_manifest_rejects_nodes_unreachable_from_every_entrypoint() -> None:
    registry = CapabilityRegistry([capability("source"), capability("orphan")])
    manifest = SolutionManifest(
        id="disconnected.solution",
        version="1.0.0",
        name="Disconnected",
        entrypoints=[
            ManifestEntrypoint(
                name="start",
                input_schema_ref="input.json",
                output_schema_ref="output.json",
                start_nodes=["source"],
            )
        ],
        nodes=[
            ManifestNode(id="source", capability=CapabilityRef(id="source", version="1.0.0")),
            ManifestNode(id="orphan", capability=CapabilityRef(id="orphan", version="1.0.0")),
        ],
    )
    with pytest.raises(ManifestValidationError, match=r"unreachable.*orphan"):
        ManifestValidator(registry, runtime_version="1.0.0").validate(manifest)
