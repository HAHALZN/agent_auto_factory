from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator

from agent_contracts.base import JsonObject, Sha256, StrictModel
from agent_contracts.v5_common import (
    ActionExecutionStrategy,
    BuildCandidateStatus,
    ExecutionCoverage,
    ProviderKind,
    RegistryStatus,
    ResolutionOutcome,
    ResourceRefV5,
    V5ErrorDetail,
    resource_content_sha256,
)
from agent_contracts.v5_workflow import StageDefinition


class CapabilityDefinition(StrictModel):
    schema_version: Literal["capability.definition.v5"] = "capability.definition.v5"
    id: str
    version: int = Field(ge=1)
    name: str
    description: str
    semantic_input_schema: JsonObject
    semantic_output_schema: JsonObject
    constraints: JsonObject = Field(default_factory=dict)
    content_sha256: Sha256


class ProviderDefinition(StrictModel):
    schema_version: Literal["provider.definition.v5"] = "provider.definition.v5"
    id: str
    version: int = Field(ge=1)
    kind: ProviderKind
    implementation: JsonObject
    required_executor_kind: str
    content_sha256: Sha256


class CapabilityProviderBinding(StrictModel):
    schema_version: Literal["capability-provider.binding.v5"] = "capability-provider.binding.v5"
    id: str
    version: int = Field(ge=1)
    capability_ref: ResourceRefV5
    provider_ref: ResourceRefV5
    input_adapter_ref: ResourceRefV5 | None = None
    output_adapter_ref: ResourceRefV5 | None = None
    compatibility: JsonObject
    allowed_executor_kinds: list[str] = Field(min_length=1)
    content_sha256: Sha256


class ProviderExecutor(StrictModel):
    schema_version: Literal["provider.executor.v5"] = "provider.executor.v5"
    id: str
    version: int = Field(ge=1)
    kind: str
    supported_provider_kinds: list[ProviderKind] = Field(min_length=1)
    config_sha256: Sha256
    artifact_sha256: Sha256
    deployment_allowlist: list[str] = Field(min_length=1)
    content_sha256: Sha256


class HumanProviderTemplate(StrictModel):
    schema_version: Literal["human-provider.template.v5"] = "human-provider.template.v5"
    id: str
    version: int = Field(ge=1)
    action_contract_ref: ResourceRefV5
    task_instructions: str = Field(min_length=1, max_length=8_000)
    eligible_roles: list[str] = Field(min_length=1)
    assignment_policy: Literal[
        "SHARED_TASK_POOL", "ROLE_ROUTED", "LOAD_BALANCED", "DIRECT_ASSIGNMENT"
    ] = "SHARED_TASK_POOL"
    output_ui_schema: JsonObject
    sla_seconds: int = Field(gt=0)
    escalation_policy: JsonObject
    revision_policy: JsonObject
    rejection_semantics: JsonObject
    notification_policy: JsonObject
    content_sha256: Sha256


class CapabilityDefinitionView(StrictModel):
    resource: CapabilityDefinition
    status: RegistryStatus
    created_by: UUID
    created_at: datetime
    updated_by: UUID
    updated_at: datetime


class ProviderDefinitionView(StrictModel):
    resource: ProviderDefinition
    status: RegistryStatus
    created_by: UUID
    created_at: datetime
    updated_by: UUID
    updated_at: datetime


class CapabilityProviderBindingView(StrictModel):
    resource: CapabilityProviderBinding
    status: RegistryStatus
    created_by: UUID
    created_at: datetime
    updated_by: UUID
    updated_at: datetime


class ProviderExecutorView(StrictModel):
    resource: ProviderExecutor
    status: RegistryStatus
    created_by: UUID
    created_at: datetime
    updated_by: UUID
    updated_at: datetime


class HumanProviderTemplateView(StrictModel):
    resource: HumanProviderTemplate
    status: RegistryStatus
    created_by: UUID
    created_at: datetime
    updated_by: UUID
    updated_at: datetime


RegistryResource = (
    CapabilityDefinition
    | ProviderDefinition
    | CapabilityProviderBinding
    | ProviderExecutor
    | HumanProviderTemplate
)
RegistryResourceType = Literal["CAPABILITY", "PROVIDER", "BINDING", "EXECUTOR", "HUMAN_TEMPLATE"]


