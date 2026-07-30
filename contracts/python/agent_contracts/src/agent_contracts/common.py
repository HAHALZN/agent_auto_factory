from __future__ import annotations

from typing import Literal

from pydantic import Field

from agent_contracts.base import Sha256, StrictModel


class AlgorithmArtifactRef(StrictModel):
    artifact_id: str
    filename: str
    content_type: str
    size_bytes: int = Field(ge=0)
    sha256: Sha256
    internal_object_key: str


class VersionedResourceRef(StrictModel):
    id: str
    version: str
    content_sha256: Sha256


class SecretRef(StrictModel):
    provider: str = Field(min_length=1)
    name: str = Field(min_length=1)
    version: str | None = None


class RetryPolicy(StrictModel):
    max_attempts: int = Field(default=1, ge=1, le=10)
    initial_backoff_seconds: float = Field(default=1.0, ge=0, le=300)
    max_backoff_seconds: float = Field(default=30.0, ge=0, le=600)
    strategy: Literal["fixed", "exponential"] = "exponential"
