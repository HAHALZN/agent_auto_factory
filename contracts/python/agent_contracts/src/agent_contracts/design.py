from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import Field, model_validator

from agent_contracts.base import JsonObject, StrictModel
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
    action: Literal["inspect_capability", "start_workflow_build"]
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
            raise ValueError(
                "smart_delete_analysis requires SMART_DELETE_ANALYSIS response kind"
            )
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


class DesignTurnAccepted(StrictModel):
    build_id: str
    requirement_id: str
    business_task_id: str
    requirement_version: int = Field(ge=1)
    manifest_revision: int = Field(ge=0)
    status: str