class RegistryStatusTransitionRequest(StrictModel):
    expected_status: RegistryStatus
    target_status: RegistryStatus
    reason: str = Field(min_length=1, max_length=2_000)
    source_event_id: str = Field(min_length=1, max_length=200)


class RegistryLifecycleEvent(StrictModel):
    id: UUID
    resource_type: RegistryResourceType
    resource_id: str
    resource_version: int = Field(ge=1)
    sequence: int = Field(ge=1)
    from_status: RegistryStatus | None = None
    to_status: RegistryStatus
    actor_id: UUID
    reason: str
    source_event_id: str
    occurred_at: datetime


class RegistryVersionV5(StrictModel):
    resource_type: RegistryResourceType
    resource: RegistryResource
    status: RegistryStatus
    created_by: UUID
    created_at: datetime
    updated_by: UUID
    updated_at: datetime


class RegistryItemV5(StrictModel):
    resource_type: RegistryResourceType
    resource_id: str
    latest_version: int = Field(ge=1)
    versions: list[ResourceRefV5] = Field(min_length=1)


class RegistryVersionListV5(StrictModel):
    items: list[RegistryVersionV5]
    next_cursor: str | None = None


class RegistryImportRequest(StrictModel):
    bundle_id: str
    bundle_version: int = Field(ge=1)
    bundle_hash: Sha256
    idempotency_key: str = Field(min_length=1, max_length=300)
    capabilities: list[CapabilityDefinition]
    providers: list[ProviderDefinition]
    bindings: list[CapabilityProviderBinding]
    human_provider_templates: list[HumanProviderTemplate] = Field(default_factory=list)


class RegistryImportResult(StrictModel):
    import_id: UUID
    status: Literal["IMPORTED", "REPLAYED"]
    bundle_id: str
    bundle_version: int
    bundle_hash: Sha256
    resource_refs: list[ResourceRefV5]


class ExecutionBindingProposal(StrictModel):
    schema_version: Literal["execution-binding.proposal.v5"] = "execution-binding.proposal.v5"
    id: UUID
    version: int = Field(ge=1)
    stage_id: str
    action_id: str
    action_contract_ref: ResourceRefV5
    strategy: ActionExecutionStrategy
    human_template_ref: ResourceRefV5 | None = None
    capability_binding_refs: list[ResourceRefV5] = Field(default_factory=list)
    fallback_order: list[int] = Field(default_factory=list)
    limits: JsonObject
    governance_policy_ref: ResourceRefV5
    action_validator_refs: list[ResourceRefV5] = Field(min_length=1)
    stage_validator_refs: list[ResourceRefV5] = Field(min_length=1)
    resolution_outcome: ResolutionOutcome
    capability_gap_ref: ResourceRefV5 | None = None
    status: Literal["PROPOSED", "CONFIRMED", "REJECTED"] = "PROPOSED"
    content_hash: Sha256


class ExecutionBinding(StrictModel):
    schema_version: Literal["execution-binding.v5"] = "execution-binding.v5"
    id: UUID
    version: int = Field(ge=1)
    stage_id: str
    action_id: str
    action_contract_ref: ResourceRefV5
    strategy: ActionExecutionStrategy
    human_template_ref: ResourceRefV5 | None = None
    capability_binding_refs: list[ResourceRefV5] = Field(default_factory=list)
    fallback_order: list[int] = Field(default_factory=list)
    limits: JsonObject
    governance_policy_ref: ResourceRefV5
    action_validator_refs: list[ResourceRefV5]
    stage_validator_refs: list[ResourceRefV5]
    content_hash: Sha256


class ActionBuildCandidate(StrictModel):
    stage_id: str
    action_id: str
    action_contract_ref: ResourceRefV5
    proposal: ExecutionBindingProposal
    coverage: ResolutionOutcome


class WorkflowBuildCandidate(StrictModel):
    schema_version: Literal["workflow.build-candidate.v5"] = "workflow.build-candidate.v5"
    id: UUID
    version: int = Field(ge=1)
    workflow_revision_ref: ResourceRefV5
    status: BuildCandidateStatus
    actions: list[ActionBuildCandidate] = Field(min_length=1)
    human_provider_templates: list[HumanProviderTemplate] = Field(min_length=1)
    human_gate_ids: list[str] = Field(default_factory=list)
    content_hash: Sha256
    confirmed_by: UUID | None = None
    confirmed_at: datetime | None = None


