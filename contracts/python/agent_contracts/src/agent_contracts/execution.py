from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import Field, model_validator

from agent_contracts.base import JsonObject, SemanticVersion, Sha256, StrictModel


class StageExecutionMode(StrEnum):
    AUTO = "AUTO"
    HUMAN = "HUMAN"
    ASSISTED = "ASSISTED"
    AUTO_WITH_HUMAN_FALLBACK = "AUTO_WITH_HUMAN_FALLBACK"


class StageFailureCategory(StrEnum):
    TRANSIENT_FAILURE = "TRANSIENT_FAILURE"
    CAPABILITY_FAILURE = "CAPABILITY_FAILURE"
    QUALITY_FAILURE = "QUALITY_FAILURE"
    NO_CAPABILITY = "NO_CAPABILITY"
    POLICY_FAILURE = "POLICY_FAILURE"


class StageFailureAction(StrEnum):
    RETRY_SAME_PROVIDER = "RETRY_SAME_PROVIDER"
    TRY_NEXT_PROVIDER = "TRY_NEXT_PROVIDER"
    DISPATCH_HUMAN_TASK = "DISPATCH_HUMAN_TASK"
    FAIL_STAGE = "FAIL_STAGE"


def _default_failure_actions() -> dict[StageFailureCategory, StageFailureAction]:
    return {
        StageFailureCategory.TRANSIENT_FAILURE: StageFailureAction.RETRY_SAME_PROVIDER,
        StageFailureCategory.CAPABILITY_FAILURE: StageFailureAction.TRY_NEXT_PROVIDER,
        StageFailureCategory.QUALITY_FAILURE: StageFailureAction.TRY_NEXT_PROVIDER,
        StageFailureCategory.NO_CAPABILITY: StageFailureAction.DISPATCH_HUMAN_TASK,
        StageFailureCategory.POLICY_FAILURE: StageFailureAction.FAIL_STAGE,
    }


def _default_provider_types() -> list[
    Literal["function", "http", "mcp", "container", "agent"]
]:
    return ["function", "http", "mcp", "container", "agent"]


def _default_package_statuses() -> list[Literal["verified", "stable"]]:
    return ["verified", "stable"]


def _default_side_effects() -> list[
    Literal["none", "read", "external_read", "notify", "write", "destructive"]
]:
    return ["none", "read", "external_read"]


class StageAcceptancePolicy(StrictModel):
    min_confidence: float | None = Field(default=None, ge=0, le=1)
    evidence_field: str | None = Field(default=None, min_length=1, max_length=200)


class StageExecutionPolicy(StrictModel):
    mode: StageExecutionMode = StageExecutionMode.AUTO_WITH_HUMAN_FALLBACK
    allowed_provider_types: list[
        Literal["function", "http", "mcp", "container", "agent"]
    ] = Field(
        default_factory=_default_provider_types
    )
    acceptable_package_statuses: list[Literal["verified", "stable"]] = Field(
        default_factory=_default_package_statuses
    )
    max_automation_attempts: int = Field(default=3, ge=0, le=20)
    provider_timeout_seconds: int = Field(default=300, ge=1, le=3600)
    max_total_cost: float | None = Field(default=None, ge=0)
    allowed_side_effects: list[
        Literal["none", "read", "external_read", "notify", "write", "destructive"]
    ] = Field(
        default_factory=_default_side_effects
    )
    allowed_data_classes: list[str] | None = None
    allow_external_transfer: bool = False
    allow_approval_required: bool = False
    max_failure_impact: Literal["low", "medium", "high"] = "medium"
    allow_agent_delegation: bool = True
    max_delegation_depth: int = Field(default=2, ge=0, le=10)
    failure_actions: dict[StageFailureCategory, StageFailureAction] = Field(
        default_factory=_default_failure_actions
    )

    @model_validator(mode="after")
    def human_modes_remain_recoverable(self) -> StageExecutionPolicy:
        if self.mode is StageExecutionMode.HUMAN and self.max_automation_attempts != 0:
            self.max_automation_attempts = 0
        if (
            self.failure_actions.get(
                StageFailureCategory.POLICY_FAILURE,
                StageFailureAction.FAIL_STAGE,
            )
            is not StageFailureAction.FAIL_STAGE
        ):
            raise ValueError("POLICY_FAILURE must use FAIL_STAGE")
        return self


class HumanTaskTemplate(StrictModel):
    title: str = Field(min_length=1, max_length=300)
    instructions: str = Field(default="", max_length=8_000)
    deadline_seconds: int | None = Field(default=None, ge=60, le=2_592_000)


class StageProviderRequirements(StrictModel):
    required_permissions: list[str] = Field(default_factory=list)
    allowed_risk_level: Literal["low", "medium", "high"] = "medium"
    max_cost: float | None = Field(default=None, ge=0)
    preferred_reliability: Literal["standard", "high"] = "standard"


