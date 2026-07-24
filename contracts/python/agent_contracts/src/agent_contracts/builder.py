from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from agent_contracts.base import JsonObject, StrictModel
from agent_contracts.enums import BuildStatus, RequirementStatus, ReviewDecision
from agent_contracts.requirements import RequirementSpec
from agent_contracts.solutions import (
    GraphCommand,
    GraphLayout,
    ManifestEditProposal,
    SolutionManifest,
)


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
    layout: GraphLayout = Field(default_factory=GraphLayout)
    created_at: datetime
    updated_at: datetime


class CreateEditProposalRequest(StrictModel):
    kind: Literal["natural_language", "graph_commands", "graph_patch"]
    base_revision: int = Field(ge=0)
    instruction: str = ""
    selected_node_ids: list[str] = Field(default_factory=list)
    commands: list[GraphCommand] = Field(default_factory=list)
    patch: list[JsonObject] = Field(default_factory=list)

    @model_validator(mode="after")
    def edit_source_matches_kind(self) -> CreateEditProposalRequest:
        supplied = {
            "natural_language": bool(self.instruction),
            "graph_commands": bool(self.commands),
            "graph_patch": bool(self.patch),
        }
        if not supplied[self.kind] or sum(supplied.values()) != 1:
            raise ValueError("edit payload must match kind and provide exactly one source")
        return self


class EditProposalView(ManifestEditProposal):
    created_at: datetime


class SandboxRunRequest(StrictModel):
    entrypoint: str = "main"
    input: JsonObject = Field(default_factory=dict)
    artifact_refs: list[str] = Field(default_factory=list)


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
