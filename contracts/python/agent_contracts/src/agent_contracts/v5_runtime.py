from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator

from agent_contracts.base import JsonObject, Sha256, StrictModel
from agent_contracts.v5_build import (
    CapabilityDefinition,
    CapabilityProviderBinding,
    ExecutionPlanSnapshot,
    LockedProviderCandidate,
    ProviderDefinition,
    ProviderExecutor,
    WorkflowTopologySnapshot,
)
from agent_contracts.v5_common import (
    ActionExecutionStatus,
    ActionExecutionStrategy,
    HumanTaskKind,
    HumanTaskStatus,
    InvocationStatus,
    ResourceRefV5,
    V5ErrorDetail,
    V5EventName,
    resource_content_sha256,
)
from agent_contracts.v5_governance import GovernanceDecision, ProcessCaptureEvent


class CreateWorkflowRunV5Request(StrictModel):
    schema_version: Literal["workflow-run.create.v5"] = "workflow-run.create.v5"
    workspace_id: UUID
    release_ref: ResourceRefV5
    snapshot: ExecutionPlanSnapshot
    input: JsonObject
    idempotency_key: str = Field(min_length=1, max_length=300)


class WorkflowRunV5View(StrictModel):
    schema_version: Literal["workflow-run.v5"] = "workflow-run.v5"
    id: UUID
    workspace_id: UUID
    release_ref: ResourceRefV5
    snapshot_ref: ResourceRefV5
    version: int = Field(ge=1)
    status: Literal["PENDING", "RUNNING", "WAITING_FOR_HUMAN", "COMPLETED", "FAILED", "CANCELLED"]
    input: JsonObject
    output: JsonObject | None = None
    error: V5ErrorDetail | None = None
    trace_id: str
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None


class ActionExecution(StrictModel):
    schema_version: Literal["action-execution.v5"] = "action-execution.v5"
    id: UUID
    workspace_id: UUID
    run_id: UUID
    stage_id: str
    action_id: str
    snapshot_ref: ResourceRefV5
    strategy: ActionExecutionStrategy
    status: ActionExecutionStatus
    version: int = Field(ge=1)
    attempt: int = Field(ge=1)
    input: JsonObject
    standard_output: JsonObject | None = None
    validation_result: JsonObject | None = None
    error: V5ErrorDetail | None = None
    created_at: datetime
    updated_at: datetime


class Invocation(StrictModel):
    schema_version: Literal["invocation.v5"] = "invocation.v5"
    id: UUID
    action_execution_id: UUID
    candidate_ordinal: int = Field(ge=0)
    attempt: int = Field(ge=1)
    provider_ref: ResourceRefV5
    executor_ref: ResourceRefV5
    governance_decision_id: UUID
    idempotency_key: str
    request_sha256: Sha256
    status: InvocationStatus
    attempts: int = Field(ge=0)
    available_at: datetime
    lease_expires_at: datetime | None = None
    claimed_by: str | None = None
    input_sha256: Sha256
    output_sha256: Sha256 | None = None
    result: JsonObject | None = None
    error: V5ErrorDetail | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None


class HumanTaskV5(StrictModel):
    schema_version: Literal["human-task.v5"] = "human-task.v5"
    id: UUID
    workspace_id: UUID
    run_id: UUID
    action_execution_id: UUID | None = None
    stage_id: str
    action_id: str | None = None
    gate_id: str | None = None
    kind: HumanTaskKind
    template_ref: ResourceRefV5 | None = None
    request: JsonObject
    status: HumanTaskStatus
    version: int = Field(ge=1)
    assigned_to: UUID | None = None
    claimed_by: UUID | None = None
    submission: JsonObject | None = None
    validation_errors: list[JsonObject] = Field(default_factory=list)
    deadline_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    @model_validator(mode="after")
    def validate_task_kind(self) -> HumanTaskV5:
        action_branch = self.action_execution_id is not None and self.action_id is not None
        gate_branch = self.gate_id is not None
        if action_branch == gate_branch:
            raise ValueError("Human Task must select exactly one Action or HUMAN_GATE branch")
        if self.kind is HumanTaskKind.ACTION_WORK:
            if not action_branch or self.template_ref is None:
                raise ValueError("ACTION_WORK requires Action identity and Human template")
        elif not gate_branch or self.action_execution_id is not None or self.action_id is not None:
            raise ValueError("GATE_DECISION requires only a gate_id")
        return self


class StageCheckpoint(StrictModel):
    schema_version: Literal["stage-checkpoint.v5"] = "stage-checkpoint.v5"
    id: UUID
    workspace_id: UUID
    run_id: UUID
    stage_id: str
    sequence: int = Field(ge=1)
    snapshot_ref: ResourceRefV5
    state: JsonObject
    output_refs: list[ResourceRefV5]
    validator_result: JsonObject
    content_sha256: Sha256
    created_at: datetime


def _resource_matches(
    ref: ResourceRefV5,
    resource: CapabilityDefinition
    | ProviderDefinition
    | CapabilityProviderBinding
    | ProviderExecutor,
) -> bool:
    return (
        ref.id == resource.id
        and ref.version == resource.version
        and ref.content_sha256 == resource.content_sha256
    )


