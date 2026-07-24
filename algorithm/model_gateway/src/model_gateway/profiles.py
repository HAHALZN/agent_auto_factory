from __future__ import annotations

from typing import Literal

from agent_contracts.base import SemanticVersion, StrictModel
from pydantic import Field


class ModelProfile(StrictModel):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")
    version: SemanticVersion
    provider_protocol: Literal["openai-compatible"] = "openai-compatible"
    base_url: str
    model: str
    api_key_secret_ref: str
    api_style: Literal["chat_completions", "responses"] = "chat_completions"
    timeout_seconds: float = Field(default=120, gt=0, le=600)
    max_retries: int = Field(default=1, ge=0, le=5)
    supports_json_schema: bool = True
    data_policy: Literal["restricted_allowed", "deidentified_only", "public_only"] = (
        "deidentified_only"
    )
