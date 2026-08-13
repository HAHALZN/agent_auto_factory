"""V5 natural-language Authoring Session and Turn contracts.

The model only ever emits a restricted ``AuthoringIntent``; deterministic
compilation and hash-bound confirmation live behind the service layer.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator

from agent_contracts.base import JsonObject, StrictModel
from agent_contracts.v5_common import V5ErrorCode
from agent_contracts.v5_workflow import WorkflowCandidateView


class SessionState(StrEnum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"


class TurnState(StrEnum):
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


class AuthoringSessionMode(StrEnum):
    NEW = "NEW"
    EDIT = "EDIT"


class AuthoringMessageRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"
    SYSTEM = "system"


class AuthoringMessageKind(StrEnum):
    TEXT = "text"
    INTENT = "intent"
    ERROR = "error"


class AuthoringCandidateStatus(StrEnum):
    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    REJECTED = "REJECTED"
    SUPERSEDED = "SUPERSEDED"


class AuthoringFieldIntent(StrictModel):
    name: str = Field(min_length=1, max_length=200, pattern=r"^[a-zA-Z_][a-zA-Z0-9_]*$")
    type: Literal["string", "number", "boolean", "object", "array"] = "string"
    required: bool = False
    description: str | None = Field(default=None, max_length=500)


class AuthoringStepIntent(StrictModel):
    key: str = Field(min_length=1, max_length=200)
    name: str = Field(min_length=1, max_length=300)
    objective: str = Field(min_length=1, max_length=4_000)
    depends_on: list[str] = Field(default_factory=list, max_length=20)
    input_fields: list[AuthoringFieldIntent] = Field(default_factory=list, max_length=50)
    output_fields: list[AuthoringFieldIntent] = Field(default_factory=list, max_length=50)
    acceptance: list[str] = Field(min_length=1, max_length=20)


class AuthoringGoalIntent(StrictModel):
    outcome: str = Field(min_length=1, max_length=4_000)
    success_measures: list[str] = Field(min_length=1, max_length=20)
    constraints: list[str] = Field(default_factory=list, max_length=20)


class AuthoringIntent(StrictModel):
    workflow_name: str = Field(min_length=1, max_length=300)
    goal: AuthoringGoalIntent
    steps: list[AuthoringStepIntent] = Field(min_length=1, max_length=30)


AUTHORING_INTENT_JSON_SCHEMA: JsonObject = {
    "type": "object",
    "required": ["workflow_name", "goal", "steps"],
    "properties": {
        "workflow_name": {"type": "string"},
        "goal": {
            "type": "object",
            "required": ["outcome", "success_measures", "constraints"],
            "properties": {
                "outcome": {"type": "string"},
                "success_measures": {"type": "array", "items": {"type": "string"}},
                "constraints": {"type": "array", "items": {"type": "string"}},
            },
        },
        "steps": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "required": [
                    "key",
                    "name",
                    "objective",
                    "depends_on",
                    "input_fields",
                    "output_fields",
                    "acceptance",
                ],
                "properties": {
                    "key": {"type": "string"},
                    "name": {"type": "string"},
                    "objective": {"type": "string"},
                    "depends_on": {"type": "array", "items": {"type": "string"}},
                    "input_fields": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "required": ["name", "type", "required", "description"],
                            "properties": {
                                "name": {"type": "string"},
                                "type": {
                                    "type": "string",
                                    "enum": ["string", "number", "boolean", "object", "array"],
                                },
                                "required": {"type": "boolean"},
                                "description": {"type": ["string", "null"]},
                            },
                        },
                    },
                    "output_fields": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "required": ["name", "type", "required", "description"],
                            "properties": {
                                "name": {"type": "string"},
                                "type": {
                                    "type": "string",
                                    "enum": ["string", "number", "boolean", "object", "array"],
                                },
                                "required": {"type": "boolean"},
                                "description": {"type": ["string", "null"]},
                            },
                        },
                    },
                    "acceptance": {"type": "array", "minItems": 1, "items": {"type": "string"}},
                },
            },
        },
    },
}


class AuthoringSession(StrictModel):
    id: UUID
    workspace_id: UUID
    mode: AuthoringSessionMode
    workflow_id: str | None = None
    base_revision: int | None = Field(default=None, ge=1)
    base_content_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    state: SessionState = SessionState.OPEN
    provider_ref: str = Field(min_length=1, max_length=500)
    model_route_ref: str = Field(min_length=1, max_length=500)
    model_route_version: str = Field(min_length=1, max_length=50)
    provider_ref_hash: str = Field(min_length=64, max_length=64)
    model_route_ref_hash: str = Field(min_length=64, max_length=64)
    created_by: str = Field(min_length=1, max_length=500)
    created_at: datetime
    updated_at: datetime


class AuthoringTurn(StrictModel):
    id: UUID
    session_id: UUID
    seq: int = Field(ge=1)
    state: TurnState
    user_text: str
    intent: AuthoringIntent | None = None
    error_code: V5ErrorCode | None = None
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime


class AuthoringMessage(StrictModel):
    id: UUID
    session_id: UUID
    turn_id: UUID | None = None
    seq: int = Field(ge=1)
    role: AuthoringMessageRole
    kind: AuthoringMessageKind
    content: str
    created_at: datetime


class AuthoringCandidateLink(StrictModel):
    id: UUID
    session_id: UUID
    turn_id: UUID
    patch_id: UUID | None = None
    candidate_id: UUID | None = None
    candidate_content_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    status: AuthoringCandidateStatus
    created_at: datetime


class AuthoringSessionEvent(StrictModel):
    id: UUID
    session_id: UUID
    seq: int = Field(ge=1)
    event_type: str = Field(min_length=1, max_length=100)
    payload: JsonObject = Field(default_factory=dict)
    occurred_at: datetime


class AuthoringSessionView(StrictModel):
    session: AuthoringSession
    candidate_links: list[AuthoringCandidateLink] = Field(default_factory=list)


class AuthoringMessagePage(StrictModel):
    messages: list[AuthoringMessage]
    next_cursor: int | None = None


class AuthoringTurnView(StrictModel):
    session: AuthoringSession
    turn: AuthoringTurn
    messages: list[AuthoringMessage] = Field(default_factory=list)
    candidate_link: AuthoringCandidateLink | None = None
    candidate: WorkflowCandidateView | None = None


class CreateAuthoringSessionRequest(StrictModel):
    mode: AuthoringSessionMode
    name: str | None = Field(default=None, min_length=1, max_length=300)
    workflow_id: str | None = None
    base_revision: int | None = Field(default=None, ge=1)
    base_content_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def validate_mode_shape(self) -> CreateAuthoringSessionRequest:
        if self.mode == AuthoringSessionMode.NEW:
            if (
                self.workflow_id is not None
                or self.base_revision is not None
                or self.base_content_sha256 is not None
            ):
                raise ValueError("NEW sessions must not pin a workflow revision")
        elif not self.workflow_id or self.base_revision is None:
            raise ValueError("EDIT sessions require workflow_id and base_revision")
        return self


class CreateAuthoringTurnRequest(StrictModel):
    user_text: str = Field(min_length=1, max_length=8_000)


class CloseAuthoringSessionRequest(StrictModel):
    reason: str | None = Field(default=None, max_length=2_000)
