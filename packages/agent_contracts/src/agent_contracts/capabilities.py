from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import Field, model_validator

from agent_contracts.base import JsonObject, SemanticVersion, Sha256, StrictModel
from agent_contracts.common import RetryPolicy


class CapabilityKind(StrEnum):
    TASK = "task"
    TOOL = "tool"
    AGENT = "agent"
    EVALUATOR = "evaluator"


class CapabilityStatus(StrEnum):
    DRAFT = "DRAFT"
    VERIFIED = "VERIFIED"
    STABLE = "STABLE"
    DEPRECATED = "DEPRECATED"
    RETIRED = "RETIRED"


class Visibility(StrEnum):
    PRIVATE = "private"
    WORKSPACE = "workspace"
    ORGANIZATION = "organization"
    PLATFORM = "platform"


class SideEffectSpec(StrictModel):
    mode: Literal["none", "read", "write", "external"] = "none"
    description: str = ""
    requires_approval: bool = False
    compensation_capability: str | None = None


class QualityGate(StrictModel):
    metric: str
    operator: Literal["eq", "gte", "lte"]
    threshold: float
    blocking: bool = True


class CapabilityManifest(StrictModel):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")
    version: SemanticVersion
    owner: str = Field(min_length=1)
    organization_id: str | None = None
    workspace_id: str | None = None
    kind: CapabilityKind
    visibility: Visibility = Visibility.PLATFORM
    status: CapabilityStatus = CapabilityStatus.DRAFT
    description: str = ""
    input_schema: JsonObject
    output_schema: JsonObject
    requires: list[str] = Field(default_factory=list)
    provides: list[str] = Field(default_factory=list)
    timeout_seconds: int = Field(default=120, gt=0, le=3600)
    retry: RetryPolicy = Field(default_factory=RetryPolicy)
    idempotency: Literal["none", "keyed", "inherent"] = "none"
    side_effects: SideEffectSpec = Field(default_factory=SideEffectSpec)
    permissions: list[str] = Field(default_factory=list)
    secret_refs: list[str] = Field(default_factory=list)
    runtime_compatibility: str = ">=1.0.0,<2.0.0"
    executor_ref: str = Field(min_length=1)
    image_digest: str | None = Field(default=None, pattern=r"^sha256:[0-9a-f]{64}$")
    dependencies: list[str] = Field(default_factory=list)
    quality_gates: list[QualityGate] = Field(default_factory=list)
    content_sha256: Sha256 | None = None

    @model_validator(mode="after")
    def validate_side_effect_policy(self) -> CapabilityManifest:
        if self.visibility is Visibility.WORKSPACE and not self.workspace_id:
            raise ValueError("workspace-visible capabilities require workspace_id")
        if self.visibility is Visibility.ORGANIZATION and not self.organization_id:
            raise ValueError("organization-visible capabilities require organization_id")
        input_required = set(self.input_schema.get("required") or [])
        output_properties = set((self.output_schema.get("properties") or {}).keys())
        if not set(self.requires).issubset(input_required):
            raise ValueError("capability requires must be required by input_schema")
        if not set(self.provides).issubset(output_properties):
            raise ValueError("capability provides must exist in output_schema")
        if self.side_effects.mode in {"write", "external"}:
            if self.idempotency == "none":
                raise ValueError("write and external capabilities require idempotency")
            if not (
                self.side_effects.requires_approval or self.side_effects.compensation_capability
            ):
                raise ValueError("write and external capabilities require approval or compensation")
        return self


class CapabilityRef(StrictModel):
    id: str
    version: SemanticVersion
    content_sha256: Sha256 | None = None
