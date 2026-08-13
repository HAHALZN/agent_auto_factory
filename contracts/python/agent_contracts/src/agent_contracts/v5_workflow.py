from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, model_validator

from agent_contracts.base import JsonObject, Sha256, StrictModel
from agent_contracts.v5_common import (
    BusinessMaturity,
    DataClassification,
    PatchStatus,
    ResourceRefV5,
    resource_content_sha256,
)

ID_PATTERN = r"^[a-z][a-z0-9_-]*$"


class GoalDefinition(StrictModel):
    outcome: str = Field(min_length=1, max_length=4_000)
    success_measures: list[str] = Field(min_length=1, max_length=50)
    constraints: list[str] = Field(default_factory=list, max_length=50)


class AcceptanceCriterion(StrictModel):
    id: str = Field(pattern=ID_PATTERN)
    description: str = Field(min_length=1, max_length=2_000)
    validator_ref: ResourceRefV5


class ActionContract(StrictModel):
    schema_version: Literal["action.contract.v5"] = "action.contract.v5"
    id: str = Field(pattern=ID_PATTERN)
    version: int = Field(ge=1)
    name: str = Field(min_length=1, max_length=300)
    objective: str = Field(min_length=1, max_length=4_000)
    input_schema: JsonObject
    standard_output_schema: JsonObject
    acceptance: list[AcceptanceCriterion] = Field(min_length=1)
    failure_semantics: list[str] = Field(min_length=1)
    data_classification: DataClassification
    risk_tags: list[str] = Field(default_factory=list)


class ActionDefinition(StrictModel):
    id: str = Field(pattern=ID_PATTERN)
    contract: ActionContract
    source_message_ids: list[str] = Field(min_length=1)
    metadata: JsonObject = Field(default_factory=dict)

    @model_validator(mode="after")
    def contract_id_matches_action(self) -> ActionDefinition:
        if self.contract.id != self.id:
            raise ValueError("Action definition id must equal Action Contract id")
        return self


class StageFlowEdge(StrictModel):
    id: str = Field(pattern=ID_PATTERN)
    source_action_id: str = Field(pattern=ID_PATTERN)
    target_action_id: str = Field(pattern=ID_PATTERN)
    condition: JsonObject | None = None


class StageFlowSpec(StrictModel):
    schema_version: Literal["stage.flow.v5"] = "stage.flow.v5"
    actions: list[ActionDefinition] = Field(min_length=1, max_length=100)
    edges: list[StageFlowEdge] = Field(default_factory=list, max_length=300)
    entry_action_ids: list[str] = Field(min_length=1)
    completion_action_ids: list[str] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_local_contract(self) -> StageFlowSpec:
        action_ids = [action.id for action in self.actions]
        edge_ids = [edge.id for edge in self.edges]
        if len(action_ids) != len(set(action_ids)):
            raise ValueError("StageFlow Action ids must be unique")
        if len(edge_ids) != len(set(edge_ids)):
            raise ValueError("StageFlow edge ids must be unique")
        known = set(action_ids)
        for edge in self.edges:
            if edge.source_action_id not in known or edge.target_action_id not in known:
                raise ValueError(f"edge {edge.id} references an unknown Action")
        unknown_entries = set(self.entry_action_ids) - known
        unknown_completions = set(self.completion_action_ids) - known
        if unknown_entries or unknown_completions:
            raise ValueError("StageFlow entry or completion references an unknown Action")
        if len(self.entry_action_ids) != len(set(self.entry_action_ids)):
            raise ValueError("StageFlow entry Action ids must be unique")
        if len(self.completion_action_ids) != len(set(self.completion_action_ids)):
            raise ValueError("StageFlow completion Action ids must be unique")
        return self


class StageDefinition(StrictModel):
    id: str = Field(pattern=ID_PATTERN)
    name: str = Field(min_length=1, max_length=300)
    objective: str = Field(min_length=1, max_length=4_000)
    input_schema: JsonObject
    output_schema: JsonObject
    acceptance: list[AcceptanceCriterion] = Field(min_length=1)
    flow: StageFlowSpec
    checkpoint_policy: Literal["ON_STAGE_ACCEPTED"] = "ON_STAGE_ACCEPTED"
    handoff: JsonObject = Field(default_factory=dict)
    failure_policy: JsonObject = Field(default_factory=dict)
    source_message_ids: list[str] = Field(min_length=1)


