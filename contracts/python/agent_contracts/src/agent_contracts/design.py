from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from agent_contracts.base import StrictModel
from agent_contracts.customization import (
    CustomerCustomizationRequest,
    CustomizationDecision,
)
from agent_contracts.enums import BusinessTaskType
from agent_contracts.requirements import RequirementSpec
from agent_contracts.solutions import (
    ExecutionPlan,
    GraphEditProposal,
    SolutionManifest,
)


class ClarificationQuestion(StrictModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    question: str = Field(min_length=1, max_length=1000)
    category: Literal[
        "input",
        "output",
        "business_rule",
        "approval",
        "failure",
        "integration",
        "assumption",
    ]
    blocking_level: Literal["draft", "test", "release"]
    suggested_answers: list[str] = Field(default_factory=list, max_length=5)


class RequirementReadinessReport(StrictModel):
    ready_for_draft: bool
    ready_for_test: bool
    ready_for_release: bool
    draft_gaps: list[str] = Field(default_factory=list)
    test_gaps: list[str] = Field(default_factory=list)
    release_gaps: list[str] = Field(default_factory=list)


class DesignMessageContext(StrictModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=20_000)


class DesignSolutionPayload(StrictModel):
    kind: Literal[BusinessTaskType.DESIGN_SOLUTION] = BusinessTaskType.DESIGN_SOLUTION
    requirement: RequirementSpec
    requirement_version: int = Field(ge=1)
    manifest: SolutionManifest | None = None
    manifest_revision: int = Field(default=0, ge=0)
    user_message: str = Field(min_length=1, max_length=20_000)
    selected_node_ids: list[str] = Field(default_factory=list)
    recent_messages: list[DesignMessageContext] = Field(default_factory=list, max_length=20)
    solution_version: str = Field(default="1.0.0", pattern=r"^\d+\.\d+\.\d+$")
    customization_request_id: str | None = None
    customization_request: CustomerCustomizationRequest | None = None


class DesignTurnResult(StrictModel):
    assistant_message: str = Field(min_length=1, max_length=20_000)
    requirement: RequirementSpec
    questions: list[ClarificationQuestion] = Field(default_factory=list, max_length=3)
    readiness: RequirementReadinessReport
    proposal: GraphEditProposal | None = None
    execution_plan: ExecutionPlan | None = None
    customization_decision: CustomizationDecision | None = None


class CreateDesignSessionRequest(StrictModel):
    message: str = Field(min_length=1, max_length=20_000)
    solution_version: str = Field(default="1.0.0", pattern=r"^\d+\.\d+\.\d+$")


class CreateDesignTurnRequest(StrictModel):
    message: str = Field(min_length=1, max_length=20_000)
    requirement_base_version: int = Field(ge=1)
    manifest_base_revision: int = Field(default=0, ge=0)
    selected_node_ids: list[str] = Field(default_factory=list)


class DesignMessageView(StrictModel):
    id: str
    workspace_id: str
    build_id: str
    sequence: int = Field(ge=1)
    role: Literal["user", "assistant"]
    content: str
    business_task_id: str | None = None
    requirement_version: int = Field(ge=1)
    manifest_revision: int = Field(ge=0)
    created_by: str
    created_at: datetime


class DesignSessionView(StrictModel):
    build_id: str
    requirement_id: str
    requirement_version: int = Field(ge=1)
    manifest_revision: int = Field(ge=0)
    build_status: str
    requirement_status: str
    business_task_id: str | None = None
    requirement: RequirementSpec
    manifest: SolutionManifest | None = None
    latest_readiness: RequirementReadinessReport | None = None
    latest_execution_plan: ExecutionPlan | None = None


class DesignTurnAccepted(StrictModel):
    build_id: str
    requirement_id: str
    business_task_id: str
    requirement_version: int = Field(ge=1)
    manifest_revision: int = Field(ge=0)
    status: str
