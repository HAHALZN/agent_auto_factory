from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from agent_contracts.base import JsonObject, SemanticVersion, Sha256, StrictModel, content_sha256
from agent_contracts.v2 import (
    PendingDecision,
    RequirementContextRevision,
    RiskDecision,
    WorkflowDraft,
    WorkflowGraph,
)


class AgentDefinition(StrictModel):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")
    name: str = Field(min_length=1, max_length=300)
    objective: str = Field(min_length=1, max_length=4_000)
    target_users: list[str] = Field(default_factory=list)
    description: str = Field(default="", max_length=8_000)
    deployment_modes: list[str] = Field(default_factory=list)
    allowed_data_classes: list[str] = Field(default_factory=list)


class BusinessCapabilityNode(StrictModel):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")
    name: str = Field(min_length=1, max_length=300)
    description: str = Field(default="", max_length=4_000)
    parent_id: str | None = None
    scenario_ids: list[str] = Field(default_factory=list)
    atomic_capability_refs: list[str] = Field(default_factory=list)


class BusinessCapabilityTree(StrictModel):
    root_name: str = Field(min_length=1, max_length=300)
    nodes: list[BusinessCapabilityNode] = Field(default_factory=list, max_length=500)

    @model_validator(mode="after")
    def validate_tree(self) -> BusinessCapabilityTree:
        ids = [node.id for node in self.nodes]
        if len(ids) != len(set(ids)):
            raise ValueError("business capability ids must be unique")
        names = [node.name.casefold() for node in self.nodes]
        if len(names) != len(set(names)):
            raise ValueError("business capability names must be unique")
        known = set(ids)
        by_id = {node.id: node for node in self.nodes}
        for node in self.nodes:
            if node.parent_id is not None and node.parent_id not in known:
                raise ValueError(f"business capability {node.id} references an unknown parent")
            if node.parent_id == node.id:
                raise ValueError(f"business capability {node.id} cannot parent itself")
        for node in self.nodes:
            visited: set[str] = set()
            current = node
            while current.parent_id is not None:
                if current.id in visited:
                    raise ValueError("business capability tree contains a cycle")
                visited.add(current.id)
                current = by_id[current.parent_id]
        return self


class ScenarioDesign(StrictModel):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")
    name: str = Field(min_length=1, max_length=300)
    objective: str = Field(min_length=1, max_length=4_000)
    input_schema: JsonObject = Field(default_factory=dict)
    output_schema: JsonObject = Field(default_factory=dict)
    acceptance_criteria: list[str] = Field(min_length=1)
    workflow_draft_ids: list[str] = Field(min_length=1)


class AgentEntrypoint(StrictModel):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")
    scenario_id: str
    workflow_draft_id: str
    workflow_entrypoint_id: str
    input_schema: JsonObject = Field(default_factory=dict)
    output_schema: JsonObject = Field(default_factory=dict)


class DependencyLock(StrictModel):
    kind: Literal["capability", "skill", "package", "knowledge", "risk"]
    subject_id: str
    version: SemanticVersion | None = None
    content_sha256: Sha256
    metadata: JsonObject = Field(default_factory=dict)


class EvaluationCheck(StrictModel):
    id: str
    status: Literal["passed", "failed", "skipped"]
    evidence_ids: list[str] = Field(default_factory=list)
    detail: str = ""


class EvaluationReport(StrictModel):
    id: str
    passed: bool
    profile: str
    checks: list[EvaluationCheck] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    created_at: datetime | None = None


