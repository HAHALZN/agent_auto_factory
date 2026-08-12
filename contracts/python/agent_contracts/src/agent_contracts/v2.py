from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import Field, model_validator

from agent_contracts.base import JsonObject, SemanticVersion, Sha256, StrictModel, content_sha256
from agent_contracts.execution import (
    BusinessStageSpec,
    HumanTaskRequest,
    StageFailureCategory,
)
from agent_contracts.providers import AutomatedProviderSpec, ProviderBudget
from agent_contracts.v4 import DecisionBundle, GraphCandidateView, WorkflowGraphV4


class AgentSessionPhase(StrEnum):
    DISCOVERY = "DISCOVERY"
    CLARIFICATION = "CLARIFICATION"
    SOLUTION_REVIEW = "SOLUTION_REVIEW"
    BUILDING = "BUILDING"
    TESTING = "TESTING"
    READY_TO_RELEASE = "READY_TO_RELEASE"
    RELEASED = "RELEASED"


class TurnIntentType(StrEnum):
    DIRECT_ANSWER = "DIRECT_ANSWER"
    EXPLORE_WORKFLOW = "EXPLORE_WORKFLOW"
    CREATE_AGENT = "CREATE_AGENT"
    MODIFY_AGENT = "MODIFY_AGENT"
    ASK_ABOUT_PLAN = "ASK_ABOUT_PLAN"
    ANSWER_PENDING_DECISION = "ANSWER_PENDING_DECISION"
    CONFIRM_PLAN = "CONFIRM_PLAN"
    RUN_SANDBOX = "RUN_SANDBOX"
    RELEASE_AGENT = "RELEASE_AGENT"
    CANCEL_OR_STOP = "CANCEL_OR_STOP"
    UNCLEAR = "UNCLEAR"


class TurnIntentDecision(StrictModel):
    type: TurnIntentType
    confidence: float = Field(ge=0, le=1)
    source: Literal[
        "explicit_action",
        "pending_decision",
        "session_context",
        "embedding",
        "model_fallback",
        "conservative_fallback",
    ]
    should_plan: bool = False
    should_mutate_requirement: bool = False
    evidence: list[str] = Field(default_factory=list, max_length=10)


class AgentSessionMessage(StrictModel):
    id: str
    role: Literal["user", "assistant", "system"]
    content: str = Field(min_length=1, max_length=20_000)
    kind: Literal["message", "clarification", "solution", "status"] = "message"
    requirement_revision: int = Field(ge=1)
    created_at: datetime | None = None


class RequirementFactStatus(StrEnum):
    PROPOSED = "proposed"
    ASSUMED = "assumed"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"


class RequirementFactSource(StrictModel):
    type: Literal["user", "default", "policy", "capability", "model"]
    message_id: str | None = None
    reference_id: str | None = None


class RequirementFact(StrictModel):
    id: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._:-]*$")
    key: str = Field(pattern=r"^[a-z][a-z0-9_-]*(?:\.[a-z][a-z0-9_-]*)+$")
    namespace: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    value: object
    value_type: Literal[
        "string",
        "number",
        "boolean",
        "enum",
        "string_list",
        "object",
        "schema",
        "cron",
        "duration",
        "money",
    ]
    scope: str = Field(default="global", pattern=r"^(global|run|stage:[^:]+|node:[^:]+)$")
    status: RequirementFactStatus
    source: RequirementFactSource
    confidence: float = Field(default=1.0, ge=0, le=1)
    revision: int = Field(ge=1)

    @model_validator(mode="after")
    def namespace_matches_key(self) -> RequirementFact:
        if self.key.split(".", 1)[0] != self.namespace:
            raise ValueError("fact namespace must match the key prefix")
        return self


class RequirementDecision(StrictModel):
    id: str
    decision_key: str
    selected_value: object
    alternative_values: list[object] = Field(default_factory=list)
    reason: str = ""
    source_message_id: str | None = None
    revision: int = Field(ge=1)


class RequirementEvidence(StrictModel):
    fact_id: str
    source_type: Literal["message", "policy", "capability", "template", "system_default"]
    source_id: str
    excerpt: str = Field(default="", max_length=2_000)


