from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import Field

from agent_contracts.base import JsonObject, Sha256, StrictModel
from agent_contracts.enums import DataSensitivity


class ArtifactRef(StrictModel):
    artifact_id: str = Field(min_length=1)
    filename: str = Field(min_length=1)
    content_type: str = "application/octet-stream"
    sha256: Sha256
    size_bytes: int = Field(ge=0)
    sensitivity: DataSensitivity = DataSensitivity.INTERNAL


class SecretRef(StrictModel):
    provider: str = Field(min_length=1)
    name: str = Field(min_length=1)
    version: str | None = None


class RetryPolicy(StrictModel):
    max_attempts: int = Field(default=1, ge=1, le=10)
    initial_backoff_seconds: float = Field(default=1.0, ge=0, le=300)
    max_backoff_seconds: float = Field(default=30.0, ge=0, le=600)
    strategy: Literal["fixed", "exponential"] = "exponential"


class ApprovalPolicy(StrictModel):
    required: bool = False
    role: str = "Reviewer"
    expires_after_seconds: int | None = Field(default=None, ge=60)


class ErrorDetail(StrictModel):
    type: str
    code: str
    message: str
    params: JsonObject = Field(default_factory=dict)


class Provenance(StrictModel):
    created_at: datetime
    created_by: str
    source_revision: str | None = None
    content_sha256: Sha256
    metadata: JsonObject = Field(default_factory=dict)


JsonPatchOperation = Annotated[
    dict[str, Any],
    Field(description="RFC 6902 operation validated again by the edit service"),
]