class AgentDesignProposal(StrictModel):
    id: str
    workspace_id: str
    requirement_revision: int = Field(ge=1)
    agent: AgentDefinition
    capability_tree: BusinessCapabilityTree
    scenarios: list[ScenarioDesign] = Field(default_factory=list, max_length=100)
    workflow_drafts: list[WorkflowDraft] = Field(default_factory=list, max_length=200)
    entrypoints: list[AgentEntrypoint] = Field(default_factory=list, max_length=200)
    pending_decisions: list[PendingDecision] = Field(default_factory=list)
    risk_decisions: list[RiskDecision] = Field(default_factory=list)
    validation_errors: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_aggregate_references(self) -> AgentDesignProposal:
        scenario_ids = [scenario.id for scenario in self.scenarios]
        if len(scenario_ids) != len(set(scenario_ids)):
            raise ValueError("scenario ids must be unique")
        workflow_ids = [workflow.id for workflow in self.workflow_drafts]
        if len(workflow_ids) != len(set(workflow_ids)):
            raise ValueError("workflow draft ids must be unique")
        known_scenarios = set(scenario_ids)
        known_workflows = set(workflow_ids)
        scenario_by_id = {scenario.id: scenario for scenario in self.scenarios}
        workflow_by_id = {workflow.id: workflow for workflow in self.workflow_drafts}
        for node in self.capability_tree.nodes:
            if not node.scenario_ids:
                raise ValueError(f"business capability {node.id} must serve at least one scenario")
            unknown = set(node.scenario_ids) - known_scenarios
            if unknown:
                raise ValueError(
                    f"business capability {node.id} references unknown scenarios: "
                    + ", ".join(sorted(unknown))
                )
        for scenario in self.scenarios:
            unknown = set(scenario.workflow_draft_ids) - known_workflows
            if unknown:
                raise ValueError(
                    f"scenario {scenario.id} references an unknown workflow draft: "
                    + ", ".join(sorted(unknown))
                )
        entrypoint_ids = [entrypoint.id for entrypoint in self.entrypoints]
        if len(entrypoint_ids) != len(set(entrypoint_ids)):
            raise ValueError("agent entrypoint ids must be unique")
        entrypoint_scenarios: set[str] = set()
        for entrypoint in self.entrypoints:
            if entrypoint.scenario_id not in known_scenarios:
                raise ValueError(f"entrypoint {entrypoint.id} references an unknown scenario")
            if entrypoint.workflow_draft_id not in known_workflows:
                raise ValueError(f"entrypoint {entrypoint.id} references an unknown workflow draft")
            scenario = scenario_by_id[entrypoint.scenario_id]
            if entrypoint.workflow_draft_id not in scenario.workflow_draft_ids:
                raise ValueError(f"entrypoint {entrypoint.id} is not bound by its scenario")
            workflow_entrypoints = {
                item.id for item in workflow_by_id[entrypoint.workflow_draft_id].graph.entrypoints
            }
            if entrypoint.workflow_entrypoint_id not in workflow_entrypoints:
                raise ValueError(
                    f"entrypoint {entrypoint.id} references an unknown graph entrypoint"
                )
            entrypoint_scenarios.add(entrypoint.scenario_id)
        missing = known_scenarios - entrypoint_scenarios
        if missing:
            raise ValueError("scenarios require an agent entrypoint: " + ", ".join(sorted(missing)))
        return self


class CreateAgentDesignProposalRequest(StrictModel):
    proposal_id: str | None = None
    context: RequirementContextRevision
    permissions: list[str] = Field(default_factory=list)


class ReplanAgentDesignProposalRequest(StrictModel):
    context: RequirementContextRevision
    permissions: list[str] = Field(default_factory=list)


class AgentDraftRevision(StrictModel):
    id: str
    agent_id: str
    draft_id: str
    revision: int = Field(ge=1)
    proposal: AgentDesignProposal
    content_hash: Sha256
    status: Literal["draft", "awaiting_approval", "approved", "superseded"] = "draft"
    approved_by: str | None = None
    approved_at: datetime | None = None
    created_at: datetime | None = None

    @model_validator(mode="after")
    def validate_snapshot(self) -> AgentDraftRevision:
        if self.agent_id != self.proposal.agent.id:
            raise ValueError("revision agent id does not match the proposal")
        if self.content_hash != content_sha256(self.proposal):
            raise ValueError("revision content hash does not match the proposal")
        if self.status == "approved" and (not self.approved_by or self.approved_at is None):
            raise ValueError("approved revisions require approver and approval time")
        return self


class AgentVersion(StrictModel):
    id: str
    agent_id: str
    version: SemanticVersion
    approved_revision_id: str
    approved_content_hash: Sha256
    manifest_sha256: Sha256
    package_sha256: Sha256
    object_key: str
    agent: AgentDefinition
    capability_tree: BusinessCapabilityTree
    scenarios: list[ScenarioDesign]
    workflow_graphs: list[WorkflowGraph]
    workflow_bindings: dict[str, str] = Field(default_factory=dict)
    entrypoints: list[AgentEntrypoint]
    dependency_locks: list[DependencyLock]
    risk_decisions: list[RiskDecision] = Field(default_factory=list)
    evaluation_report: EvaluationReport
    compiler_version: SemanticVersion
    status: Literal["published", "deprecated"] = "published"
    published_at: datetime | None = None

    @model_validator(mode="after")
    def validate_agent_identity(self) -> AgentVersion:
        if self.agent_id != self.agent.id:
            raise ValueError("agent version identity does not match its definition")
        if not self.evaluation_report.passed:
            raise ValueError("agent version requires a passing evaluation report")
        graph_ids = {graph.id for graph in self.workflow_graphs}
        unknown_graphs = set(self.workflow_bindings.values()) - graph_ids
        if unknown_graphs:
            raise ValueError(
                "workflow bindings reference unknown graphs: "
                + ", ".join(sorted(unknown_graphs))
            )
        return self