class BusinessStageSpec(StrictModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    name: str = Field(min_length=1, max_length=300)
    objective: str = Field(min_length=1, max_length=4_000)
    input_schema: JsonObject = Field(default_factory=dict)
    output_schema: JsonObject = Field(default_factory=dict)
    acceptance_policy: StageAcceptancePolicy = Field(default_factory=StageAcceptancePolicy)
    provider_requirements: StageProviderRequirements = Field(
        default_factory=StageProviderRequirements
    )
    execution_policy: StageExecutionPolicy = Field(default_factory=StageExecutionPolicy)
    human_task_template: HumanTaskTemplate | None = None
    source_message_ids: list[str] = Field(default_factory=list, min_length=1)
    requirement_revision: int = Field(default=1, ge=1)

    @model_validator(mode="after")
    def human_execution_has_template(self) -> BusinessStageSpec:
        if (
            self.execution_policy.mode
            in {
                StageExecutionMode.HUMAN,
                StageExecutionMode.ASSISTED,
                StageExecutionMode.AUTO_WITH_HUMAN_FALLBACK,
            }
            and self.human_task_template is None
        ):
            self.human_task_template = HumanTaskTemplate(
                title=self.name,
                instructions=self.objective,
            )
        return self


class HumanTaskStatus(StrEnum):
    OPEN = "OPEN"
    ASSIGNED = "ASSIGNED"
    CLAIMED = "CLAIMED"
    SUBMITTED = "SUBMITTED"
    NEEDS_REVISION = "NEEDS_REVISION"
    COMPLETED = "COMPLETED"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"


class HumanTaskRequest(StrictModel):
    objective: str = Field(min_length=1, max_length=4_000)
    instructions: str = Field(default="", max_length=8_000)
    input: JsonObject = Field(default_factory=dict)
    partial_result: JsonObject = Field(default_factory=dict)
    output_schema: JsonObject = Field(default_factory=dict)
    acceptance_policy: StageAcceptancePolicy = Field(default_factory=StageAcceptancePolicy)
    deadline_seconds: int | None = Field(default=None, ge=60, le=2_592_000)
    delegation_depth: int = Field(default=0, ge=0, le=10)
    resume_context: JsonObject = Field(default_factory=dict)


class HumanTaskSubmissionRequest(StrictModel):
    submission_id: str = Field(min_length=1, max_length=200)
    output: JsonObject = Field(default_factory=dict)
    attachment_ids: list[str] = Field(default_factory=list, max_length=100)


class HumanTaskSubmission(HumanTaskSubmissionRequest):
    task_id: str = Field(min_length=1, max_length=200)


class HumanTaskView(StrictModel):
    id: str
    workspace_id: str
    run_id: str
    stage_id: str
    node_id: str
    delegation_sequence: int = Field(ge=0)
    status: HumanTaskStatus
    version: int = Field(ge=1)
    request: HumanTaskRequest
    assigned_to: str | None = None
    assigned_by: str | None = None
    assigned_at: datetime | None = None
    claimed_by: str | None = None
    claimed_at: datetime | None = None
    submitted_output: JsonObject | None = None
    validation_errors: list[str] = Field(default_factory=list)
    deadline_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class HumanTaskListView(StrictModel):
    tasks: list[HumanTaskView] = Field(default_factory=list)


class ClaimHumanTaskRequest(StrictModel):
    expected_version: int = Field(ge=1)


class ReleaseHumanTaskRequest(ClaimHumanTaskRequest):
    pass


class AssignHumanTaskRequest(ClaimHumanTaskRequest):
    assigned_to: str = Field(min_length=1, max_length=200)


class UnassignHumanTaskRequest(ClaimHumanTaskRequest):
    pass


class ProviderResolutionCandidate(StrictModel):
    capability_id: str
    capability_version: SemanticVersion
    capability_sha256: Sha256
    package_id: str
    package_version: SemanticVersion
    package_sha256: Sha256
    provider_type: Literal["function", "http", "mcp", "container", "agent"]
    score: float
    reasons: list[str] = Field(default_factory=list)
    risk: JsonObject = Field(default_factory=dict)
    agent_spec: JsonObject | None = None


class ProviderResolution(StrictModel):
    stage_id: str
    candidates: list[ProviderResolutionCandidate] = Field(default_factory=list)
    rejected: list[JsonObject] = Field(default_factory=list)
    resolved_at: datetime


class StageExecutionAttempt(StrictModel):
    attempt: int = Field(ge=1)
    provider: ProviderResolutionCandidate | None = None
    status: Literal[
        "RUNNING",
        "SUCCEEDED",
        "FAILED",
        "DELEGATION_REQUIRED",
        "WAITING_EXTERNAL",
    ]
    failure_category: StageFailureCategory | None = None
    raw_output: JsonObject = Field(default_factory=dict)
    validation_errors: list[str] = Field(default_factory=list)


class StageExecutionView(StrictModel):
    run_id: str
    stage_id: str
    node_id: str
    status: Literal["IDLE", "RUNNING", "WAITING_EXTERNAL", "SUCCEEDED", "FAILED"]
    attempts: list[StageExecutionAttempt] = Field(default_factory=list)
    standard_output: JsonObject | None = None
    human_task_id: str | None = None
    rejected_candidates: list[JsonObject] = Field(default_factory=list)


class StageExecutionListView(StrictModel):
    executions: list[StageExecutionView] = Field(default_factory=list)


class StageExecutionResult(StrictModel):
    stage_id: str
    node_id: str
    provider: ProviderResolutionCandidate | None = None
    attempt: int = Field(ge=0)
    status: Literal[
        "SUCCEEDED",
        "DELEGATION_REQUIRED",
        "FAILED",
        "WAITING_EXTERNAL",
    ]
    raw_result: JsonObject = Field(default_factory=dict)
    standard_output: JsonObject | None = None
    validation_errors: list[str] = Field(default_factory=list)
    failure_category: StageFailureCategory | None = None
    human_task_id: str | None = None