class RequirementContextRevision(StrictModel):
    session_id: str
    revision: int = Field(ge=1)
    facts: list[RequirementFact] = Field(default_factory=list)
    decisions: list[RequirementDecision] = Field(default_factory=list)
    evidence: list[RequirementEvidence] = Field(default_factory=list)
    created_at: datetime | None = None

    def active_facts(self) -> dict[str, RequirementFact]:
        return {
            fact.key: fact
            for fact in self.facts
            if fact.status
            in {
                RequirementFactStatus.ASSUMED,
                RequirementFactStatus.CONFIRMED,
            }
        }


class RequirementFieldSpec(StrictModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_-]*(?:\.[a-z][a-z0-9_-]*)+$")
    value_type: str
    required: bool = True
    default: object | None = None
    prompt: str = ""
    required_when: JsonObject | None = None


class CapabilityRiskProfile(StrictModel):
    side_effect: Literal["none", "read", "external_read", "notify", "write", "destructive"]
    data_classes: list[str] = Field(default_factory=list)
    external_transfer: bool = False
    required_permissions: list[str] = Field(default_factory=list)
    approval_required: bool = False
    estimated_cost: float = Field(default=0, ge=0)
    estimated_latency_seconds: float = Field(default=0, ge=0)
    reliability: float = Field(default=0.5, ge=0, le=1)
    failure_impact: Literal["low", "medium", "high"] = "low"


class CapabilityPlanningSpec(StrictModel):
    domains: list[str] = Field(default_factory=list)
    intents: list[str] = Field(default_factory=list)
    business_roles: list[str] = Field(default_factory=list)
    stage: str | None = None
    requirement_contract: list[RequirementFieldSpec] = Field(default_factory=list)
    preferred_predecessors: list[str] = Field(default_factory=list)
    recommended_successors: list[str] = Field(default_factory=list)
    incompatible_capabilities: list[str] = Field(default_factory=list)


class CapabilitySpec(StrictModel):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")
    version: SemanticVersion
    status: Literal["draft", "verified", "stable", "deprecated", "retired"] = "draft"
    workspace_id: str | None = None
    input_schema: JsonObject
    output_schema: JsonObject
    requires: list[str] = Field(default_factory=list)
    provides: list[str] = Field(default_factory=list)
    planning: CapabilityPlanningSpec
    risk: CapabilityRiskProfile
    package_id: str
    provider: AutomatedProviderSpec
    content_sha256: Sha256 | None = None
    display: dict[str, JsonObject] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def migrate_legacy_entrypoint(cls, value: object) -> object:
        """Read old persisted package records during the one-time upgrade only.

        The wire schema exposes no legacy runtime field.  This adapter permits
        the reset/recompile tool to load pre-upgrade records long enough to
        create the replacement snapshot.
        """
        if not isinstance(value, dict):
            return value
        payload = dict(value)
        entrypoint = payload.pop("runtime_entrypoint", None)
        payload.pop("kind", None)
        payload.pop("runtime_compatibility", None)
        if "provider" not in payload:
            binding = entrypoint or str(payload.get("id") or "legacy.binding")
            payload["provider"] = {
                "kind": "function",
                "executor_ref": {
                    "id": "python.async",
                    "version": "1.0.0",
                    "content_sha256": content_sha256({"executor": "python.async@1.0.0"}),
                },
                "binding_ref": binding,
                "idempotency": "inherent",
                "budget": ProviderBudget().model_dump(mode="json"),
            }
        return payload


class SkillSpec(StrictModel):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")
    version: SemanticVersion
    status: Literal["draft", "verified", "stable", "deprecated", "retired"] = "draft"
    input_schema: JsonObject
    output_schema: JsonObject
    planning: CapabilityPlanningSpec
    risk: CapabilityRiskProfile
    execution_mode: Literal["fixed_graph", "constrained_agent"]
    required_capabilities: list[str] = Field(default_factory=list)
    optional_capabilities: list[str] = Field(default_factory=list)
    graph_ref: str | None = None
    package_id: str | None = None
    runtime_entrypoint: str | None = None
    content_sha256: Sha256 | None = None
    display: dict[str, JsonObject] = Field(default_factory=dict)