class StartNodeV5(StrictModel):
    id: str = Field(pattern=ID_PATTERN)
    kind: Literal["START"] = "START"
    output_schema: JsonObject = Field(default_factory=dict)
    metadata: JsonObject = Field(default_factory=dict)


class EndNodeV5(StrictModel):
    id: str = Field(pattern=ID_PATTERN)
    kind: Literal["END"] = "END"
    input_schema: JsonObject = Field(default_factory=dict)
    metadata: JsonObject = Field(default_factory=dict)


class StageNodeV5(StrictModel):
    id: str = Field(pattern=ID_PATTERN)
    kind: Literal["STAGE"] = "STAGE"
    stage: StageDefinition
    metadata: JsonObject = Field(default_factory=dict)

    @model_validator(mode="after")
    def stage_id_matches_node(self) -> StageNodeV5:
        if self.id != self.stage.id:
            raise ValueError("Stage node id must equal stage.id")
        return self


class RouterNodeV5(StrictModel):
    id: str = Field(pattern=ID_PATTERN)
    kind: Literal["ROUTER"] = "ROUTER"
    metadata: JsonObject = Field(default_factory=dict)


class JoinNodeV5(StrictModel):
    id: str = Field(pattern=ID_PATTERN)
    kind: Literal["JOIN"] = "JOIN"
    mode: Literal["AND"] = "AND"
    metadata: JsonObject = Field(default_factory=dict)


class HumanGateNodeV5(StrictModel):
    id: str = Field(pattern=ID_PATTERN)
    kind: Literal["HUMAN_GATE"] = "HUMAN_GATE"
    title: str = Field(min_length=1, max_length=300)
    instructions: str = Field(min_length=1, max_length=8_000)
    decision_schema: JsonObject
    routes: list[str] = Field(min_length=1)
    metadata: JsonObject = Field(default_factory=dict)


WorkflowNodeV5 = Annotated[
    StartNodeV5 | EndNodeV5 | StageNodeV5 | RouterNodeV5 | JoinNodeV5 | HumanGateNodeV5,
    Field(discriminator="kind"),
]


class WorkflowControlV5(StrictModel):
    type: Literal["SUCCESS", "CONDITION", "HUMAN_DECISION"] = "SUCCESS"
    route: str | None = None
    default: bool = False
    expression: JsonObject | None = None

    @model_validator(mode="after")
    def validate_control(self) -> WorkflowControlV5:
        if self.type in {"CONDITION", "HUMAN_DECISION"} and not self.route:
            raise ValueError(f"{self.type} controls require a route")
        if self.default and self.type != "CONDITION":
            raise ValueError("only conditional controls can be default routes")
        return self


class WorkflowEdgeV5(StrictModel):
    id: str = Field(pattern=ID_PATTERN)
    source: str = Field(pattern=ID_PATTERN)
    target: str = Field(pattern=ID_PATTERN)
    control: WorkflowControlV5 = Field(default_factory=WorkflowControlV5)


class WorkflowEntrypointV5(StrictModel):
    id: str = Field(pattern=ID_PATTERN)
    start_node: str = Field(pattern=ID_PATTERN)
    input_schema: JsonObject = Field(default_factory=dict)
    output_schema: JsonObject = Field(default_factory=dict)
    input_ui_schema: JsonObject = Field(default_factory=dict)


class WorkflowGraphV5(StrictModel):
    schema_version: Literal["workflow.graph.v5"] = "workflow.graph.v5"
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")
    revision: int = Field(ge=1)
    name: str = Field(min_length=1, max_length=300)
    goal: GoalDefinition
    business_maturity: BusinessMaturity = BusinessMaturity.DRAFT
    entrypoints: list[WorkflowEntrypointV5] = Field(min_length=1)
    nodes: list[WorkflowNodeV5] = Field(min_length=3, max_length=100)
    edges: list[WorkflowEdgeV5] = Field(min_length=2, max_length=300)
    metadata: JsonObject = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_local_contract(self) -> WorkflowGraphV5:
        node_ids = [node.id for node in self.nodes]
        edge_ids = [edge.id for edge in self.edges]
        if len(node_ids) != len(set(node_ids)):
            raise ValueError("workflow node ids must be unique")
        if len(edge_ids) != len(set(edge_ids)):
            raise ValueError("workflow edge ids must be unique")
        if sum(node.kind == "START" for node in self.nodes) != 1:
            raise ValueError("workflow.graph.v5 requires exactly one START")
        if not any(node.kind == "END" for node in self.nodes):
            raise ValueError("workflow.graph.v5 requires at least one END")
        if not any(node.kind == "STAGE" for node in self.nodes):
            raise ValueError("workflow.graph.v5 requires at least one STAGE")
        known = set(node_ids)
        for edge in self.edges:
            if edge.source not in known or edge.target not in known:
                raise ValueError(f"edge {edge.id} references an unknown node")
        by_id = {node.id: node for node in self.nodes}
        for entrypoint in self.entrypoints:
            node = by_id.get(entrypoint.start_node)
            if node is None or node.kind != "START":
                raise ValueError(f"entrypoint {entrypoint.id} must reference START")
        return self


