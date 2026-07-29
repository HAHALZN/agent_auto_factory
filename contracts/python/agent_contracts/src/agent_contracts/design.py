from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import Field, model_validator

from agent_contracts.base import JsonObject, StrictModel
from agent_contracts.blueprints import (
    BlockGraphProposal,
    BlockSubgraphDraft,
    BlueprintProposal,
    ConstructionAction,
    ConstructionState,
    NextNodeCandidate,
    SolutionBlueprint,
)
from agent_contracts.capabilities import CapabilityManifest, CapabilityRef
from agent_contracts.customization import (
    CustomerCustomizationRequest,
    CustomizationDecision,
)
from agent_contracts.enums import BusinessTaskType
from agent_contracts.requirements import RequirementSpec
from agent_contracts.solutions import (
    ExecutionPlan,
    GraphCommand,
    GraphEditProposal,
    GraphValidationReport,
    SolutionManifest,
)


class ClarificationQuestion(StrictModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    question: str = Field(min_length=1, max_length=1000)
    category: Literal[
        "input",
        "output",
        "business_rule",
        "approval",
        "failure",
        "integration",
        "assumption",
    ]
    blocking_level: Literal["draft", "test", "release"]
    suggested_answers: list[str] = Field(default_factory=list, max_length=5)


class RequirementReadinessReport(StrictModel):
    ready_for_draft: bool
    ready_for_test: bool
    ready_for_release: bool
    draft_gaps: list[str] = Field(default_factory=list)
    test_gaps: list[str] = Field(default_factory=list)
    release_gaps: list[str] = Field(default_factory=list)


class RequirementDelta(StrictModel):
    """Structured, attributable change extracted from one design turn.

    It deliberately describes the business problem rather than graph topology.
    The deterministic planner is the only component that converts this data
    into nodes and edges.
    """

    business_goal: str | None = None
    input_fields: list[str] = Field(default_factory=list)
    output_fields: list[str] = Field(default_factory=list)
    entities: JsonObject = Field(default_factory=dict)
    constraints: list[str] = Field(default_factory=list)
    excluded_actions: list[str] = Field(default_factory=list)
    confidence: dict[str, float] = Field(default_factory=dict)
    source_message: str = ""


class GoalNode(StrictModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    description: str = Field(min_length=1, max_length=2_000)
    required_fields: list[str] = Field(default_factory=list)
    produced_fields: list[str] = Field(default_factory=list)
    depends_on: list[str] = Field(default_factory=list)


class GoalDAG(StrictModel):
    goals: list[GoalNode] = Field(default_factory=list, max_length=30)


class MissingDecision(StrictModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    question: str = Field(min_length=1, max_length=1_000)
    category: Literal["business_rule", "approval", "failure", "integration", "budget"]
    graph_impact: float = Field(ge=0, le=1)
    uncertainty: float = Field(ge=0, le=1)
    risk: float = Field(ge=0, le=1)
    user_cost: float = Field(gt=0, le=1)
    blocking: bool = False
    suggested_answers: list[str] = Field(default_factory=list, max_length=5)


class GraphSignature(StrictModel):
    manifest_id: str
    manifest_version: str
    domains: list[str] = Field(default_factory=list)
    intents: list[str] = Field(default_factory=list)
    input_fields: list[str] = Field(default_factory=list)
    output_fields: list[str] = Field(default_factory=list)
    capability_ids: list[str] = Field(default_factory=list)
    side_effect_modes: list[str] = Field(default_factory=list)
    reliability: float = Field(default=0.5, ge=0, le=1)
    estimated_cost: float = Field(default=0, ge=0)
    estimated_latency_seconds: float = Field(default=0, ge=0)


class GraphOperation(StrictModel):
    """Stable-ID operation used by planning and session overlays.

    ``payload`` is deliberately constrained to JSON data so the operation can
    be persisted and translated to the legacy JSON Patch representation.
    """

    op: Literal[
        "insert_before",
        "insert_after",
        "replace_node",
        "skip_node",
        "connect_nodes",
        "add_validator",
        "add_fallback",
        "update_config",
    ]
    target_node_id: str | None = None
    source_node_id: str | None = None
    payload: JsonObject = Field(default_factory=dict)
    layer: Literal["base", "workspace", "session"] = "session"
    reason: str = ""


class RetrievalExplanation(StrictModel):
    source_type: Literal["capability", "full_graph", "subgraph"]
    source_id: str
    score: float = Field(ge=0)
    reasons: list[str] = Field(default_factory=list)


class PlanCandidate(StrictModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    manifest: SolutionManifest
    score: float = Field(ge=0)
    score_breakdown: dict[str, float] = Field(default_factory=dict)
    operations: list[GraphOperation] = Field(default_factory=list)
    retrieval_explanations: list[RetrievalExplanation] = Field(default_factory=list)
    pending_decisions: list[MissingDecision] = Field(default_factory=list)
    is_recommended: bool = False


class PlanningFeedback(StrictModel):
    token: str = Field(min_length=1)
    candidate_id: str
    accepted: bool | None = None
    changed_after_acceptance: bool | None = None
    evaluation_passed: bool | None = None
    run_succeeded: bool | None = None
    cost_usd: float | None = Field(default=None, ge=0)
    latency_seconds: float | None = Field(default=None, ge=0)
    required_human_intervention: bool | None = None


class DesignMessageContext(StrictModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=20_000)


class DesignTurnResponseKind(StrEnum):
    CAPABILITY_ANSWER = "CAPABILITY_ANSWER"
    AGENT_ANSWER = "AGENT_ANSWER"
    SMART_DELETE_ANALYSIS = "SMART_DELETE_ANALYSIS"
    GRAPH_EDIT_PROPOSAL = "GRAPH_EDIT_PROPOSAL"
    REQUIREMENT_CLARIFICATION = "REQUIREMENT_CLARIFICATION"
    GENERAL_ANSWER = "GENERAL_ANSWER"
    BLUEPRINT_PROPOSAL = "BLUEPRINT_PROPOSAL"
    NEXT_NODE_CANDIDATES = "NEXT_NODE_CANDIDATES"
    BLOCK_GRAPH_PROPOSAL = "BLOCK_GRAPH_PROPOSAL"
    BLOCK_COMPLETE = "BLOCK_COMPLETE"
    BLOCK_SELECTION_BLOCKED = "BLOCK_SELECTION_BLOCKED"
    MANIFEST_COMPILED = "MANIFEST_COMPILED"


class DesignTurnIntent(StrEnum):
    ASK_CAPABILITY = "ASK_CAPABILITY"
    ASK_AGENT = "ASK_AGENT"
    EDIT_GRAPH = "EDIT_GRAPH"
    UPDATE_REQUIREMENT = "UPDATE_REQUIREMENT"
    GENERAL_QUESTION = "GENERAL_QUESTION"


class ConversationIntent(StrEnum):
    GENERAL_QA = "GENERAL_QA"
    CAPABILITY_QA = "CAPABILITY_QA"
    WORKFLOW_BUILD = "WORKFLOW_BUILD"
    WORKFLOW_EDIT = "WORKFLOW_EDIT"


class RequirementAgentMode(StrEnum):
    GENERAL = "general"
    REQUIREMENT_DISCOVERY = "requirement_discovery"
    BUILD_CONFIRMATION = "build_confirmation"
    DESIGNING = "designing"
    AGENT_CONFIGURATION = "agent_configuration"
    SANDBOX_DIAGNOSIS = "sandbox_diagnosis"


class GeneralQuestionKind(StrEnum):
    GREETING = "GREETING"
    PLATFORM_OVERVIEW = "PLATFORM_OVERVIEW"
    WORKFLOW_EXAMPLES = "WORKFLOW_EXAMPLES"
    USAGE_HELP = "USAGE_HELP"
    DOMAIN_EXPLANATION = "DOMAIN_EXPLANATION"
    OUT_OF_SCOPE = "OUT_OF_SCOPE"
    CLARIFY = "CLARIFY"


class ConversationSuggestedAction(StrictModel):
    action: Literal["inspect_capability", "start_workflow_build", "fill_conversation_draft"]
    label: str = Field(min_length=1, max_length=200)
    message: str = Field(min_length=1, max_length=20_000)


class ConversationRouteRequest(StrictModel):
    message: str = Field(min_length=1, max_length=20_000)
    client_session_id: str = Field(min_length=1, max_length=100)
    build_id: str | None = None
    manifest_revision: int | None = Field(default=None, ge=0)
    has_active_design: bool = False
    has_pending_proposal: bool = False
    selected_node_ids: list[str] = Field(default_factory=list, max_length=5)


class ConversationRouteResponse(StrictModel):
    intent: ConversationIntent
    question_kind: GeneralQuestionKind | None = None
    reply: str = Field(min_length=1, max_length=20_000)
    context_hint: str | None = Field(default=None, max_length=1000)
    suggested_actions: list[ConversationSuggestedAction] = Field(default_factory=list, max_length=5)
    capabilities: list[CapabilityManifest] = Field(default_factory=list, max_length=5)
    mode: RequirementAgentMode = RequirementAgentMode.GENERAL
    confirmed_facts: JsonObject = Field(default_factory=dict)
    missing_facts: list[str] = Field(default_factory=list, max_length=10)
    build_ready: bool = False


class AgentAdvisorFocus(StrEnum):
    GOAL = "goal"
    BUDGET = "budget"
    CAPABILITIES = "capabilities"


class ClassifiedDesignTurn(StrictModel):
    intent: DesignTurnIntent
    confidence: float = Field(ge=0, le=1)
    reason: str = Field(min_length=1, max_length=1000)
    requested_operations: list[str] = Field(default_factory=list)


class CapabilityAnswer(StrictModel):
    selected_node_ids: list[str] = Field(min_length=1, max_length=5)
    capability_refs: list[CapabilityRef] = Field(min_length=1, max_length=5)
    answer: str = Field(min_length=1, max_length=20_000)
    purpose: str = Field(min_length=1, max_length=4000)
    business_value: list[str] = Field(default_factory=list)
    required_inputs: list[str] = Field(default_factory=list)
    produced_outputs: list[str] = Field(default_factory=list)
    upstream_nodes: list[str] = Field(default_factory=list)
    downstream_nodes: list[str] = Field(default_factory=list)
    removal_impact: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    uses_model: bool
    execution_mode: Literal["deterministic", "model", "mixed"]


class AgentAnswer(StrictModel):
    selected_node_ids: list[str] = Field(min_length=1, max_length=5)
    answer: str = Field(min_length=1, max_length=20_000)
    goals: list[str] = Field(default_factory=list)
    allowed_capabilities: list[CapabilityRef] = Field(default_factory=list)
    upstream_nodes: list[str] = Field(default_factory=list)
    downstream_nodes: list[str] = Field(default_factory=list)
    removal_impact: list[str] = Field(default_factory=list)
    max_steps: int | None = Field(default=None, ge=1)
    max_total_seconds: int | None = Field(default=None, ge=1)
    max_model_tokens: int | None = Field(default=None, ge=1)
    editable: bool


class SmartDeleteStrategy(StrEnum):
    BYPASS = "BYPASS"
    REPLACE = "REPLACE"
    CASCADE_REMOVE = "CASCADE_REMOVE"
    RELAX_OUTPUT = "RELAX_OUTPUT"


class SmartDeleteImpact(StrictModel):
    selected_node_ids: list[str] = Field(min_length=1, max_length=5)
    directly_affected_nodes: list[str] = Field(default_factory=list)
    transitively_affected_nodes: list[str] = Field(default_factory=list)
    missing_inputs: dict[str, list[str]] = Field(default_factory=dict)
    disconnected_nodes: list[str] = Field(default_factory=list)
    lost_outputs: list[str] = Field(default_factory=list)
    protected_reasons: list[str] = Field(default_factory=list)
    summary: list[str] = Field(default_factory=list)


class SmartDeleteOption(StrictModel):
    option_id: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    title: str = Field(min_length=1, max_length=200)
    strategy: SmartDeleteStrategy
    commands: list[GraphCommand] = Field(min_length=1)
    manifest: SolutionManifest
    removed_nodes: list[str] = Field(default_factory=list)
    replacement_nodes: list[str] = Field(default_factory=list)
    changed_edges: list[str] = Field(default_factory=list)
    preserved_outputs: list[str] = Field(default_factory=list)
    lost_outputs: list[str] = Field(default_factory=list)
    business_summary: str = Field(min_length=1, max_length=4000)
    validation: GraphValidationReport
    score: float = Field(ge=0, le=100)
    recommended: bool = False


class SmartDeleteAnalysis(StrictModel):
    instruction: str = Field(min_length=1, max_length=20_000)
    impact: SmartDeleteImpact
    options: list[SmartDeleteOption] = Field(default_factory=list, max_length=3)


class DesignSolutionPayload(StrictModel):
    kind: Literal[BusinessTaskType.DESIGN_SOLUTION] = BusinessTaskType.DESIGN_SOLUTION
    requirement: RequirementSpec
    requirement_version: int = Field(ge=1)
    manifest: SolutionManifest | None = None
    manifest_revision: int = Field(default=0, ge=0)
    user_message: str = Field(min_length=1, max_length=20_000)
    selected_node_ids: list[str] = Field(default_factory=list, max_length=5)
    agent_advisor_focus: AgentAdvisorFocus | None = None
    recent_messages: list[DesignMessageContext] = Field(default_factory=list, max_length=20)
    solution_version: str = Field(default="1.0.0", pattern=r"^\d+\.\d+\.\d+$")
    customization_request_id: str | None = None
    customization_request: CustomerCustomizationRequest | None = None
    historical_manifests: list[SolutionManifest] = Field(default_factory=list, max_length=50)
    historical_reliability: dict[str, float] = Field(default_factory=dict)
    blueprint: SolutionBlueprint | None = None
    blueprint_revision: int = Field(default=0, ge=0)
    block_subgraphs: list[BlockSubgraphDraft] = Field(default_factory=list, max_length=12)
    construction_state: ConstructionState = Field(default_factory=ConstructionState)
    construction_action: ConstructionAction | None = None


class DesignTurnResult(StrictModel):
    response_kind: DesignTurnResponseKind = DesignTurnResponseKind.GENERAL_ANSWER
    assistant_message: str = Field(min_length=1, max_length=20_000)
    requirement: RequirementSpec
    questions: list[ClarificationQuestion] = Field(default_factory=list, max_length=3)
    readiness: RequirementReadinessReport
    capability_answer: CapabilityAnswer | None = None
    agent_answer: AgentAnswer | None = None
    smart_delete_analysis: SmartDeleteAnalysis | None = None
    proposal: GraphEditProposal | None = None
    execution_plan: ExecutionPlan | None = None
    customization_decision: CustomizationDecision | None = None
    requirement_delta: RequirementDelta | None = None
    goal_dag: GoalDAG | None = None
    recommended_plan: PlanCandidate | None = None
    alternative_plans: list[PlanCandidate] = Field(default_factory=list, max_length=2)
    retrieval_explanations: list[RetrievalExplanation] = Field(default_factory=list)
    pending_decision: MissingDecision | None = None
    planning_feedback_token: str | None = None
    blueprint_proposal: BlueprintProposal | None = None
    alternative_blueprints: list[BlueprintProposal] = Field(default_factory=list, max_length=2)
    block_proposal: BlockGraphProposal | None = None
    next_node_candidates: list[NextNodeCandidate] = Field(default_factory=list, max_length=5)
    construction_state: ConstructionState | None = None
    blueprint: SolutionBlueprint | None = None
    compiled_manifest: SolutionManifest | None = None

    @model_validator(mode="after")
    def response_matches_payload(self) -> DesignTurnResult:
        if self.response_kind is DesignTurnResponseKind.CAPABILITY_ANSWER:
            if self.capability_answer is None:
                raise ValueError("capability answers require capability_answer")
            if self.proposal is not None:
                raise ValueError("capability answers cannot include a graph proposal")
        elif self.capability_answer is not None:
            raise ValueError("capability_answer requires CAPABILITY_ANSWER response kind")
        if self.response_kind is DesignTurnResponseKind.AGENT_ANSWER:
            if self.agent_answer is None:
                raise ValueError("agent answers require agent_answer")
            if self.proposal is not None:
                raise ValueError("agent answers cannot include a graph proposal")
        elif self.agent_answer is not None:
            raise ValueError("agent_answer requires AGENT_ANSWER response kind")
        if self.response_kind is DesignTurnResponseKind.SMART_DELETE_ANALYSIS:
            if self.smart_delete_analysis is None:
                raise ValueError("smart delete responses require smart_delete_analysis")
            if self.proposal is not None:
                raise ValueError("smart delete responses cannot include a graph proposal")
        elif self.smart_delete_analysis is not None:
            raise ValueError("smart_delete_analysis requires SMART_DELETE_ANALYSIS response kind")
        if self.response_kind is DesignTurnResponseKind.BLUEPRINT_PROPOSAL:
            if self.blueprint_proposal is None:
                raise ValueError("blueprint proposal responses require blueprint_proposal")
        elif self.blueprint_proposal is not None or self.alternative_blueprints:
            raise ValueError("blueprint proposals require BLUEPRINT_PROPOSAL response kind")
        if self.response_kind is DesignTurnResponseKind.NEXT_NODE_CANDIDATES:
            if not self.next_node_candidates:
                raise ValueError("next node responses require candidates")
        elif self.next_node_candidates:
            raise ValueError("next_node_candidates require NEXT_NODE_CANDIDATES response kind")
        if self.response_kind is DesignTurnResponseKind.BLOCK_GRAPH_PROPOSAL:
            if self.block_proposal is None:
                raise ValueError("block graph responses require block_proposal")
        elif self.block_proposal is not None:
            raise ValueError("block_proposal requires BLOCK_GRAPH_PROPOSAL response kind")
        return self


class CreateDesignSessionRequest(StrictModel):
    message: str = Field(min_length=1, max_length=20_000)
    confirmed_facts: JsonObject = Field(default_factory=dict)
    solution_version: str = Field(default="1.0.0", pattern=r"^\d+\.\d+\.\d+$")


class CreateDesignTurnRequest(StrictModel):
    message: str = Field(min_length=1, max_length=20_000)
    requirement_base_version: int = Field(ge=1)
    manifest_base_revision: int = Field(default=0, ge=0)
    selected_node_ids: list[str] = Field(default_factory=list, max_length=5)
    agent_advisor_focus: AgentAdvisorFocus | None = None
    proposal_id: str | None = None
    blueprint_base_revision: int = Field(default=0, ge=0)
    selected_block_ids: list[str] = Field(default_factory=list, max_length=5)
    construction_action: ConstructionAction | None = None


class DesignMessageView(StrictModel):
    id: str
    workspace_id: str
    build_id: str
    sequence: int = Field(ge=1)
    role: Literal["user", "assistant"]
    content: str
    business_task_id: str | None = None
    requirement_version: int = Field(ge=1)
    manifest_revision: int = Field(ge=0)
    blueprint_revision: int = Field(default=0, ge=0)
    block_id: str | None = None
    block_revision: int | None = Field(default=None, ge=0)
    created_by: str
    created_at: datetime


class DesignSessionView(StrictModel):
    build_id: str
    requirement_id: str
    requirement_version: int = Field(ge=1)
    manifest_revision: int = Field(ge=0)
    build_status: str
    requirement_status: str
    business_task_id: str | None = None
    requirement: RequirementSpec
    manifest: SolutionManifest | None = None
    latest_readiness: RequirementReadinessReport | None = None
    latest_execution_plan: ExecutionPlan | None = None
    blueprint_revision: int = Field(default=0, ge=0)
    blueprint: SolutionBlueprint | None = None
    block_subgraphs: list[BlockSubgraphDraft] = Field(default_factory=list)
    construction_state: ConstructionState = Field(default_factory=ConstructionState)


class DesignTurnAccepted(StrictModel):
    build_id: str
    requirement_id: str
    business_task_id: str
    requirement_version: int = Field(ge=1)
    manifest_revision: int = Field(ge=0)
    status: str
