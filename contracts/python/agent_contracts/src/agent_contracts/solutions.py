from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from agent_contracts.base import JsonObject, SemanticVersion, Sha256, StrictModel
from agent_contracts.capabilities import CapabilityRef
from agent_contracts.common import ApprovalPolicy, RetryPolicy


class ConditionOperator(StrEnum):
    EXISTS = "exists"
    EQ = "eq"
    IN = "in"
    GT = "gt"
    GTE = "gte"
    LT = "lt"
    LTE = "lte"
    AND = "and"
    OR = "or"
    NOT = "not"
    ALWAYS = "always"


class ConditionExpression(StrictModel):
    operator: ConditionOperator
    path: str | None = None
    value: Any = None
    operands: list[ConditionExpression] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_shape(self) -> ConditionExpression:
        if self.operator in {
            ConditionOperator.EXISTS,
            ConditionOperator.EQ,
            ConditionOperator.IN,
            ConditionOperator.GT,
            ConditionOperator.GTE,
            ConditionOperator.LT,
            ConditionOperator.LTE,
        }:
            if not self.path or self.operands:
                raise ValueError(f"{self.operator} requires path and forbids operands")
        elif self.operator is ConditionOperator.ALWAYS:
            if self.path is not None or self.operands:
                raise ValueError("always forbids path and operands")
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


class VersionedResourceRef(StrictModel):
    id: str
    version: SemanticVersion
    content_sha256: Sha256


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
    resource_bindings: dict[str, VersionedResourceRef] = Field(default_factory=dict)


class ManifestEdge(StrictModel):
    source: str
    source_port: str = "output"
    target: str
    target_port: str = "input"
    condition: ConditionExpression | None = None


class BusinessBlockLocalizedText(StrictModel):
    """Human-facing business-block copy for one BCP-47 locale."""

    display_name: str = Field(min_length=1, max_length=300)
    goal: str = Field(default="", max_length=4_000)
    description: str = Field(default="", max_length=4_000)