class PatchOperationV5(StrictModel):
    op: Literal["add", "remove", "replace", "move", "copy", "test"]
    path: str = Field(pattern=r"^/(?:[^/~]|~0|~1)+(?:/(?:[^/~]|~0|~1)+)*$")
    value: object | None = None
    from_path: str | None = Field(default=None, alias="from")

    @model_validator(mode="after")
    def validate_operation_shape(self) -> PatchOperationV5:
        if self.op in {"move", "copy"} and self.from_path is None:
            raise ValueError(f"{self.op} operations require from")
        return self


class WorkflowPatch(StrictModel):
    schema_version: Literal["workflow.patch.v5"] = "workflow.patch.v5"
    id: str
    workflow_id: str
    base_revision: int = Field(ge=0)
    base_content_sha256: Sha256
    operations: list[PatchOperationV5] = Field(min_length=1, max_length=300)
    content_sha256: Sha256
    status: PatchStatus = PatchStatus.PROPOSED
    source_message_ids: list[str] = Field(min_length=1)
    validation_errors: list[str] = Field(default_factory=list)
    created_by: str
    created_at: datetime


class StageFlowPatch(WorkflowPatch):
    schema_version: Literal["stage-flow.patch.v5"] = "stage-flow.patch.v5"  # type: ignore[assignment]
    stage_id: str


class WorkflowRevision(StrictModel):
    schema_version: Literal["workflow.revision.v5"] = "workflow.revision.v5"
    id: UUID
    workspace_id: UUID
    workflow_id: str
    revision: int = Field(ge=1)
    graph: WorkflowGraphV5
    content_hash: Sha256
    status: Literal["CONFIRMED"] = "CONFIRMED"
    created_from_patch_id: UUID | None = None
    created_by: str
    created_at: datetime

    @model_validator(mode="after")
    def validate_graph_identity(self) -> WorkflowRevision:
        if self.workflow_id != self.graph.id or self.revision != self.graph.revision:
            raise ValueError("Workflow Revision identity must match its graph")
        if self.content_hash != resource_content_sha256(self.graph):
            raise ValueError("Workflow Revision content hash does not match graph")
        return self


class PatchValidationIssue(StrictModel):
    code: str
    path: str
    message: str
    severity: Literal["ERROR", "WARNING"]


class PatchValidationReport(StrictModel):
    schema_valid: bool
    semantic_valid: bool
    issues: list[PatchValidationIssue] = Field(default_factory=list)
    content_hash: Sha256

    @property
    def errors(self) -> list[PatchValidationIssue]:
        return [issue for issue in self.issues if issue.severity == "ERROR"]

    @property
    def valid(self) -> bool:
        return self.schema_valid and self.semantic_valid and not self.errors


class WorkflowCandidateView(StrictModel):
    schema_version: Literal["workflow.candidate-view.v5"] = "workflow.candidate-view.v5"
    candidate_id: UUID
    workflow_id: str
    committed_revision: int = Field(ge=0)
    committed_revision_ref: ResourceRefV5 | None
    committed_graph: WorkflowGraphV5 | None
    candidate_graph: WorkflowGraphV5
    pending_patch: WorkflowPatch
    validation_report: PatchValidationReport
    diff: list[PatchOperationV5]
    content_hash: Sha256


class StageFlowCandidateView(StrictModel):
    workflow_id: str
    stage_id: str
    base_revision: int = Field(ge=0)
    committed_flow: StageFlowSpec
    candidate_flow: StageFlowSpec
    pending_patch: StageFlowPatch
    diff: list[PatchOperationV5]


class ConfirmWorkflowCandidateRequest(StrictModel):
    candidate_id: UUID
    base_revision: int = Field(ge=0)
    base_content_sha256: Sha256
    patch_id: UUID
    patch_content_sha256: Sha256
    candidate_content_sha256: Sha256


class RejectPatchV5Request(StrictModel):
    reason: str = Field(min_length=1, max_length=2_000)
