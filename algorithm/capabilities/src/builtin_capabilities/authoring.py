from __future__ import annotations

from enum import StrEnum
from typing import Literal

from agent_contracts.base import JsonObject, SemanticVersion, Sha256, StrictModel
from agent_contracts.common import RetryPolicy
from pydantic import Field, model_validator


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


class CapabilityExecutionProfile(StrictModel):
    p50_seconds: float = Field(default=1.0, ge=0)
    p95_seconds: float = Field(default=5.0, ge=0)
    hard_timeout_seconds: int = Field(default=120, gt=0, le=86400)
    expected_fan_out: int = Field(default=1, ge=1, le=100_000)
    resource_type: Literal["cpu", "gpu", "io", "model", "mixed"] = "cpu"
    scheduling: Literal["interactive", "background", "either"] = "either"
    requires_interaction: bool = False

    @model_validator(mode="after")
    def latency_order(self) -> CapabilityExecutionProfile:
        if self.p95_seconds < self.p50_seconds:
            raise ValueError("p95_seconds must be greater than or equal to p50_seconds")
        if self.hard_timeout_seconds < self.p95_seconds:
            raise ValueError("hard_timeout_seconds must cover p95_seconds")
        return self


class ResourceSlotSpec(StrictModel):
    name: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    resource_type: Literal["prompt", "schema", "policy", "knowledge", "model"]
    required: bool = True
    description: str = ""
    customer_versionable: bool = False


class CapabilityLocalizedText(StrictModel):
    """Human-facing capability copy for one BCP-47 locale."""

    display_name: str = Field(min_length=1, max_length=300)
    description: str = Field(default="", max_length=4_000)
    business_examples: list[str] = Field(default_factory=list, max_length=20)


class DynamicAgentConfig(StrictModel):
    goal: str = Field(min_length=1, max_length=10_000)
    allowed_capabilities: list[CapabilityRef] = Field(min_length=1)
    completion_schema: JsonObject
    max_steps: int = Field(default=12, ge=1, le=100)
    max_total_seconds: int = Field(default=300, ge=1, le=3600)
    max_model_tokens: int = Field(default=30_000, ge=1)
    max_consecutive_failures: int = Field(default=3, ge=1, le=20)
    max_calls_per_capability: int = Field(default=2, ge=1, le=20)


class BuiltinCapabilityDefinition(StrictModel):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")
    version: SemanticVersion
    owner: str = Field(min_length=1)
    organization_id: str | None = None
    workspace_id: str | None = None
    kind: CapabilityKind
    visibility: Visibility = Visibility.PLATFORM
    status: CapabilityStatus = CapabilityStatus.DRAFT
    display_name: str = ""
    description: str = ""
    tags: list[str] = Field(default_factory=list)
    business_examples: list[str] = Field(default_factory=list)
    i18n: dict[str, CapabilityLocalizedText] = Field(default_factory=dict)
    input_schema: JsonObject
    output_schema: JsonObject
    config_schema: JsonObject = Field(
        default_factory=lambda: {
            "type": "object",
            "properties": {},
            "additionalProperties": True,
        }
    )
    customer_overridable_fields: list[str] = Field(default_factory=list)
    resource_slots: list[ResourceSlotSpec] = Field(default_factory=list)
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
    execution_profile: CapabilityExecutionProfile = Field(
        default_factory=CapabilityExecutionProfile
    )
    content_sha256: Sha256 | None = None

    @model_validator(mode="after")
    def validate_side_effect_policy(self) -> BuiltinCapabilityDefinition:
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
        slot_names = [slot.name for slot in self.resource_slots]
        if len(slot_names) != len(set(slot_names)):
            raise ValueError("resource slot names must be unique")
        for pointer in self.customer_overridable_fields:
            if not pointer.startswith("/") or ".." in pointer:
                raise ValueError("customer overridable fields must be JSON pointers")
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
