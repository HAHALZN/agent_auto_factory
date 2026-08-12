"""Provider contracts shared by authoring, compilation and runtime.

Capabilities describe a reusable business operation.  Providers describe the
*one* automated way a published capability is executed; human work is kept out
of the catalog and is represented in an execution plan instead.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import Field, model_validator

from agent_contracts.base import JsonObject, StrictModel
from agent_contracts.common import RetryPolicy, VersionedResourceRef


class ProviderKind(StrEnum):
    FUNCTION = "function"
    HTTP = "http"
    MODEL = "model"
    AGENT = "agent"
    HUMAN = "human"


class ProviderBudget(StrictModel):
    timeout_seconds: int = Field(default=120, gt=0, le=3600)
    max_attempts: int = Field(default=1, ge=1, le=10)
    max_cost: float | None = Field(default=None, ge=0)


class _AutomatedProviderBase(StrictModel):
    kind: ProviderKind
    executor_ref: VersionedResourceRef
    budget: ProviderBudget = Field(default_factory=ProviderBudget)


class FunctionProviderSpec(_AutomatedProviderBase):
    kind: Literal[ProviderKind.FUNCTION] = ProviderKind.FUNCTION
    binding_ref: str = Field(pattern=r"^[a-zA-Z_][a-zA-Z0-9_.:-]*$")
    idempotency: Literal["none", "keyed", "inherent"] = "none"
    resource_limits: JsonObject = Field(default_factory=dict)


class HttpProviderSpec(_AutomatedProviderBase):
    kind: Literal[ProviderKind.HTTP] = ProviderKind.HTTP
    endpoint_ref: VersionedResourceRef
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"] = "POST"
    path_template: str = "/"
    max_request_bytes: int = Field(default=1_048_576, gt=0)
    max_response_bytes: int = Field(default=5_242_880, gt=0)
    retry: RetryPolicy = Field(default_factory=RetryPolicy)
    follow_redirects: bool = False
    response_selector: str | None = None


class ModelProviderSpec(_AutomatedProviderBase):
    kind: Literal[ProviderKind.MODEL] = ProviderKind.MODEL
    prompt_ref: VersionedResourceRef
    model_slot: str = Field(min_length=1)
    structured_output: bool = True
    max_model_calls: int = Field(default=1, ge=1, le=100)
    max_fan_out: int = Field(default=1, ge=1, le=1000)


class AgentProviderSpec(_AutomatedProviderBase):
    kind: Literal[ProviderKind.AGENT] = ProviderKind.AGENT
    prompt_ref: VersionedResourceRef
    model_slot: str = Field(min_length=1)
    allowed_capabilities: list[VersionedResourceRef] = Field(min_length=2, max_length=100)
    max_steps: int = Field(default=8, ge=1, le=100)
    max_tool_calls: int = Field(default=8, ge=0, le=100)

    @model_validator(mode="after")
    def no_nested_agents(self) -> AgentProviderSpec:
        # The resolver may only offer catalog capabilities, never another agent
        # provider.  This marker makes that invariant explicit in snapshots.
        if any(ref.id.startswith("agent.") for ref in self.allowed_capabilities):
            raise ValueError("agent providers cannot declare agent capabilities as tools")
        return self


AutomatedProviderSpec = Annotated[
    FunctionProviderSpec | HttpProviderSpec | ModelProviderSpec | AgentProviderSpec,
    Field(discriminator="kind"),
]


class HumanProviderSpec(StrictModel):
    kind: Literal[ProviderKind.HUMAN] = ProviderKind.HUMAN
    template_ref: VersionedResourceRef


class ProviderExecutionRequest(StrictModel):
    provider: AutomatedProviderSpec
    capability_ref: VersionedResourceRef
    input: JsonObject
    workspace_id: str
    run_id: str
    invocation_id: str


class ProviderExecutionResult(StrictModel):
    status: Literal["SUCCEEDED", "FAILED", "DELEGATION_REQUIRED"]
    output: JsonObject = Field(default_factory=dict)
    error: str | None = None
    metrics: JsonObject = Field(default_factory=dict)
    delegation_request: JsonObject | None = None