class CreateHumanFirstBuildCandidateRequest(StrictModel):
    workflow_revision_id: UUID
    workflow_revision_hash: Sha256
    default_eligible_roles: list[str] = Field(default_factory=lambda: ["workflow_operator"])


class ConfirmWorkflowBuildCandidateRequest(StrictModel):
    candidate_id: UUID
    candidate_content_hash: Sha256
    workflow_revision_id: UUID
    workflow_revision_hash: Sha256


class WorkflowBuildReview(StrictModel):
    candidate_ref: ResourceRefV5
    workflow_revision_ref: ResourceRefV5
    actions: list[ActionBuildCandidate]
    human_gate_ids: list[str]
    execution_coverage: ExecutionCoverage
    blocking_errors: list[V5ErrorDetail]


class PublishWorkflowReleaseRequest(StrictModel):
    workflow_revision_id: UUID
    workflow_revision_hash: Sha256
    build_candidate_id: UUID
    build_candidate_hash: Sha256
    requested_version: int = Field(ge=1)
    idempotency_key: str = Field(min_length=1, max_length=300)


class WorkflowCompileJobViewV5(StrictModel):
    id: UUID
    workflow_revision_ref: ResourceRefV5
    build_candidate_ref: ResourceRefV5
    requested_version: int
    compiler_version: str
    status: Literal["PENDING", "PROCESSING", "SUCCEEDED", "FAILED"]
    attempts: int = Field(ge=0)
    available_at: datetime
    lease_expires_at: datetime | None = None
    claimed_by: str | None = None
    result_release_id: UUID | None = None
    error: V5ErrorDetail | None = None


class LockedProviderCandidate(StrictModel):
    ordinal: int = Field(ge=0)
    target_kind: Literal["ACTION"] = "ACTION"
    provider_ref: ResourceRefV5
    capability_binding_ref: ResourceRefV5 | None = None
    executor_ref: ResourceRefV5
    input_adapter_ref: ResourceRefV5 | None = None
    output_adapter_ref: ResourceRefV5 | None = None
    prompt_ref: ResourceRefV5 | None = None
    model_route_ref: ResourceRefV5 | None = None
    governance_policy_ref: ResourceRefV5
    timeout_seconds: int = Field(gt=0, le=3_600)
    max_attempts: int = Field(ge=1, le=10)
    max_cost: float | None = Field(default=None, ge=0)


class LockedProviderResources(StrictModel):
    """Complete immutable Registry closure for one automatic Snapshot candidate."""

    stage_id: str
    action_id: str
    candidate_ordinal: int = Field(ge=0)
    capability: CapabilityDefinition
    provider: ProviderDefinition
    binding: CapabilityProviderBinding
    executor: ProviderExecutor

    @model_validator(mode="after")
    def validate_registry_closure(self) -> LockedProviderResources:
        capability_ref = ResourceRefV5(
            id=self.capability.id,
            version=self.capability.version,
            content_sha256=self.capability.content_sha256,
        )
        provider_ref = ResourceRefV5(
            id=self.provider.id,
            version=self.provider.version,
            content_sha256=self.provider.content_sha256,
        )
        if self.binding.capability_ref != capability_ref:
            raise ValueError("locked Binding does not reference locked Capability")
        if self.binding.provider_ref != provider_ref:
            raise ValueError("locked Binding does not reference locked Provider")
        if self.provider.required_executor_kind != self.executor.kind:
            raise ValueError("locked Provider requires a different Executor kind")
        if self.provider.kind not in self.executor.supported_provider_kinds:
            raise ValueError("locked Executor does not support locked Provider kind")
        entrypoint = self.provider.implementation.get("entrypoint")
        if not isinstance(entrypoint, str) or entrypoint not in self.executor.deployment_allowlist:
            raise ValueError(
                "locked Provider implementation is absent from Executor deployment allowlist"
            )
        return self


