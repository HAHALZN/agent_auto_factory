from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import Field, model_validator

from agent_contracts.base import JsonObject, Sha256, StrictModel
from agent_contracts.execution import BusinessStageSpec, StageExecutionPolicy


class WorkflowNodeKindV4(StrEnum):
    START = "START"
    END = "END"
    BUSINESS_STAGE = "BUSINESS_STAGE"
    ROUTER = "ROUTER"
    JOIN = "JOIN"
    HUMAN_GATE = "HUMAN_GATE"


class StartNodeV4(StrictModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    kind: Literal["START"] = "START"
    output_schema: JsonObject = Field(default_factory=dict)
    metadata: JsonObject = Field(default_factory=dict)


class EndNodeV4(StrictModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    kind: Literal["END"] = "END"
    input_schema: JsonObject = Field(default_factory=dict)
    metadata: JsonObject = Field(default_factory=dict)


class BusinessStageNodeV4(StrictModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    kind: Literal["BUSINESS_STAGE"] = "BUSINESS_STAGE"
    stage: BusinessStageSpec
    metadata: JsonObject = Field(default_factory=dict)

    @model_validator(mode="after")
    def stage_is_hybrid_and_traceable(self) -> BusinessStageNodeV4:
        if self.stage.id != self.id:
            raise ValueError("business stage node id must equal stage.id")
        if self.stage.execution_policy.mode.value != "AUTO_WITH_HUMAN_FALLBACK":
            raise ValueError("V4 business stages must use AUTO_WITH_HUMAN_FALLBACK")
        if self.stage.execution_policy.max_automation_attempts != 3:
            raise ValueError("V4 business stages require exactly three automation attempts")
        if self.stage.human_task_template is None:
            raise ValueError("V4 business stages require a human task template")
        if not self.stage.source_message_ids:
            raise ValueError("V4 business stages require source message ids")
        return self


class RouterNodeV4(StrictModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    kind: Literal["ROUTER"] = "ROUTER"
    metadata: JsonObject = Field(default_factory=dict)


class JoinNodeV4(StrictModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    kind: Literal["JOIN"] = "JOIN"
    mode: Literal["AND"] = "AND"
    metadata: JsonObject = Field(default_factory=dict)


class HumanGateNodeV4(StrictModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    kind: Literal["HUMAN_GATE"] = "HUMAN_GATE"
    title: str = Field(min_length=1, max_length=300)
    instructions: str = Field(default="", max_length=8_000)
    metadata: JsonObject = Field(default_factory=dict)


WorkflowNodeV4 = Annotated[
    StartNodeV4 | EndNodeV4 | BusinessStageNodeV4 | RouterNodeV4 | JoinNodeV4 | HumanGateNodeV4,
    Field(discriminator="kind"),
]


class WorkflowControlV4(StrictModel):
    type: Literal["SUCCESS", "CONDITION", "HUMAN_DECISION"] = "SUCCESS"
    route: str | None = None
    default: bool = False
    expression: JsonObject | None = None

    @model_validator(mode="after")
    def valid_condition(self) -> WorkflowControlV4:
        if self.type == "CONDITION" and not self.route:
            raise ValueError("conditional controls require a route")
        if self.default and self.type != "CONDITION":
            raise ValueError("only conditional controls can be default routes")
        return self


class WorkflowEdgeV4(StrictModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    source: str
    target: str
    control: WorkflowControlV4 = Field(default_factory=WorkflowControlV4)


class WorkflowEntrypointV4(StrictModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    start_node: str
    input_schema: JsonObject = Field(default_factory=dict)
    output_schema: JsonObject = Field(default_factory=dict)
    # The declarative UI is intentionally kept with the entrypoint so sandbox
    # and production runs render exactly the same inputs.
    input_ui_schema: JsonObject = Field(default_factory=dict)


class ParameterSemanticKind(StrEnum):
    DESIGN_CONFIG = "design_config"
    RUN_INPUT = "run_input"
    DERIVED_INPUT = "derived_input"
    STAGE_OUTPUT = "stage_output"
    APPROVAL = "approval"


class DecisionControlKind(StrEnum):
    SINGLE_SELECT = "single_select"
    MULTI_SELECT = "multi_select"
    BOOLEAN = "boolean"
    RESOURCE_PICKER = "resource_picker"
    FILE_UPLOAD = "file_upload"
    DATE = "date"
    NUMBER = "number"
    FREE_TEXT = "free_text"


class DecisionOption(StrictModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    value: object
    label: str = Field(min_length=1, max_length=300)
    description: str = Field(default="", max_length=2_000)
    recommended: bool = False
    source: Literal["message", "policy", "schema", "template", "resource", "model"]


class DecisionQuestion(StrictModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    fact_key: str = Field(pattern=r"^[a-z][a-z0-9_-]*(?:\.[a-z][a-z0-9_-]*)+$")
    label: str = Field(min_length=1, max_length=300)
    description: str = Field(default="", max_length=2_000)
    parameter_kind: ParameterSemanticKind
    control: DecisionControlKind
    options: list[DecisionOption] = Field(default_factory=list, max_length=5)
    default_value: object | None = None
    allow_custom: bool = False
    min_selections: int = Field(default=1, ge=0, le=5)
    max_selections: int = Field(default=1, ge=1, le=5)
    validation_schema: JsonObject = Field(default_factory=dict)
    depends_on: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_question(self) -> DecisionQuestion:
        if self.min_selections > self.max_selections:
            raise ValueError("min_selections cannot exceed max_selections")
        if self.parameter_kind in {
            ParameterSemanticKind.DERIVED_INPUT,
            ParameterSemanticKind.STAGE_OUTPUT,
        }:
            raise ValueError("derived inputs and stage outputs cannot be decision questions")
        if self.parameter_kind is ParameterSemanticKind.APPROVAL and self.default_value is not None:
            raise ValueError("approval decisions cannot have a default")
        return self


class AssumedDecision(StrictModel):
    fact_key: str
    value: object
    source: Literal["system", "policy", "schema", "template"]
    reason: str = Field(min_length=1, max_length=2_000)


class DecisionBundle(StrictModel):
    id: str
    requirement_revision: int = Field(ge=1)
    content_sha256: Sha256
    questions: list[DecisionQuestion] = Field(default_factory=list, max_length=5)
    assumed: list[AssumedDecision] = Field(default_factory=list)

    @model_validator(mode="after")
    def independent_questions(self) -> DecisionBundle:
        ids = [question.id for question in self.questions]
        if len(ids) != len(set(ids)):
            raise ValueError("decision question ids must be unique")
        contained = set(ids)
        if any(set(question.depends_on) & contained for question in self.questions):
            raise ValueError("dependent questions must be sent in a later bundle")
        return self


class DecisionAnswer(StrictModel):
    question_id: str
    value: object


class SubmitDecisionBundleRequest(StrictModel):
    requirement_revision: int = Field(ge=1)
    bundle_sha256: Sha256
    answers: list[DecisionAnswer] = Field(min_length=1, max_length=5)


class WorkflowGraphV4(StrictModel):
    schema_version: Literal["workflow.graph.v4"] = "workflow.graph.v4"
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")
    revision: int = Field(ge=1)
    name: str = Field(min_length=1, max_length=300)
    entrypoints: list[WorkflowEntrypointV4] = Field(min_length=1)
    nodes: list[WorkflowNodeV4] = Field(min_length=3, max_length=100)
    edges: list[WorkflowEdgeV4] = Field(min_length=2, max_length=300)
    metadata: JsonObject = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_local_contract(self) -> WorkflowGraphV4:
        node_ids = [node.id for node in self.nodes]
        if len(node_ids) != len(set(node_ids)):
            raise ValueError("workflow node ids must be unique")
        edge_ids = [edge.id for edge in self.edges]
        if len(edge_ids) != len(set(edge_ids)):
            raise ValueError("workflow edge ids must be unique")
        known = set(node_ids)
        if sum(node.kind == "START" for node in self.nodes) != 1:
            raise ValueError("workflow.graph.v4 requires exactly one START")
        if not any(node.kind == "END" for node in self.nodes):
            raise ValueError("workflow.graph.v4 requires at least one END")
        if not any(node.kind == "BUSINESS_STAGE" for node in self.nodes):
            raise ValueError("workflow.graph.v4 requires at least one BUSINESS_STAGE")
        for edge in self.edges:
            if edge.source not in known or edge.target not in known:
                raise ValueError(f"edge {edge.id} references an unknown node")
        for entrypoint in self.entrypoints:
            node = next((item for item in self.nodes if item.id == entrypoint.start_node), None)
            if node is None or node.kind != "START":
                raise ValueError(f"entrypoint {entrypoint.id} must reference START")
        return self


class WorkspaceStagePolicy(StrictModel):
    workspace_id: str
    policy: StageExecutionPolicy = Field(default_factory=StageExecutionPolicy)
    version: int = Field(default=1, ge=1)
    updated_by: str | None = None
    updated_at: datetime | None = None


class UpdateWorkspaceStagePolicyRequest(StrictModel):
    policy: StageExecutionPolicy
    expected_version: int | None = Field(default=None, ge=1)


class StageProposal(StrictModel):
    """Business-language stage emitted before deterministic IDs and topology exist."""

    business_key: str = Field(min_length=1, max_length=300)
    name: str = Field(min_length=1, max_length=300)
    objective: str = Field(min_length=1, max_length=4_000)
    depends_on: list[str] = Field(default_factory=list)
    input_fields: list[str] = Field(default_factory=list)
    output_fields: list[str] = Field(default_factory=list)
    source_message_ids: list[str] = Field(min_length=1)


class StagePolicyOverride(StrictModel):
    stage_id: str
    policy: StageExecutionPolicy
    reason: str = Field(min_length=1, max_length=2_000)
    set_by: str


class GraphPatchStatus(StrEnum):
    PROPOSED = "PROPOSED"
    VALIDATING = "VALIDATING"
    VALIDATED = "VALIDATED"
    INVALID = "INVALID"
    APPLIED = "APPLIED"
    REJECTED = "REJECTED"
    SUPERSEDED = "SUPERSEDED"


class InitializeGraphOperation(StrictModel):
    op: Literal["INITIALIZE_GRAPH"] = "INITIALIZE_GRAPH"
    graph: WorkflowGraphV4


class AddStageOperation(StrictModel):
    op: Literal["ADD_STAGE"] = "ADD_STAGE"
    stage: BusinessStageNodeV4


class RemoveStageOperation(StrictModel):
    op: Literal["REMOVE_STAGE"] = "REMOVE_STAGE"
    stage_id: str


class UpdateStageOperation(StrictModel):
    op: Literal["UPDATE_STAGE"] = "UPDATE_STAGE"
    stage_id: str
    stage: BusinessStageSpec


class ConnectOperation(StrictModel):
    op: Literal["CONNECT"] = "CONNECT"
    edge: WorkflowEdgeV4


class DisconnectOperation(StrictModel):
    op: Literal["DISCONNECT"] = "DISCONNECT"
    edge_id: str


class SetConditionalRouteOperation(StrictModel):
    op: Literal["SET_CONDITIONAL_ROUTE"] = "SET_CONDITIONAL_ROUTE"
    edge_id: str
    control: WorkflowControlV4


class SetEntrypointOperation(StrictModel):
    op: Literal["SET_ENTRYPOINT"] = "SET_ENTRYPOINT"
    entrypoint: WorkflowEntrypointV4


class SetStagePolicyOverrideOperation(StrictModel):
    op: Literal["SET_STAGE_POLICY_OVERRIDE"] = "SET_STAGE_POLICY_OVERRIDE"
    override: StagePolicyOverride


GraphPatchOperation = Annotated[
    InitializeGraphOperation
    | AddStageOperation
    | RemoveStageOperation
    | UpdateStageOperation
    | ConnectOperation
    | DisconnectOperation
    | SetConditionalRouteOperation
    | SetEntrypointOperation
    | SetStagePolicyOverrideOperation,
    Field(discriminator="op"),
]


class GraphPatch(StrictModel):
    id: str
    session_id: str
    base_revision: int = Field(ge=0)
    operations: list[GraphPatchOperation] = Field(min_length=1, max_length=300)
    patch_sha256: Sha256
    status: GraphPatchStatus = GraphPatchStatus.PROPOSED
    validation_errors: list[str] = Field(default_factory=list)
    supersedes_patch_id: str | None = None
    created_by_message_id: str
    created_at: datetime
    updated_at: datetime


class GraphNodeChangeMarker(StrictModel):
    node_id: str
    change: Literal["ADDED", "MODIFIED", "DELETED"]


class GraphCandidateView(StrictModel):
    session_id: str
    committed_revision: int = Field(ge=0)
    committed_graph: WorkflowGraphV4 | None = None
    candidate_graph: WorkflowGraphV4
    pending_patch: GraphPatch
    node_changes: list[GraphNodeChangeMarker] = Field(default_factory=list)


class WorkflowDraftRevision(StrictModel):
    id: str
    session_id: str
    revision: int = Field(ge=0)
    graph: WorkflowGraphV4 | None = None
    graph_sha256: Sha256 | None = None
    created_from_patch_id: str | None = None
    created_by: str
    created_at: datetime


class ConfirmGraphPatchRequest(StrictModel):
    base_revision: int = Field(ge=0)
    patch_sha256: Sha256


class ProposeGraphPatchRequest(StrictModel):
    operations: list[GraphPatchOperation] = Field(min_length=1, max_length=300)
    message_id: str = Field(min_length=1, max_length=200)


class RejectGraphPatchRequest(StrictModel):
    reason: str = Field(default="", max_length=2_000)


class RevertWorkflowRevisionRequest(StrictModel):
    revision: int = Field(ge=1)


class AgentToolLock(StrictModel):
    tool_id: str
    version: str
    sha256: Sha256
    side_effect: Literal["none", "read", "external_read", "notify", "write", "destructive"]
    external_transfer: bool = False
    provider_kind: Literal["function", "http", "mcp", "container"]


class ConstrainedAgentSpec(StrictModel):
    id: str
    stage_id: str
    objective: str = Field(min_length=1, max_length=4_000)
    max_model_steps: int = Field(default=8, ge=1, le=8)
    max_tool_calls: int = Field(default=8, ge=1, le=8)
    timeout_seconds: int = Field(default=300, ge=1, le=300)
    tool_allowlist: list[AgentToolLock] = Field(default_factory=list, max_length=100)
    approved: bool = False


class AgentRuntimeRequest(StrictModel):
    run_id: str
    stage: BusinessStageSpec
    agent: ConstrainedAgentSpec
    input: JsonObject = Field(default_factory=dict)
    production: bool = False

    @model_validator(mode="after")
    def stage_matches_agent(self) -> AgentRuntimeRequest:
        if self.agent.stage_id != self.stage.id:
            raise ValueError("constrained agent must belong to the requested stage")
        return self


class AgentCallToolAction(StrictModel):
    action: Literal["CALL_TOOL"] = "CALL_TOOL"
    tool_id: str
    tool_version: str
    tool_sha256: Sha256
    input: JsonObject = Field(default_factory=dict)


class AgentCompleteAction(StrictModel):
    action: Literal["COMPLETE"] = "COMPLETE"
    output: JsonObject = Field(default_factory=dict)


class AgentDelegateHumanAction(StrictModel):
    action: Literal["DELEGATE_HUMAN"] = "DELEGATE_HUMAN"
    reason: str = Field(min_length=1, max_length=2_000)
    partial_result: JsonObject = Field(default_factory=dict)


AgentStepAction = Annotated[
    AgentCallToolAction | AgentCompleteAction | AgentDelegateHumanAction,
    Field(discriminator="action"),
]


class AgentRuntimeResult(StrictModel):
    status: Literal["SUCCEEDED", "DELEGATION_REQUIRED", "FAILED"]
    output: JsonObject = Field(default_factory=dict)
    partial_result: JsonObject = Field(default_factory=dict)
    reason: str | None = None
    model_steps: int = Field(ge=0, le=8)
    tool_calls: int = Field(ge=0, le=8)
    validation_errors: list[str] = Field(default_factory=list)
