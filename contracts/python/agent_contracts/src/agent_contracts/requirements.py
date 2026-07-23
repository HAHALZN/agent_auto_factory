from __future__ import annotations

from typing import Any

from pydantic import Field

from agent_contracts.base import JsonObject, StrictModel
from agent_contracts.enums import DataSensitivity


class BudgetSpec(StrictModel):
    max_cost_usd_per_run: float | None = Field(default=None, ge=0)
    max_latency_seconds: float | None = Field(default=None, gt=0)


class AcceptanceCriterion(StrictModel):
    id: str = Field(min_length=1)
    description: str = Field(min_length=1)
    required: bool = True
    evaluator: str | None = None


class ExternalIntegration(StrictModel):
    id: str = Field(min_length=1)
    purpose: str = Field(min_length=1)
    permissions: list[str] = Field(default_factory=list)
    has_side_effects: bool = False


class RequirementSpec(StrictModel):
    business_goal: str = Field(min_length=1)
    audience_roles: list[str] = Field(min_length=1)
    input_schema: JsonObject
    output_schema: JsonObject
    business_rules: list[str] = Field(default_factory=list)
    external_integrations: list[ExternalIntegration] = Field(default_factory=list)
    data_sensitivity: DataSensitivity = DataSensitivity.INTERNAL
    approval_requirements: list[str] = Field(default_factory=list)
    budget: BudgetSpec = Field(default_factory=BudgetSpec)
    acceptance_criteria: list[AcceptanceCriterion] = Field(default_factory=list)
    confirmed_information: JsonObject = Field(default_factory=dict)
    inferred_information: JsonObject = Field(default_factory=dict)
    unresolved_questions: list[str] = Field(default_factory=list)
    blocking_questions: list[str] = Field(default_factory=list)
    missing_integrations: list[str] = Field(default_factory=list)

    @property
    def can_confirm(self) -> bool:
        return not self.blocking_questions and not self.missing_integrations


class RequirementVersion(StrictModel):
    requirement_id: str
    version: int = Field(ge=1)
    spec: RequirementSpec
    created_by: str
    change_summary: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)