class CreateAgentRequest(StrictModel):
    definition: AgentDefinition


class AgentView(StrictModel):
    id: str
    workspace_id: str
    definition: AgentDefinition
    status: Literal["draft", "active", "deprecated"]
    created_at: datetime | None = None
    updated_at: datetime | None = None


class CreateAgentDraftRequest(StrictModel):
    proposal: AgentDesignProposal


class AgentDraftView(StrictModel):
    id: str
    agent_id: str
    workspace_id: str
    status: Literal[
        "DRAFT",
        "AWAITING_APPROVAL",
        "APPROVED",
        "COMPILING",
        "COMPILE_FAILED",
        "PUBLISHED",
    ]
    current_revision: int = Field(ge=1)
    revision: AgentDraftRevision
    created_at: datetime | None = None
    updated_at: datetime | None = None


class ApproveAgentDraftRevisionRequest(StrictModel):
    revision: int = Field(ge=1)
    content_hash: Sha256


class CompileAgentDraftRequest(ApproveAgentDraftRevisionRequest):
    version: SemanticVersion


class AgentCompileJobView(StrictModel):
    id: str
    agent_id: str
    draft_id: str
    revision_id: str
    revision: int = Field(ge=1)
    content_hash: Sha256
    requested_version: SemanticVersion
    compiler_version: SemanticVersion
    status: Literal[
        "QUEUED",
        "VALIDATING",
        "RESOLVING",
        "COMPILING",
        "TESTING",
        "PACKAGING",
        "SUCCEEDED",
        "FAILED",
    ]
    result_version_id: str | None = None
    error: JsonObject | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class CapabilityMaturityAssessment(StrictModel):
    capability_id: str
    status: Literal[
        "proposed",
        "designed",
        "implemented",
        "verified",
        "delivered",
        "deprecated",
    ]
    evidence_ids: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)


class ScenarioCoverageAssessment(StrictModel):
    scenario_id: str
    status: Literal["planned", "supported", "verified", "delivered"]
    evidence_ids: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)


class AgentVersionDiff(StrictModel):
    previous_version_id: str
    current_version_id: str
    added_capabilities: list[str] = Field(default_factory=list)
    removed_capabilities: list[str] = Field(default_factory=list)
    changed_workflows: list[str] = Field(default_factory=list)
    changed_schemas: list[str] = Field(default_factory=list)
    added_entrypoints: list[str] = Field(default_factory=list)
    removed_entrypoints: list[str] = Field(default_factory=list)
    permission_risk_changes: list[str] = Field(default_factory=list)
    scenario_changes: list[str] = Field(default_factory=list)
    dependency_lock_changes: list[str] = Field(default_factory=list)
    breaking_changes: list[str] = Field(default_factory=list)


class AgentAssetIntelligenceReport(StrictModel):
    agent_version_id: str
    capabilities: list[CapabilityMaturityAssessment] = Field(default_factory=list)
    scenarios: list[ScenarioCoverageAssessment] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)


class EvolutionProposal(StrictModel):
    id: str
    target_agent_id: str
    source_project_solution_versions: list[str] = Field(min_length=2)
    proposed_capability_or_change: str
    reuse_evidence: list[str] = Field(min_length=1)
    estimated_impact: str
    review_status: Literal["proposed", "under_review", "accepted", "rejected"] = "proposed"


class AnalyzeAgentAssetsRequest(StrictModel):
    version: AgentVersion
    delivery_evidence: dict[str, list[str]] = Field(default_factory=dict)
    deprecated_capabilities: list[str] = Field(default_factory=list)


class DiffAgentVersionsRequest(StrictModel):
    previous: AgentVersion
    current: AgentVersion


