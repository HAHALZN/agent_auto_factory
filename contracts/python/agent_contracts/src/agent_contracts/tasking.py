from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, model_validator

from agent_contracts.base import JsonObject, StrictModel
from agent_contracts.design import DesignSolutionPayload
from agent_contracts.enums import (
    AlgorithmTaskStatus,
    BusinessTaskStatus,
    BusinessTaskType,
)
from agent_contracts.requirements import RequirementSpec
from agent_contracts.solutions import GraphCommand, SolutionManifest


class PlanSolutionPayload(StrictModel):
    kind: Literal[BusinessTaskType.PLAN_SOLUTION] = BusinessTaskType.PLAN_SOLUTION
    requirement: RequirementSpec
    solution_version: str = Field(pattern=r"^\d+\.\d+\.\d+$")


class ReviseSolutionPayload(StrictModel):
    kind: Literal[BusinessTaskType.REVISE_SOLUTION] = BusinessTaskType.REVISE_SOLUTION
    base_revision: int = Field(ge=1)
    manifest: SolutionManifest
    instruction: str = Field(default="", max_length=10_000)
    selected_node_ids: list[str] = Field(default_factory=list)
    commands: list[GraphCommand] = Field(default_factory=list)

    @model_validator(mode="after")
    def exactly_one_edit_source(self) -> ReviseSolutionPayload:
        if bool(self.instruction) == bool(self.commands):
            raise ValueError("provide exactly one of instruction or commands")
        return self


class EvaluateSolutionPayload(StrictModel):
    kind: Literal[BusinessTaskType.EVALUATE_SOLUTION] = BusinessTaskType.EVALUATE_SOLUTION
    manifest: SolutionManifest


class RunSolutionPayload(StrictModel):
    kind: Literal[BusinessTaskType.RUN_SOLUTION] = BusinessTaskType.RUN_SOLUTION
    manifest: SolutionManifest
    entrypoint: str = Field(min_length=1, max_length=100)
    input: JsonObject = Field(default_factory=dict)
    artifact_refs: list[str] = Field(default_factory=list)
    resolved_resources: dict[str, JsonObject] = Field(default_factory=dict)


AlgorithmTaskPayload = Annotated[
    DesignSolutionPayload
    | PlanSolutionPayload
    | ReviseSolutionPayload
    | EvaluateSolutionPayload
    | RunSolutionPayload,
    Field(discriminator="kind"),
]


class AlgorithmArtifactRef(StrictModel):
    artifact_id: str
    filename: str
    content_type: str
    size_bytes: int = Field(ge=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    internal_object_key: str


class AlgorithmTaskError(StrictModel):
    code: str = Field(min_length=1, max_length=100)
    message: str = Field(min_length=1, max_length=2000)
    retryable: bool = False
    details: JsonObject = Field(default_factory=dict)


class AlgorithmTaskStepView(StrictModel):
    sequence: int = Field(ge=1)
    node_id: str
    capability_id: str
    capability_version: str
    status: str
    input: JsonObject = Field(default_factory=dict)
    output: JsonObject | None = None
    error: JsonObject | None = None
    started_at: datetime
    updated_at: datetime


class CreateBusinessTaskRequest(StrictModel):
    task_type: BusinessTaskType
    domain_type: str = Field(min_length=1, max_length=100)
    domain_id: str = Field(min_length=1, max_length=200)
    payload: AlgorithmTaskPayload
    deadline_at: datetime | None = None

    @model_validator(mode="after")
    def task_type_matches_payload(self) -> CreateBusinessTaskRequest:
        if self.task_type is not self.payload.kind:
            raise ValueError("task_type must match payload.kind")
        return self


class BusinessTaskView(StrictModel):
    business_task_id: str
    workspace_id: str
    task_type: BusinessTaskType
    domain_type: str
    domain_id: str
    status: BusinessTaskStatus
    result: JsonObject | None = None
    result_artifacts: list[AlgorithmArtifactRef] = Field(default_factory=list)
    error: AlgorithmTaskError | None = None
    cancel_requested: bool = False
    current_attempt_no: int = Field(ge=1)
    trace_id: str
    deadline_at: datetime
    created_at: datetime
    updated_at: datetime


class BusinessTaskEventView(StrictModel):
    schema_version: Literal["business-task.event.v1"] = "business-task.event.v1"
    event_id: str
    seq: int = Field(ge=1)
    request_id: str
    trace_id: str
    event_type: str
    previous_status: BusinessTaskStatus | None = None
    status: BusinessTaskStatus
    occurred_at: datetime
    payload: JsonObject = Field(default_factory=dict)


class CancelBusinessTaskRequest(StrictModel):
    reason: str = Field(default="", max_length=1000)


class SubmitAlgorithmTaskRequest(StrictModel):
    schema_version: Literal["algorithm-task.submit.v1"] = "algorithm-task.submit.v1"
    workspace_id: str
    business_task_id: str
    request_id: str
    task_type: BusinessTaskType
    payload: AlgorithmTaskPayload
    deadline_at: datetime
    trace_id: str
    max_attempts: int = Field(default=3, ge=1, le=10)
    priority: int = Field(default=0, ge=-100, le=100)

    @model_validator(mode="after")
    def task_type_matches_payload(self) -> SubmitAlgorithmTaskRequest:
        if self.task_type is not self.payload.kind:
            raise ValueError("task_type must match payload.kind")
        return self


class SubmitAlgorithmTaskResponse(StrictModel):
    algorithm_task_id: str
    status: AlgorithmTaskStatus
    request_id: str
    accepted_at: datetime


class AlgorithmTaskView(StrictModel):
    algorithm_task_id: str
    workspace_id: str
    business_task_id: str
    request_id: str
    task_type: BusinessTaskType
    status: AlgorithmTaskStatus
    attempt_count: int = Field(ge=0)
    result: JsonObject | None = None
    artifacts: list[AlgorithmArtifactRef] = Field(default_factory=list)
    error: AlgorithmTaskError | None = None
    wait_reason: str | None = None
    trace_id: str
    deadline_at: datetime
    created_at: datetime
    updated_at: datetime


class CancelAlgorithmTaskRequest(StrictModel):
    request_id: str
    reason: str = Field(default="", max_length=1000)


class AlgorithmTaskSignal(StrictModel):
    request_id: str
    signal: Literal["approval_resolved"]
    payload: JsonObject = Field(default_factory=dict)


class AlgorithmTaskCallback(StrictModel):
    schema_version: Literal["algorithm-task.callback.v1"] = "algorithm-task.callback.v1"
    event_id: str
    event_seq: int = Field(ge=1)
    algorithm_task_id: str
    workspace_id: str
    business_task_id: str
    request_id: str
    status: AlgorithmTaskStatus
    result: JsonObject | None = None
    steps: list[AlgorithmTaskStepView] = Field(default_factory=list)
    artifacts: list[AlgorithmArtifactRef] = Field(default_factory=list)
    error: AlgorithmTaskError | None = None
    event_type: str = "status_changed"
    payload: JsonObject = Field(default_factory=dict)
    trace_id: str
    occurred_at: datetime
