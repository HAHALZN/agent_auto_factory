from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import Field, model_validator

from agent_contracts.base import JsonObject, StrictModel
from agent_contracts.solutions import (
    CapabilityGap,
    CustomizationMode,
    GraphCommand,
    GraphEditProposal,
    ResourceDraft,
    ScopeExpansion,
)


class CustomizationRequestStatus(StrEnum):
    PENDING = "PENDING"
    ANALYZING = "ANALYZING"
    PROPOSAL_READY = "PROPOSAL_READY"
    APPLIED = "APPLIED"
    NEEDS_CAPABILITY = "NEEDS_CAPABILITY"
    NEEDS_RESOURCE = "NEEDS_RESOURCE"
    REJECTED = "REJECTED"


class CustomerCustomizationRequest(StrictModel):
    base_revision: int = Field(ge=1)
    instruction: str = Field(min_length=1, max_length=20_000)
    acceptance_criteria: list[str] = Field(default_factory=list, max_length=20)
    selected_block_ids: list[str] = Field(default_factory=list)
    selected_node_ids: list[str] = Field(default_factory=list)
    classifications: JsonObject = Field(default_factory=dict)
    business_terms: JsonObject = Field(default_factory=dict)
    scope_expansion_confirmed: bool = False


class CustomizationDecision(StrictModel):
    request_id: str
    mode: CustomizationMode
    rationale: str
    commands: list[GraphCommand] = Field(default_factory=list)
    affected_block_ids: list[str] = Field(default_factory=list)
    affected_nodes: list[str] = Field(default_factory=list)
    scope_expansion: ScopeExpansion | None = None
    resource_drafts: list[ResourceDraft] = Field(default_factory=list)
    capability_gap: CapabilityGap | None = None

    @model_validator(mode="after")
    def validate_mode_payload(self) -> CustomizationDecision:
        if self.mode is CustomizationMode.CAPABILITY_GAP and self.capability_gap is None:
            raise ValueError("CAPABILITY_GAP requires capability_gap")
        if self.mode is CustomizationMode.RESOURCE_VERSION and not self.resource_drafts:
            raise ValueError("RESOURCE_VERSION requires at least one resource draft")
        if self.mode is CustomizationMode.CONFIGURE and not self.commands:
            raise ValueError("CONFIGURE requires configuration commands")
        return self


class CustomizationRequestView(StrictModel):
    id: str
    build_id: str
    workspace_id: str
    status: CustomizationRequestStatus
    request: CustomerCustomizationRequest
    decision: CustomizationDecision | None = None
    proposal: GraphEditProposal | None = None
    proposal_id: str | None = None
    business_task_id: str | None = None
    retry_count: int = Field(default=0, ge=0)
    created_at: datetime
    updated_at: datetime


class ApproveResourceDraftRequest(StrictModel):
    action: Literal["approve", "reject"]
    comment: str = Field(default="", max_length=2000)


class ResourceDraftView(ResourceDraft):
    build_id: str
    approved_by: str | None = None
    approval_comment: str = ""
    created_at: datetime
    updated_at: datetime
