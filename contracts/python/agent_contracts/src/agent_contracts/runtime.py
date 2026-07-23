from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from agent_contracts.base import JsonObject, SemanticVersion, StrictModel
from agent_contracts.capabilities import CapabilityRef
from agent_contracts.common import ArtifactRef, ErrorDetail, SecretRef
from agent_contracts.enums import DataSensitivity, InvocationStatus, RunStatus


class InvocationEnvelope(StrictModel):
    schema_version: str = "invocation.envelope.v1"
    workspace_id: str
    run_id: str
    step_id: str
    invocation_id: str
    solution_id: str
    solution_version: SemanticVersion
    solution_lock_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    capability: CapabilityRef
    input: JsonObject
    artifact_refs: list[ArtifactRef] = Field(default_factory=list)
    secret_refs: list[SecretRef] = Field(default_factory=list)
    permissions: list[str] = Field(default_factory=list)
    deadline: datetime
    idempotency_key: str = Field(min_length=1, max_length=255)
    trace_id: str


class CapabilityResult(StrictModel):
    schema_version: str = "capability.result.v1"
    invocation_id: str
    status: InvocationStatus
    output: JsonObject = Field(default_factory=dict)
    artifacts: list[ArtifactRef] = Field(default_factory=list)
    events: list[JsonObject] = Field(default_factory=list)
    metrics: dict[str, float] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    error: ErrorDetail | None = None
    retryable: bool = False
    compensation_required: bool = False


class RunEvent(StrictModel):
    schema_version: str = "run.event.v1"
    event_id: str
    seq: int = Field(ge=1)
    event_type: str
    occurred_at: datetime
    workspace_id: str
    thread_id: str
    run_id: str
    step_id: str | None = None
    invocation_id: str | None = None
    solution_id: str
    solution_version: SemanticVersion
    capability_id: str | None = None
    capability_version: SemanticVersion | None = None
    status: RunStatus
    trace_id: str
    payload: JsonObject = Field(default_factory=dict)


class CreateRunRequest(StrictModel):
    thread_id: str
    solution_id: str
    solution_version: SemanticVersion
    entrypoint: str
    input: JsonObject = Field(default_factory=dict)
    artifact_refs: list[str] = Field(default_factory=list)


class ThreadCreateRequest(StrictModel):
    title: str = Field(min_length=1, max_length=300)


class ThreadPatchRequest(StrictModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    archived: bool | None = None


class ThreadView(StrictModel):
    id: str
    workspace_id: str
    title: str
    archived: bool
    created_by: str
    created_at: datetime
    updated_at: datetime


class ArtifactView(StrictModel):
    id: str
    workspace_id: str
    filename: str
    content_type: str
    size_bytes: int
    sha256: str
    sensitivity: DataSensitivity
    created_by: str
    created_at: datetime


class ArtifactDownload(StrictModel):
    download_url: str
    expires_in_seconds: int


class RunView(StrictModel):
    id: str
    workspace_id: str
    thread_id: str
    solution_id: str
    solution_version: SemanticVersion
    entrypoint: str
    status: RunStatus
    input: JsonObject
    artifact_refs: list[str] = Field(default_factory=list)
    result: JsonObject | None = None
    error: JsonObject | None = None
    trace_id: str
    idempotency_key: str
    business_task_id: str | None = None
    created_by: str
    created_at: datetime
    updated_at: datetime


class ApprovalResolution(StrictModel):
    decision: Literal["approve", "reject"]
    comment: str = Field(default="", max_length=2000)


class ApprovalView(StrictModel):
    id: str
    workspace_id: str
    run_id: str
    step_id: str
    status: Literal["PENDING", "APPROVED", "REJECTED", "EXPIRED"]
    required_role: str
    requested_by: str
    resolved_by: str | None = None
    resolution: Literal["approve", "reject"] | None = None
    comment: str = ""
    expires_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