class LockedProviderExecutionRequest(StrictModel):
    schema_version: Literal["locked-provider-execution.request.v5"] = (
        "locked-provider-execution.request.v5"
    )
    workspace_id: UUID
    run_id: UUID
    action_execution_id: UUID
    invocation_id: UUID
    idempotency_key: str = Field(min_length=1, max_length=300)
    release_ref: ResourceRefV5
    snapshot_ref: ResourceRefV5
    action_contract_ref: ResourceRefV5
    capability: CapabilityDefinition
    provider: ProviderDefinition
    binding: CapabilityProviderBinding
    executor: ProviderExecutor
    candidate: LockedProviderCandidate
    input: JsonObject
    request_sha256: Sha256

    @model_validator(mode="after")
    def validate_locked_resources(self) -> LockedProviderExecutionRequest:
        if not _resource_matches(self.candidate.provider_ref, self.provider):
            raise ValueError("candidate Provider ref does not match locked Provider")
        if not _resource_matches(self.candidate.executor_ref, self.executor):
            raise ValueError("candidate Executor ref does not match locked Executor")
        if self.candidate.capability_binding_ref is None or not _resource_matches(
            self.candidate.capability_binding_ref, self.binding
        ):
            raise ValueError("candidate Binding ref does not match locked Binding")
        if not _resource_matches(self.binding.capability_ref, self.capability):
            raise ValueError("Binding does not connect the locked Capability")
        if not _resource_matches(self.binding.provider_ref, self.provider):
            raise ValueError("Binding does not connect the locked Provider")
        if self.provider.required_executor_kind != self.executor.kind:
            raise ValueError("Provider requires a different Executor kind")
        if self.executor.kind not in self.binding.allowed_executor_kinds:
            raise ValueError("Binding does not allow the locked Executor kind")
        if self.provider.kind not in self.executor.supported_provider_kinds:
            raise ValueError("Executor does not support the locked Provider kind")
        entrypoint = self.provider.implementation.get("entrypoint")
        if (
            not isinstance(entrypoint, str)
            or entrypoint not in self.executor.deployment_allowlist
        ):
            raise ValueError("Provider implementation is not deployment-approved")
        if self.request_sha256 != resource_content_sha256(self):
            raise ValueError("request_sha256 does not match locked request")
        return self


class LockedProviderExecutionResult(StrictModel):
    schema_version: Literal["locked-provider-execution.result.v5"] = (
        "locked-provider-execution.result.v5"
    )
    invocation_id: UUID
    idempotency_key: str
    status: Literal["SUCCEEDED", "FAILED"]
    output: JsonObject = Field(default_factory=dict)
    output_sha256: Sha256 | None = None
    error: V5ErrorDetail | None = None
    metrics: JsonObject = Field(default_factory=dict)
    completed_at: datetime
    result_sha256: Sha256

    @model_validator(mode="after")
    def validate_result(self) -> LockedProviderExecutionResult:
        if self.status == "SUCCEEDED" and (self.output_sha256 is None or self.error is not None):
            raise ValueError("successful execution requires output hash and no error")
        if self.status == "FAILED" and self.error is None:
            raise ValueError("failed execution requires an error")
        if self.result_sha256 != resource_content_sha256(self):
            raise ValueError("result_sha256 does not match locked result")
        return self


class ClaimHumanTaskV5Request(StrictModel):
    expected_version: int = Field(ge=1)
    idempotency_key: str = Field(min_length=1, max_length=300)


class SubmitHumanTaskV5Request(StrictModel):
    submission_id: str = Field(min_length=1, max_length=200)
    expected_version: int = Field(ge=1)
    output: JsonObject | None = None
    decision_id: str | None = None
    selected_route: str | None = None
    comment: str | None = Field(default=None, max_length=2_000)
    attachment_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_submission_shape(self) -> SubmitHumanTaskV5Request:
        has_output = self.output is not None
        has_decision = self.decision_id is not None and self.selected_route is not None
        if has_output == has_decision:
            raise ValueError("submission must contain exactly one Action output or Gate decision")
        return self


class HumanTaskSubmissionV5(StrictModel):
    human_task_id: UUID
    submission_id: str
    request_sha256: Sha256
    task: HumanTaskV5
    replayed: bool
    created_at: datetime


class ResumeWorkflowRunV5Request(StrictModel):
    expected_run_version: int = Field(ge=1)
    checkpoint_ref: ResourceRefV5
    source_event_id: str = Field(min_length=1, max_length=200)


class CancelWorkflowRunV5Request(StrictModel):
    expected_run_version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=2_000)
    source_event_id: str = Field(min_length=1, max_length=200)


class CancelWorkflowRunV5Response(StrictModel):
    run: WorkflowRunV5View
    cancelled_action_execution_ids: list[UUID]
    cancelled_human_task_ids: list[UUID]


class RuntimeEventV5(StrictModel):
    schema_version: Literal["runtime-event.v5"] = "runtime-event.v5"
    id: UUID
    workspace_id: UUID
    aggregate_type: Literal[
        "WORKFLOW",
        "BUILD_CANDIDATE",
        "RELEASE",
        "RUN",
        "ACTION_EXECUTION",
        "INVOCATION",
        "HUMAN_TASK",
        "CAPABILITY_GAP",
        "DATASET",
        "PROMOTION",
    ]
    aggregate_id: UUID
    run_id: UUID | None = None
    event_name: V5EventName
    sequence: int = Field(ge=1)
    source_event_id: str = Field(min_length=1, max_length=200)
    payload: JsonObject
    occurred_at: datetime


class WorkflowRunQueueV5View(StrictModel):
    run_id: UUID
    attempts: int = Field(ge=0)
    available_at: datetime
    lease_expires_at: datetime | None = None
    claimed_by: str | None = None


class RuntimeDebuggerV5View(StrictModel):
    run: WorkflowRunV5View
    snapshot_ref: ResourceRefV5
    workflow_topology: WorkflowTopologySnapshot
    action_executions: list[ActionExecution]
    invocations: list[Invocation]
    human_tasks: list[HumanTaskV5]
    checkpoints: list[StageCheckpoint]
    governance_decisions: list[GovernanceDecision]
    process_capture_events: list[ProcessCaptureEvent]
    events: list[RuntimeEventV5]
    next_event_sequence: int