class BusinessBlockSpec(StrictModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    display_name: str = Field(min_length=1)
    goal: str = ""
    description: str = ""
    node_ids: list[str] = Field(min_length=1)
    input_schema_ref: str | None = None
    output_schema_ref: str | None = None
    configurable_fields: list[str] = Field(default_factory=list)
    execution_mode: Literal["static", "dynamic"] = "static"
    customer_configurable: bool = True
    i18n: dict[str, BusinessBlockLocalizedText] = Field(default_factory=dict)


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
    business_blocks: list[BusinessBlockSpec] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_graph(self) -> SolutionManifest:
        node_ids = [node.id for node in self.nodes]
        if len(node_ids) != len(set(node_ids)):
            raise ValueError("manifest node ids must be unique")
        entrypoint_names = [entrypoint.name for entrypoint in self.entrypoints]
        if len(entrypoint_names) != len(set(entrypoint_names)):
            raise ValueError("entrypoint names must be unique")
        known = set(node_ids)
        block_ids = [block.id for block in self.business_blocks]
        if len(block_ids) != len(set(block_ids)):
            raise ValueError("business block ids must be unique")
        assigned_nodes: set[str] = set()
        for block in self.business_blocks:
            missing = set(block.node_ids) - known
            if missing:
                raise ValueError(
                    f"business block {block.id} references unknown nodes: {sorted(missing)}"
                )
            duplicates = set(block.node_ids) & assigned_nodes
            if duplicates:
                raise ValueError(
                    f"manifest nodes may belong to only one business block: {sorted(duplicates)}"
                )
            assigned_nodes.update(block.node_ids)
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


class DynamicAgentConfig(StrictModel):
    goal: str = Field(min_length=1, max_length=10_000)
    allowed_capabilities: list[CapabilityRef] = Field(min_length=1)
    completion_schema: JsonObject
    max_steps: int = Field(default=12, ge=1, le=100)
    max_total_seconds: int = Field(default=300, ge=1, le=3600)
    max_model_tokens: int = Field(default=30_000, ge=1)
    max_consecutive_failures: int = Field(default=3, ge=1, le=20)
    max_calls_per_capability: int = Field(default=2, ge=1, le=20)
    planning_policy: AdaptivePlanningPolicy | None = None


class GraphLayoutNode(StrictModel):
    node_id: str
    x: float
    y: float


class GraphLayout(StrictModel):
    nodes: list[GraphLayoutNode] = Field(default_factory=list)


class AddNodeCommand(StrictModel):
    command: Literal["add_node"] = "add_node"
    node: ManifestNode


class RemoveNodeCommand(StrictModel):
    command: Literal["remove_node"] = "remove_node"
    node_id: str


class ConnectNodesCommand(StrictModel):
    command: Literal["connect_nodes"] = "connect_nodes"
    edge: ManifestEdge


class DisconnectNodesCommand(StrictModel):
    command: Literal["disconnect_nodes"] = "disconnect_nodes"
    source: str
    target: str


class ReplaceCapabilityCommand(StrictModel):
    command: Literal["replace_capability"] = "replace_capability"
    node_id: str
    capability: CapabilityRef


class UpdateNodeConfigCommand(StrictModel):
    command: Literal["update_node_config"] = "update_node_config"
    node_id: str
    config: JsonObject = Field(default_factory=dict)
    timeout_seconds: int | None = Field(default=None, ge=1, le=3600)


class SetNodeApprovalCommand(StrictModel):
    command: Literal["set_node_approval"] = "set_node_approval"
    node_id: str
    approval: ApprovalPolicy


class SetEdgeConditionCommand(StrictModel):
    command: Literal["set_edge_condition"] = "set_edge_condition"
    source: str
    target: str
    condition: ConditionExpression


class SetEntrypointCommand(StrictModel):
    command: Literal["set_entrypoint"] = "set_entrypoint"
    entrypoint: ManifestEntrypoint


class AddDynamicAgentNodeCommand(StrictModel):
    command: Literal["add_dynamic_agent_node"] = "add_dynamic_agent_node"
    node_id: str
    config: DynamicAgentConfig


class UpdateAgentConfigCommand(StrictModel):
    command: Literal["update_agent_config"] = "update_agent_config"
    node_id: str
    config: DynamicAgentConfig


class SetAgentCapabilitiesCommand(StrictModel):
    command: Literal["set_agent_capabilities"] = "set_agent_capabilities"
    node_id: str
    allowed_capabilities: list[CapabilityRef]


class CreateParallelGroupCommand(StrictModel):
    command: Literal["create_parallel_group"] = "create_parallel_group"
    node_ids: list[str] = Field(min_length=2, max_length=10)


class CreateAndJoinCommand(StrictModel):
    command: Literal["create_and_join"] = "create_and_join"
    parallel_group_id: str = Field(min_length=1)
    source_node_ids: list[str] = Field(min_length=2, max_length=10)
    target_node_id: str


class UpsertBusinessBlockCommand(StrictModel):
    command: Literal["upsert_business_block"] = "upsert_business_block"
    block: BusinessBlockSpec


class RemoveBusinessBlockCommand(StrictModel):
    command: Literal["remove_business_block"] = "remove_business_block"
    block_id: str


class BindNodeResourceCommand(StrictModel):
    command: Literal["bind_node_resource"] = "bind_node_resource"
    node_id: str
    slot: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    resource: VersionedResourceRef


GraphCommand = Annotated[
    AddNodeCommand
    | RemoveNodeCommand
    | ConnectNodesCommand
    | DisconnectNodesCommand
    | ReplaceCapabilityCommand
    | UpdateNodeConfigCommand
    | SetNodeApprovalCommand
    | SetEdgeConditionCommand
    | SetEntrypointCommand
    | AddDynamicAgentNodeCommand
    | UpdateAgentConfigCommand
    | SetAgentCapabilitiesCommand
    | CreateParallelGroupCommand
    | CreateAndJoinCommand
    | UpsertBusinessBlockCommand
    | RemoveBusinessBlockCommand
    | BindNodeResourceCommand,
    Field(discriminator="command"),
]


class GraphValidationReport(StrictModel):
    valid: bool
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class CustomizationMode(StrEnum):
    CONFIGURE = "CONFIGURE"
    COMPOSE = "COMPOSE"
    RESOURCE_VERSION = "RESOURCE_VERSION"
    CAPABILITY_GAP = "CAPABILITY_GAP"


class CapabilityGap(StrictModel):
    required_input: list[str] = Field(default_factory=list)
    expected_output: list[str] = Field(default_factory=list)
    description: str


class ResourceDraft(StrictModel):
    id: str
    workspace_id: str
    resource_id: str
    resource_type: Literal["prompt", "schema", "policy", "knowledge", "model"]
    proposed_version: SemanticVersion
    content: JsonObject
    content_sha256: Sha256
    status: Literal["PENDING_APPROVAL", "APPROVED", "REJECTED"] = "PENDING_APPROVAL"
    target_node_id: str
    target_slot: str


class ScopeExpansion(StrictModel):
    required: bool = False
    from_block_ids: list[str] = Field(default_factory=list)
    to_block_ids: list[str] = Field(default_factory=list)
    reason: str = ""
    confirmed: bool = False


class GraphEditProposal(StrictModel):
    base_revision: int = Field(ge=0)
    commands: list[GraphCommand]
    patch: list[JsonObject] = Field(default_factory=list)
    manifest: SolutionManifest
    affected_nodes: list[str] = Field(default_factory=list)
    change_summary: list[str] = Field(default_factory=list)
    validation: GraphValidationReport
    request_id: str | None = None
    mode: CustomizationMode | None = None
    affected_block_ids: list[str] = Field(default_factory=list)
    scope_expansion: ScopeExpansion | None = None
    resource_drafts: list[ResourceDraft] = Field(default_factory=list)
    capability_gap: CapabilityGap | None = None


class WorkflowIntent(StrictModel):
    goal: str
    required_inputs: list[str] = Field(default_factory=list)
    required_outputs: list[str] = Field(default_factory=list)
    mandatory_steps: list[str] = Field(default_factory=list)
    branch_rules: list[str] = Field(default_factory=list)
    approval_rules: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    needs_dynamic_planning: bool = False


class InvokeDecision(StrictModel):
    action: Literal["invoke"] = "invoke"
    capability: CapabilityRef
    reason: str = ""


class FinishDecision(StrictModel):
    action: Literal["finish"] = "finish"
    reason: str = ""


PlannerDecision = Annotated[
    InvokeDecision | FinishDecision,
    Field(discriminator="action"),
]


class AdaptivePlanningPolicy(StrictModel):
    locked_capabilities: list[CapabilityRef] = Field(min_length=1, max_length=8)
    preferred_capabilities: list[CapabilityRef] = Field(default_factory=list)
    forbidden_capability_ids: list[str] = Field(default_factory=list)
    stop_conditions: list[str] = Field(default_factory=list)
    max_preview_steps: int = Field(default=3, ge=1, le=3)
    max_total_steps: int = Field(default=12, ge=1, le=12)
    max_no_progress_steps: int = Field(default=2, ge=1, le=2)


class AdaptivePlanStep(StrictModel):
    ordinal: int = Field(ge=1)
    capability: CapabilityRef
    reason: str = ""
    expected_provides: list[str] = Field(default_factory=list)


class PlannerAudit(StrictModel):
    planner: Literal["deterministic", "model", "model_fallback"]
    policy_sha256: Sha256
    eligible_capability_ids: list[str] = Field(default_factory=list)
    rejected: dict[str, str] = Field(default_factory=dict)
    missing_information: list[str] = Field(default_factory=list)
    stop_reason: str | None = None
    warnings: list[str] = Field(default_factory=list)


class AdaptivePlanSpecV2(StrictModel):
    schema_version: Literal["adaptive.plan.v2"] = "adaptive.plan.v2"
    goal: str = Field(min_length=1)
    policy: AdaptivePlanningPolicy
    preview: list[AdaptivePlanStep] = Field(min_length=1, max_length=3)
    audit: PlannerAudit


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
    base_revision: int = Field(ge=0)
    patch: list[dict[str, Any]]
    impact_summary: list[str] = Field(default_factory=list)
    affected_nodes: list[str] = Field(default_factory=list)
    invalidated_evidence: list[str] = Field(default_factory=list)
    valid: bool
    validation_errors: list[str] = Field(default_factory=list)


class ValidationLevel(StrEnum):
    DRAFT = "draft"
    TEST = "test"
    RELEASE = "release"


class ExecutionTarget(StrEnum):
    LANGGRAPH = "LANGGRAPH"
    BACKGROUND_TASK = "BACKGROUND_TASK"


class ExecutionSegment(StrictModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    target: ExecutionTarget
    node_ids: list[str] = Field(min_length=1)
    estimated_p95_seconds: float = Field(ge=0)
    hard_timeout_seconds: int = Field(gt=0)
    reasons: list[str] = Field(default_factory=list)


class ExecutionPlan(StrictModel):
    schema_version: Literal["execution.plan.v1"] = "execution.plan.v1"
    manifest_sha256: Sha256
    segments: list[ExecutionSegment] = Field(min_length=1)
    critical_path_p95_seconds: float = Field(ge=0)
    interactive_budget_seconds: float = Field(default=30.0, gt=0)
    fan_out_threshold: int = Field(default=20, ge=1)


class DeliveryCapability(StrictModel):
    capability: CapabilityRef
    executor_ref: str
    image_digest: str | None = None
    reason: Literal[
        "direct",
        "dynamic_allowlist",
        "dependency",
        "fallback",
        "compensation",
        "control",
    ]


class DeliveryManifest(StrictModel):
    schema_version: Literal["delivery.manifest.v1"] = "delivery.manifest.v1"
    solution_id: str
    solution_version: SemanticVersion
    manifest_sha256: Sha256
    runtime_version: SemanticVersion
    capabilities: list[DeliveryCapability]
    resources: list[VersionedResourceRef] = Field(default_factory=list)
    runtime_adapters: list[str] = Field(default_factory=list)
    environment_dependencies: list[str] = Field(default_factory=list)
    delivery_sha256: Sha256 | None = None