class ProposeEvolutionRequest(StrictModel):
    version: AgentVersion
    customization_id: str
    source_project_solution_versions: list[str]
    reuse_evidence: list[str]


class AcceptEvolutionProposalRequest(StrictModel):
    proposal: EvolutionProposal
    base_agent_version_id: str


class ProjectRequirements(StrictModel):
    objective: str = Field(min_length=1, max_length=4_000)
    required_scenario_ids: list[str] = Field(default_factory=list)
    required_capability_ids: list[str] = Field(default_factory=list)
    deployment_mode: str | None = None
    data_classes: list[str] = Field(default_factory=list)
    forbidden_permissions: list[str] = Field(default_factory=list)
    customized_capability_ids: list[str] = Field(default_factory=list)
    project_specific_capability_ids: list[str] = Field(default_factory=list)
    disabled_capability_ids: list[str] = Field(default_factory=list)
    included_scope: list[str] = Field(default_factory=list)
    excluded_scope: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)


class ProjectAgentBinding(StrictModel):
    agent_version_id: str
    agent_version_hash: Sha256
    score: float = Field(ge=0, le=1)
    reasons: list[str] = Field(default_factory=list)


class ProjectCapabilityBinding(StrictModel):
    capability_id: str
    binding_type: Literal["inherited", "customized", "project_specific", "disabled"]
    enabled: bool
    configuration: JsonObject = Field(default_factory=dict)
    selection_reason: str = ""


class WorkflowOverride(StrictModel):
    workflow_id: str
    base_graph_sha256: Sha256
    operations: list[JsonObject] = Field(default_factory=list)


class ProjectSolutionProposal(StrictModel):
    id: str
    project_id: str
    workspace_id: str
    requirements: ProjectRequirements
    base_agent_version_id: str
    base_agent_version_hash: Sha256
    agent_binding: ProjectAgentBinding
    capability_bindings: list[ProjectCapabilityBinding] = Field(default_factory=list)
    workflow_overrides: list[WorkflowOverride] = Field(default_factory=list)
    included_scope: list[str] = Field(default_factory=list)
    excluded_scope: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    pending_decisions: list[PendingDecision] = Field(default_factory=list)


class ProjectSolutionRevision(StrictModel):
    id: str
    solution_id: str
    revision: int = Field(ge=1)
    proposal: ProjectSolutionProposal
    content_hash: Sha256
    status: Literal["draft", "awaiting_confirmation", "confirmed", "superseded"]
    confirmed_by: str | None = None
    confirmed_at: datetime | None = None

    @model_validator(mode="after")
    def validate_snapshot(self) -> ProjectSolutionRevision:
        if self.content_hash != content_sha256(self.proposal):
            raise ValueError("project solution content hash does not match the proposal")
        if self.status == "confirmed" and (not self.confirmed_by or self.confirmed_at is None):
            raise ValueError("confirmed ProjectSolution requires confirmer and time")
        return self


class ProjectRelease(StrictModel):
    id: str
    project_id: str
    solution_revision_id: str
    base_agent_version_id: str
    base_agent_version_hash: Sha256
    project_diff: JsonObject
    package_sha256: Sha256
    object_key: str
    compiler_version: SemanticVersion
    status: Literal["released", "delivered"] = "released"
    released_at: datetime | None = None


class MatchProjectSolutionsRequest(StrictModel):
    proposal_id: str
    project_id: str
    requirements: ProjectRequirements
    candidate_versions: list[AgentVersion]
    limit: int = Field(default=3, ge=1, le=10)


class ProjectSolutionCandidates(StrictModel):
    proposals: list[ProjectSolutionProposal] = Field(default_factory=list)


class CreateProjectSolutionRequest(StrictModel):
    requirements: ProjectRequirements


class ProjectSolutionView(StrictModel):
    id: str
    project_id: str
    workspace_id: str
    status: Literal["AWAITING_CONFIRMATION", "CONFIRMED", "RELEASED"]
    current_revision: int = Field(ge=1)
    revision: ProjectSolutionRevision


class ConfirmProjectSolutionRequest(StrictModel):
    revision: int = Field(ge=1)
    content_hash: Sha256


class CompileProjectSolutionRequest(ConfirmProjectSolutionRequest):
    compiler_version: SemanticVersion = "2.0.0"


class CreateAgentEntrypointRunRequest(StrictModel):
    entrypoint_id: str = Field(min_length=1, max_length=200)
    input: JsonObject = Field(default_factory=dict)