class ActionExecutionPlan(StrictModel):
    stage_id: str
    action_id: str
    action_contract_ref: ResourceRefV5
    execution_binding_ref: ResourceRefV5
    strategy: ActionExecutionStrategy
    resolution_outcome: ResolutionOutcome
    candidates: list[LockedProviderCandidate] = Field(min_length=1)
    human_template_ref: ResourceRefV5 | None = None
    fallback_order: list[int] = Field(min_length=1)
    action_validator_refs: list[ResourceRefV5] = Field(min_length=1)
    stage_validator_refs: list[ResourceRefV5] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_candidate_order_and_human_coverage(self) -> ActionExecutionPlan:
        ordinals = [candidate.ordinal for candidate in self.candidates]
        if len(ordinals) != len(set(ordinals)):
            raise ValueError("candidate ordinals must be unique")
        if self.fallback_order != ordinals and sorted(self.fallback_order) != sorted(ordinals):
            raise ValueError("fallback_order must be an exact permutation of candidate ordinals")
        requires_human = self.strategy in {
            ActionExecutionStrategy.HUMAN_PRIMARY,
            ActionExecutionStrategy.HUMAN_ASSISTED,
            ActionExecutionStrategy.AUTO_WITH_HUMAN_FALLBACK,
            ActionExecutionStrategy.AGENT_WITH_HUMAN_FALLBACK,
        }
        if requires_human and self.human_template_ref is None:
            raise ValueError(f"{self.strategy} requires a Human template")
        return self


class HumanGateExecutionPlan(StrictModel):
    gate_id: str
    title: str
    instructions: str
    decision_schema: JsonObject
    routes: list[str] = Field(min_length=1)


class WorkflowTopologySnapshot(StrictModel):
    entrypoint_id: str
    start_node_id: str
    nodes: list[JsonObject] = Field(min_length=3)
    edges: list[JsonObject] = Field(min_length=2)
    stages: list[StageDefinition] = Field(min_length=1)
    human_gates: list[HumanGateExecutionPlan] = Field(default_factory=list)


