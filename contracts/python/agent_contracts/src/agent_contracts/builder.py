from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from agent_contracts.base import JsonObject, StrictModel
from agent_contracts.enums import BuildStatus, RequirementStatus, ReviewDecision
from agent_contracts.requirements import RequirementSpec
from agent_contracts.solutions import ManifestEditProposal, SolutionManifest


class CreateRequirementRequest(StrictModel):
    spec: RequirementSpec


class CreateRequirementVersionRequest(StrictModel):
    base_version: int = Field(ge=1)
    spec: RequirementSpec
    change_summary: str = Field(min_length=1, max_length=1000)


class RequirementView(StrictModel):
    id: str
    workspace_id: str
    status: RequirementStatus
    current_version: int
    spec: RequirementSpec
    created_by: str
    created_at: datetime
    updated_at: datetime


class CreateBuildRequest(StrictModel):
    requirement_id: str
    requirement_version: int = Field(ge=1)
    solution_version: str = "1.0.0"


class BuildView(StrictModel):
    id: str
    workspace_id: str
    requirement_id: str
    requirement_version: int
    status: BuildStatus
    current_manifest_revision: int | None
    business_task_id: str | None = None
    manifest: SolutionManifest | None = None
    created_at: datetime
    updated_at: datetime


class CreateEditProposalRequest(StrictModel):
    kind: Literal["natural_language", "graph_patch"]
    base_revision: int = Field(ge=1)
    instruction: str = ""
    patch: list[JsonObject] = Field(default_factory=list)


class EditProposalView(ManifestEditProposal):
    created_at: datetime


class ReviewDecisionRequest(StrictModel):
    decision: ReviewDecision
    comment: str = Field(default="", max_length=2000)
    clinical_signoff: bool = False


class ReviewView(StrictModel):
    id: str
    build_id: str
    manifest_revision: int
    status: str
    submitted_by: str
    decided_by: str | None = None
    decision_comment: str
    clinical_signoff: bool
    created_at: datetime
    decided_at: datetime | None = None
