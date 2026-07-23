from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import Field, model_validator

from agent_contracts.base import JsonObject, SemanticVersion, Sha256, StrictModel
from agent_contracts.capabilities import CapabilityRef
from agent_contracts.common import ApprovalPolicy, RetryPolicy


class ConditionOperator(StrEnum):
    EXISTS = "exists"
    EQ = "eq"
    IN = "in"
    AND = "and"
    OR = "or"
    NOT = "not"


class ConditionExpression(StrictModel):
    operator: ConditionOperator
    path: str | None = None
    value: Any = None
    operands: list[ConditionExpression] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_shape(self) -> ConditionExpression:
        if self.operator in {ConditionOperator.EXISTS, ConditionOperator.EQ, ConditionOperator.IN}:
            if not self.path or self.operands:
                raise ValueError(f"{self.operator} requires path and forbids operands")
        elif self.operator is ConditionOperator.NOT:
            if len(self.operands) != 1 or self.path is not None:
                raise ValueError("not requires exactly one operand")
        elif len(self.operands) < 2 or self.path is not None:
            raise ValueError("and/or require at least two operands")
        return self


class ManifestEntrypoint(StrictModel):
    name: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    input_schema_ref: str
    output_schema_ref: str
    start_nodes: list[str] = Field(min_length=1)


class ManifestNode(StrictModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    capability: CapabilityRef
    config: JsonObject = Field(default_factory=dict)
    input_mapping: dict[str, str] = Field(default_factory=dict)
    output_mapping: dict[str, str] = Field(default_factory=dict)
    timeout_seconds: int = Field(default=120, gt=0, le=3600)
    retry: RetryPolicy = Field(default_factory=RetryPolicy)
    approval: ApprovalPolicy = Field(default_factory=ApprovalPolicy)
    allowed_capabilities: list[CapabilityRef] | None = None


class ManifestEdge(StrictModel):
    source: str
    source_port: str = "output"
    target: str
    target_port: str = "input"
    condition: ConditionExpression | None = None


class VersionedResourceRef(StrictModel):
    id: str
    version: SemanticVersion
    content_sha256: Sha256


class SolutionManifest(StrictModel):
    schema_version: str = "solution.manifest.v1"
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")
    version: SemanticVersion
    name: str = Field(min_length=1)
    description: str = ""
    runtime_compatibility: str = ">=1.0.0,<2.0.0"
    entrypoints: list[ManifestEntrypoint] = Field(min_length=1)
    nodes: list[ManifestNode] = Field(min_length=1)
    edges: list[ManifestEdge] = Field(default_factory=list)
    schema_refs: list[VersionedResourceRef] = Field(default_factory=list)
    prompt_refs: list[VersionedResourceRef] = Field(default_factory=list)
    policy_refs: list[VersionedResourceRef] = Field(default_factory=list)
    knowledge_refs: list[VersionedResourceRef] = Field(default_factory=list)
    model_profile_refs: list[VersionedResourceRef] = Field(default_factory=list)
    evaluation_refs: list[VersionedResourceRef] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_graph(self) -> SolutionManifest:
        node_ids = [node.id for node in self.nodes]
        if len(node_ids) != len(set(node_ids)):
            raise ValueError("manifest node ids must be unique")
        entrypoint_names = [entrypoint.name for entrypoint in self.entrypoints]
        if len(entrypoint_names) != len(set(entrypoint_names)):
            raise ValueError("entrypoint names must be unique")
        known = set(node_ids)
        for entrypoint in self.entrypoints:
            missing = set(entrypoint.start_nodes) - known
            if missing:
                raise ValueError(f"entrypoint references unknown start nodes: {sorted(missing)}")
        adjacency: dict[str, set[str]] = {node_id: set() for node_id in known}
        for edge in self.edges:
            if edge.source not in known or edge.target not in known:
                raise ValueError(f"edge references unknown node: {edge.source}->{edge.target}")
            if edge.source == edge.target:
                raise ValueError("self edges are not allowed")
            adjacency[edge.source].add(edge.target)
        self._assert_acyclic(adjacency)
        return self

    @staticmethod
    def _assert_acyclic(adjacency: dict[str, set[str]]) -> None:
        temporary: set[str] = set()
        permanent: set[str] = set()

        def visit(node_id: str) -> None:
            if node_id in permanent:
                return
            if node_id in temporary:
                raise ValueError(f"manifest graph contains a cycle at {node_id}")
            temporary.add(node_id)
            for target in sorted(adjacency[node_id]):
                visit(target)
            temporary.remove(node_id)
            permanent.add(node_id)

        for node_id in sorted(adjacency):
            visit(node_id)


class LockedCapability(StrictModel):
    node_id: str
    capability: CapabilityRef
    executor_ref: str
    image_digest: str | None = None


class SolutionLock(StrictModel):
    schema_version: str = "solution.lock.v1"
    solution_id: str
    solution_version: SemanticVersion
    manifest_sha256: Sha256
    runtime_version: SemanticVersion
    capabilities: list[LockedCapability]
    resources: list[VersionedResourceRef] = Field(default_factory=list)
    artifact_sha256: Sha256 | None = None


class ManifestEditProposal(StrictModel):
    id: str
    build_id: str
    kind: str
    base_revision: int = Field(ge=1)
    patch: list[dict[str, Any]]
    impact_summary: list[str] = Field(default_factory=list)
    affected_nodes: list[str] = Field(default_factory=list)
    invalidated_evidence: list[str] = Field(default_factory=list)
    valid: bool
    validation_errors: list[str] = Field(default_factory=list)