class ExecutionPlanSnapshot(StrictModel):
    schema_version: Literal["execution-plan.snapshot.v5"] = "execution-plan.snapshot.v5"
    id: str
    version: int = Field(ge=1)
    workflow_revision_ref: ResourceRefV5
    build_candidate_ref: ResourceRefV5
    workflow_topology: WorkflowTopologySnapshot
    action_plans: list[ActionExecutionPlan] = Field(min_length=1)
    locked_provider_resources: list[LockedProviderResources] = Field(default_factory=list)
    human_tasks: list[JsonObject] = Field(default_factory=list)
    workflow_validator_refs: list[ResourceRefV5] = Field(min_length=1)
    compiler_version: str
    created_at: datetime
    content_sha256: Sha256

    @model_validator(mode="after")
    def validate_snapshot_closure(self) -> ExecutionPlanSnapshot:
        action_keys = [(plan.stage_id, plan.action_id) for plan in self.action_plans]
        if len(action_keys) != len(set(action_keys)):
            raise ValueError("Action plans must be unique")
        gate_ids = [gate.gate_id for gate in self.workflow_topology.human_gates]
        if len(gate_ids) != len(set(gate_ids)):
            raise ValueError("HUMAN_GATE ids must be unique")
        topology_gate_ids = {
            str(node.get("id"))
            for node in self.workflow_topology.nodes
            if node.get("kind") == "HUMAN_GATE"
        }
        if set(gate_ids) != topology_gate_ids:
            raise ValueError("HUMAN_GATE plans must exactly match topology nodes")
        if set(gate_ids) & {action_id for _, action_id in action_keys}:
            raise ValueError("HUMAN_GATE must not be represented as an Action plan")
        if any(
            task.get("kind") not in {"ACTION_WORK", "GATE_DECISION"} for task in self.human_tasks
        ):
            raise ValueError("Human Task descriptors must use a supported kind")
        gate_descriptors = [
            task for task in self.human_tasks if task.get("kind") == "GATE_DECISION"
        ]
        task_gate_ids = {str(task.get("gate_id")) for task in gate_descriptors}
        if len(gate_descriptors) != len(task_gate_ids):
            raise ValueError("GATE_DECISION descriptors must be unique")
        if task_gate_ids != set(gate_ids):
            raise ValueError("every HUMAN_GATE requires one GATE_DECISION descriptor")
        action_descriptors = [
            task for task in self.human_tasks if task.get("kind") == "ACTION_WORK"
        ]
        task_action_ids = {
            (str(task.get("stage_id")), str(task.get("action_id"))) for task in action_descriptors
        }
        if len(action_descriptors) != len(task_action_ids):
            raise ValueError("ACTION_WORK descriptors must be unique")
        human_actions = {
            (plan.stage_id, plan.action_id)
            for plan in self.action_plans
            if plan.human_template_ref is not None
        }
        if human_actions != task_action_ids:
            raise ValueError("Human Actions and ACTION_WORK descriptors must match exactly")
        for plan in self.action_plans:
            if plan.human_template_ref is None:
                continue
            descriptor = next(
                (
                    task
                    for task in self.human_tasks
                    if task.get("kind") == "ACTION_WORK"
                    and task.get("stage_id") == plan.stage_id
                    and task.get("action_id") == plan.action_id
                ),
                None,
            )
            if descriptor is None:
                raise ValueError("Human Action descriptor is unavailable")
            template = HumanProviderTemplate.model_validate(descriptor.get("template"))
            template_ref = ResourceRefV5(
                id=template.id,
                version=template.version,
                content_sha256=template.content_sha256,
            )
            descriptor_ref = ResourceRefV5.model_validate(descriptor.get("template_ref"))
            if (
                plan.human_template_ref != template_ref
                or descriptor_ref != template_ref
                or template.content_sha256 != resource_content_sha256(template)
            ):
                raise ValueError("Human template ref does not match locked descriptor")
        resource_keys = {
            (item.stage_id, item.action_id, item.candidate_ordinal)
            for item in self.locked_provider_resources
        }
        if len(resource_keys) != len(self.locked_provider_resources):
            raise ValueError("locked Provider resource identities must be unique")
        required_resources: set[tuple[str, str, int]] = set()
        for plan in self.action_plans:
            if plan.strategy is ActionExecutionStrategy.HUMAN_PRIMARY:
                if plan.resolution_outcome is not ResolutionOutcome.HUMAN_COVERED:
                    raise ValueError("HUMAN_PRIMARY requires HUMAN_COVERED resolution")
                continue
            if plan.resolution_outcome not in {
                ResolutionOutcome.EXACT_MATCH,
                ResolutionOutcome.ADAPTABLE,
                ResolutionOutcome.COMPOSABLE,
            }:
                raise ValueError("automatic Action plan requires automatic resolution")
            for candidate in plan.candidates:
                key = (plan.stage_id, plan.action_id, candidate.ordinal)
                required_resources.add(key)
                locked = next(
                    (
                        item
                        for item in self.locked_provider_resources
                        if (
                            item.stage_id,
                            item.action_id,
                            item.candidate_ordinal,
                        )
                        == key
                    ),
                    None,
                )
                if locked is None:
                    raise ValueError("automatic candidate has no locked Registry closure")
                if candidate.provider_ref != ResourceRefV5(
                    id=locked.provider.id,
                    version=locked.provider.version,
                    content_sha256=locked.provider.content_sha256,
                ):
                    raise ValueError("candidate Provider ref does not match locked resource")
                if candidate.capability_binding_ref != ResourceRefV5(
                    id=locked.binding.id,
                    version=locked.binding.version,
                    content_sha256=locked.binding.content_sha256,
                ):
                    raise ValueError("candidate Binding ref does not match locked resource")
                if candidate.executor_ref != ResourceRefV5(
                    id=locked.executor.id,
                    version=locked.executor.version,
                    content_sha256=locked.executor.content_sha256,
                ):
                    raise ValueError("candidate Executor ref does not match locked resource")
        if resource_keys != required_resources:
            raise ValueError("Snapshot contains unused locked Provider resources")
        return self


class WorkflowReleaseV5(StrictModel):
    schema_version: Literal["workflow.release.v5"] = "workflow.release.v5"
    id: UUID
    version: int = Field(ge=1)
    workflow_revision_ref: ResourceRefV5
    build_candidate_ref: ResourceRefV5
    snapshot_ref: ResourceRefV5
    manifest: JsonObject
    manifest_hash: Sha256
    package_sha256: Sha256
    object_key: str
    compiler_version: str
    status: Literal["PUBLISHED", "RETIRED"]
    published_by: UUID
    published_at: datetime