class WorkflowNodeKind(StrEnum):
    START = "start"
    END = "end"
    CAPABILITY = "capability"
    SKILL = "skill"
    SUBGRAPH = "subgraph"
    ROUTER = "router"
    JOIN = "join"
    VALIDATOR = "validator"
    HUMAN_TASK = "human_task"
    ADAPTER = "adapter"
    BUSINESS_STAGE = "business_stage"


class WorkflowNodeRef(StrictModel):
    id: str
    version: SemanticVersion
    content_sha256: Sha256 | None = None


class RequirementBinding(StrictModel):
    fact_key: str = Field(pattern=r"^[a-z][a-z0-9_-]*(?:\.[a-z][a-z0-9_-]*)+$")
    default: object | None = None
    required: bool = True


class WorkflowNode(StrictModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    kind: WorkflowNodeKind
    ref: WorkflowNodeRef | None = None
    bindings: dict[str, RequirementBinding] = Field(default_factory=dict)
    input_schema: JsonObject = Field(default_factory=dict)
    output_schema: JsonObject = Field(default_factory=dict)
    config: JsonObject = Field(default_factory=dict)
    metadata: JsonObject = Field(default_factory=dict)
    stage: BusinessStageSpec | None = None

    @model_validator(mode="after")
    def executable_nodes_require_reference(self) -> WorkflowNode:
        if (
            self.kind
            in {
                WorkflowNodeKind.CAPABILITY,
                WorkflowNodeKind.SKILL,
                WorkflowNodeKind.SUBGRAPH,
                WorkflowNodeKind.VALIDATOR,
                WorkflowNodeKind.ADAPTER,
            }
            and self.ref is None
        ):
            raise ValueError(f"{self.kind} nodes require a versioned ref")
        if self.kind is WorkflowNodeKind.JOIN and self.config.get("mode") != "AND":
            raise ValueError("join nodes currently require config.mode=AND")
        if self.kind is WorkflowNodeKind.BUSINESS_STAGE and self.stage is None:
            raise ValueError("business_stage nodes require a stage contract")
        if self.kind is not WorkflowNodeKind.BUSINESS_STAGE and self.stage is not None:
            raise ValueError("only business_stage nodes may define a stage contract")
        return self


class WorkflowControl(StrictModel):
    type: Literal["success", "condition", "failure", "timeout", "fallback", "human_decision"]
    route: str | None = None
    default: bool = False
    expression: JsonObject | None = None

    @model_validator(mode="after")
    def condition_has_route(self) -> WorkflowControl:
        if self.type == "condition" and not self.route:
            raise ValueError("condition controls require a route")
        if self.default and self.type != "condition":
            raise ValueError("only condition controls can be default routes")
        return self


class WorkflowDataMapping(StrictModel):
    source_path: str = Field(pattern=r"^\$\.(?:[A-Za-z0-9_-]+\.?)+$")
    target_path: str = Field(pattern=r"^\$\.(?:[A-Za-z0-9_-]+\.?)+$")
    required: bool = True


class WorkflowEdge(StrictModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    source: str
    target: str
    control: WorkflowControl = Field(default_factory=lambda: WorkflowControl(type="success"))
    data_mapping: list[WorkflowDataMapping] = Field(default_factory=list)


class WorkflowEntrypoint(StrictModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    start_node: str
    input_schema: JsonObject = Field(default_factory=dict)
    output_schema: JsonObject = Field(default_factory=dict)


class WorkflowGraph(StrictModel):
    schema_version: Literal["workflow.graph.v2", "workflow.graph.v3"] = "workflow.graph.v2"
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")
    revision: int = Field(default=1, ge=1)
    name: str = Field(min_length=1, max_length=300)
    entrypoints: list[WorkflowEntrypoint] = Field(min_length=1)
    nodes: list[WorkflowNode] = Field(min_length=2, max_length=100)
    edges: list[WorkflowEdge] = Field(default_factory=list, max_length=300)
    metadata: JsonObject = Field(default_factory=dict)

    @model_validator(mode="after")
    def local_references_are_valid(self) -> WorkflowGraph:
        node_ids = [node.id for node in self.nodes]
        if len(node_ids) != len(set(node_ids)):
            raise ValueError("workflow node ids must be unique")
        edge_ids = [edge.id for edge in self.edges]
        if len(edge_ids) != len(set(edge_ids)):
            raise ValueError("workflow edge ids must be unique")
        known = set(node_ids)
        for edge in self.edges:
            if edge.source not in known or edge.target not in known:
                raise ValueError(f"edge {edge.id} references an unknown node")
        for entrypoint in self.entrypoints:
            if entrypoint.start_node not in known:
                raise ValueError(f"entrypoint {entrypoint.id} references an unknown node")
        if self.schema_version == "workflow.graph.v3" and not any(
            node.kind is WorkflowNodeKind.BUSINESS_STAGE for node in self.nodes
        ):
            raise ValueError("workflow.graph.v3 requires at least one business_stage node")
        return self


class WorkflowTemplateSpec(StrictModel):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")
    version: SemanticVersion
    status: Literal["draft", "verified", "stable", "deprecated", "retired"] = "draft"
    goal_patterns: list[str] = Field(default_factory=list)
    recommended_skills: list[str] = Field(default_factory=list)
    graph: WorkflowGraph
    reliability: float = Field(default=0.5, ge=0, le=1)


class CapabilityPackageStatus(StrEnum):
    DRAFT = "draft"
    VERIFIED = "verified"
    STABLE = "stable"
    DEPRECATED = "deprecated"
    RETIRED = "retired"


class CapabilityPackageSpec(StrictModel):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")
    version: SemanticVersion
    status: CapabilityPackageStatus = CapabilityPackageStatus.DRAFT
    artifact_ref: str
    content_sha256: Sha256
    capabilities: list[CapabilitySpec] = Field(default_factory=list)
    skills: list[SkillSpec] = Field(default_factory=list)
    workflow_templates: list[WorkflowTemplateSpec] = Field(default_factory=list)

    @model_validator(mode="after")
    def members_reference_package(self) -> CapabilityPackageSpec:
        mismatched = [
            capability.id for capability in self.capabilities if capability.package_id != self.id
        ]
        if mismatched:
            raise ValueError(
                f"capabilities reference another package: {', '.join(sorted(mismatched))}"
            )
        mismatched_skills = [
            skill.id
            for skill in self.skills
            if skill.package_id is not None and skill.package_id != self.id
        ]
        if mismatched_skills:
            raise ValueError(
                f"skills reference another package: {', '.join(sorted(mismatched_skills))}"
            )
        if self.status in {CapabilityPackageStatus.VERIFIED, CapabilityPackageStatus.STABLE}:
            missing_skill_packages = [skill.id for skill in self.skills if not skill.package_id]
            missing_skill_entrypoints = [
                skill.id for skill in self.skills if not skill.runtime_entrypoint
            ]
            if missing_skill_packages or missing_skill_entrypoints:
                missing = sorted(set(missing_skill_packages + missing_skill_entrypoints))
                raise ValueError(
                    "published package skills require package_id and runtime_entrypoint: "
                    + ", ".join(missing)
                )
        return self

    @model_validator(mode="before")
    @classmethod
    def remove_legacy_runtime_kind(cls, value: object) -> object:
        if not isinstance(value, dict):
            return value
        payload = dict(value)
        payload.pop("runtime_kind", None)
        return payload


class RegisterCapabilityPackageRequest(StrictModel):
    package: CapabilityPackageSpec


class CapabilityCatalogView(StrictModel):
    packages: list[CapabilityPackageSpec] = Field(default_factory=list)
    capabilities: list[CapabilitySpec] = Field(default_factory=list)
    skills: list[SkillSpec] = Field(default_factory=list)
    workflow_templates: list[WorkflowTemplateSpec] = Field(default_factory=list)


class GraphChangeOperation(StrictModel):
    op: Literal[
        "add_node",
        "remove_node",
        "replace_node",
        "add_edge",
        "remove_edge",
        "update_binding",
        "update_config",
    ]
    target_id: str | None = None
    payload: JsonObject = Field(default_factory=dict)


class GraphChangeSet(StrictModel):
    base_revision: int = Field(ge=1)
    operations: list[GraphChangeOperation] = Field(min_length=1, max_length=100)
    reason: str = ""


class RiskDecision(StrictModel):
    subject_id: str
    decision: Literal["allowed", "requires_confirmation", "forbidden"]
    level: Literal["low", "medium", "high", "critical"]
    score: float = Field(ge=0, le=1)
    reasons: list[str] = Field(default_factory=list)
    required_fact_keys: list[str] = Field(default_factory=list)
    safe_alternative_ids: list[str] = Field(default_factory=list)


class FieldDisplay(StrictModel):
    key: str
    label: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=1_000)


class PendingDecisionOption(StrictModel):
    value: object
    label: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=1_000)
    technical_value: str | None = Field(default=None, max_length=300)


class PendingDecision(StrictModel):
    id: str
    fact_key: str
    question: str
    description: str = Field(default="", max_length=2_000)
    input_placeholder: str = Field(default="", max_length=500)
    example: object | None = None
    default_value: object | None = None
    suggested_answers: list[object] = Field(default_factory=list, max_length=5)
    suggested_options: list[PendingDecisionOption] = Field(default_factory=list, max_length=5)
    graph_impact: float = Field(ge=0, le=1)
    uncertainty: float = Field(ge=0, le=1)
    risk: float = Field(ge=0, le=1)
    user_cost: float = Field(gt=0, le=1)


class PlanItemStatus(StrEnum):
    READY = "ready"
    NEEDS_INPUT = "needs_input"
    BLOCKED = "blocked"
    EXCLUDED = "excluded"


class PlanCapabilityRef(StrictModel):
    id: str
    version: SemanticVersion
    display_name: str
    reason: str = ""


class AgentPlanItem(StrictModel):
    id: str
    order: int = Field(ge=1)
    title: str
    description: str = ""
    status: PlanItemStatus
    required_inputs: list[str] = Field(default_factory=list)
    expected_outputs: list[str] = Field(default_factory=list)
    input_fields: list[FieldDisplay] = Field(default_factory=list)
    output_fields: list[FieldDisplay] = Field(default_factory=list)
    selected_capability: PlanCapabilityRef | None = None
    alternative_capabilities: list[PlanCapabilityRef] = Field(default_factory=list)
    depends_on: list[str] = Field(default_factory=list)
    risk_level: Literal["low", "medium", "high", "critical"] = "low"
    blocking_reason: str | None = None


class AgentPlanReview(StrictModel):
    revision: int = Field(ge=1)
    title: str
    objective: str
    summary: str
    items: list[AgentPlanItem] = Field(default_factory=list)
    included_scope: list[str] = Field(default_factory=list)
    excluded_scope: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    pending_decision: PendingDecision | None = None
    confirmable: bool = False
    validation_summary: list[str] = Field(default_factory=list)


class AgentSolution(StrictModel):
    id: str
    name: str
    goal: str
    target_users: list[str] = Field(default_factory=list)
    business_steps: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    risks: list[RiskDecision] = Field(default_factory=list)
    pending_decision: PendingDecision | None = None
    plan_review: AgentPlanReview | None = None
    status: Literal["DRAFT", "READY", "CONFIRMED", "SUPERSEDED"] = "DRAFT"
    requirement_revision: int = Field(ge=1)


class WorkflowDraft(StrictModel):
    id: str
    session_id: str
    graph: WorkflowGraph | WorkflowGraphV4
    capability_refs: list[WorkflowNodeRef] = Field(default_factory=list)
    requirement_bindings: dict[str, str] = Field(default_factory=dict)
    explanations: list[str] = Field(default_factory=list)
    risk_decisions: list[RiskDecision] = Field(default_factory=list)
    pending_decision: PendingDecision | None = None
    validation_errors: list[str] = Field(default_factory=list)


class PlanningFeedback(StrictModel):
    id: str
    workspace_id: str
    session_id: str
    draft_id: str
    scenario_id: str = "global"
    subject_ids: list[str] = Field(default_factory=list)
    candidate_subject_ids: list[str] = Field(default_factory=list)
    selected_subject_ids: list[str] = Field(default_factory=list)
    replacement_reason: str | None = None
    outcome: Literal[
        "plan_accepted",
        "plan_rejected",
        "sandbox_succeeded",
        "sandbox_failed",
        "run_succeeded",
        "run_failed",
        "human_intervention",
    ]
    cost: float = Field(default=0, ge=0)
    latency_seconds: float = Field(default=0, ge=0)
    sandbox_result: JsonObject = Field(default_factory=dict)
    run_result: JsonObject = Field(default_factory=dict)
    delivery_result: JsonObject = Field(default_factory=dict)
    detail: JsonObject = Field(default_factory=dict)
    occurred_at: datetime | None = None


class AgentSessionView(StrictModel):
    id: str
    workspace_id: str
    phase: AgentSessionPhase
    messages: list[AgentSessionMessage] = Field(default_factory=list)
    requirement_context: RequirementContextRevision
    understanding: JsonObject = Field(default_factory=dict)
    solution: AgentSolution | None = None
    pending_decision: PendingDecision | None = None
    decision_bundle: DecisionBundle | None = None
    draft: WorkflowDraft | None = None
    sandbox_run: JsonObject | None = None
    release: JsonObject | None = None
    graph_candidate: GraphCandidateView | None = None
    last_intent: TurnIntentDecision | None = None
    events: list[JsonObject] = Field(default_factory=list)


class CreateAgentSessionRequest(StrictModel):
    message: str = Field(min_length=1, max_length=20_000)
    client_session_id: str = Field(min_length=1, max_length=200)
    message_id: str | None = Field(default=None, min_length=1, max_length=200)
    intent_hint: TurnIntentType | None = None


class AgentSessionStreamRequest(StrictModel):
    session_id: str | None = None
    message: str = Field(min_length=1, max_length=20_000)
    message_id: str = Field(min_length=1, max_length=200)
    client_session_id: str = Field(min_length=1, max_length=200)
    intent_hint: TurnIntentType | None = None


class SyncCapabilityCatalogRequest(StrictModel):
    packages: list[CapabilityPackageSpec] = Field(default_factory=list, max_length=1_000)


class AgentSessionTurnRequest(StrictModel):
    message: str = Field(min_length=1, max_length=20_000)
    message_id: str | None = None
    intent_hint: TurnIntentType | None = None


class AgentSessionDecisionRequest(StrictModel):
    decision_id: str
    fact_key: str = Field(pattern=r"^[a-z][a-z0-9_-]*(?:\.[a-z][a-z0-9_-]*)+$")
    value: object
    value_type: Literal[
        "string",
        "number",
        "boolean",
        "enum",
        "string_list",
        "object",
        "schema",
        "cron",
        "duration",
        "money",
    ]


class ConfirmAgentSolutionRequest(StrictModel):
    solution_id: str
    requirement_revision: int = Field(ge=1)


class CreateWorkflowSandboxRunRequest(StrictModel):
    input: JsonObject = Field(default_factory=dict)
    mode: Literal["contract_mock", "referenced_capabilities"] = "contract_mock"


class ExecuteWorkflowSandboxRequest(CreateWorkflowSandboxRunRequest):
    workspace_id: str
    draft: WorkflowDraft
    packages: list[CapabilityPackageSpec] = Field(default_factory=list)
    actor_permissions: list[str] = Field(default_factory=list)


class WorkflowSandboxNodeRun(StrictModel):
    node_id: str
    capability_id: str | None = None
    status: Literal["SUCCEEDED", "FAILED", "SKIPPED"]
    input_fields: list[str] = Field(default_factory=list)
    output_fields: list[str] = Field(default_factory=list)
    error: str | None = None


class WorkflowSandboxRunView(StrictModel):
    id: str
    draft_id: str
    workspace_id: str
    mode: Literal["contract_mock", "referenced_capabilities"]
    status: Literal["RUNNING", "SUCCEEDED", "FAILED"]
    input: JsonObject = Field(default_factory=dict)
    output: JsonObject = Field(default_factory=dict)
    node_runs: list[WorkflowSandboxNodeRun] = Field(default_factory=list)
    validation_errors: list[str] = Field(default_factory=list)
    started_at: datetime
    finished_at: datetime | None = None


class RecordWorkflowSandboxResultRequest(StrictModel):
    run: WorkflowSandboxRunView


class CreateWorkflowReleaseRequest(StrictModel):
    version: SemanticVersion


class CapabilityPackageLock(StrictModel):
    id: str
    version: SemanticVersion
    content_sha256: Sha256


class WorkflowReleaseView(StrictModel):
    id: str
    draft_id: str
    session_id: str
    workspace_id: str
    graph_id: str
    version: SemanticVersion
    status: Literal["PUBLISHED", "INCOMPATIBLE"] = "PUBLISHED"
    graph_sha256: Sha256
    package_sha256: Sha256
    object_key: str
    capability_lock: list[WorkflowNodeRef] = Field(default_factory=list)
    package_lock: list[CapabilityPackageLock] = Field(default_factory=list)
    risk_decisions: list[RiskDecision] = Field(default_factory=list)
    published_at: datetime


class RecordWorkflowReleaseResultRequest(StrictModel):
    release: WorkflowReleaseView


class WorkflowRunStatus(StrEnum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    WAITING_USER = "WAITING_USER"
    WAITING_EXTERNAL = "WAITING_EXTERNAL"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class CreateWorkflowRunRequest(StrictModel):
    input: JsonObject = Field(default_factory=dict)
    entrypoint_id: str = "main"


class ResumeWorkflowRunRequest(StrictModel):
    node_id: str
    decision: JsonObject = Field(default_factory=dict)


class ExecuteWorkflowRunRequest(CreateWorkflowRunRequest):
    workspace_id: str
    release: WorkflowReleaseView
    graph: WorkflowGraph | WorkflowGraphV4
    packages: list[CapabilityPackageSpec] = Field(default_factory=list)
    actor_permissions: list[str] = Field(default_factory=list)


class WorkflowRunEventView(StrictModel):
    id: str
    run_id: str
    sequence: int = Field(ge=1)
    event_type: str
    status: WorkflowRunStatus
    node_id: str | None = None
    capability_id: str | None = None
    payload: JsonObject = Field(default_factory=dict)
    occurred_at: datetime


class WorkflowRunView(StrictModel):
    id: str
    release_id: str
    workspace_id: str
    graph_id: str
    graph_version: SemanticVersion
    entrypoint_id: str
    status: WorkflowRunStatus
    input: JsonObject = Field(default_factory=dict)
    output: JsonObject | None = None
    error: JsonObject | None = None
    waiting_node_id: str | None = None
    waiting_task_id: str | None = None
    trace_id: str
    events: list[WorkflowRunEventView] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class WorkflowRunEventsView(StrictModel):
    run_id: str
    after_sequence: int = Field(ge=0)
    events: list[WorkflowRunEventView] = Field(default_factory=list)
    next_sequence: int = Field(ge=0)
    terminal: bool = False


class InvokePackagedCapabilityRequest(StrictModel):
    workspace_id: str
    run_id: str
    node_id: str
    invocation_id: str
    package: CapabilityPackageSpec
    capability_ref: WorkflowNodeRef
    input: JsonObject = Field(default_factory=dict)
    sandbox: bool = False
    attempt: int = Field(default=1, ge=1)


class PackagedCapabilityResult(StrictModel):
    invocation_id: str
    status: Literal["SUCCEEDED", "FAILED", "DELEGATION_REQUIRED"]
    output: JsonObject = Field(default_factory=dict)
    error: str | None = None
    metrics: dict[str, float] = Field(default_factory=dict)
    failure_category: StageFailureCategory | None = None
    delegation_request: HumanTaskRequest | None = None
