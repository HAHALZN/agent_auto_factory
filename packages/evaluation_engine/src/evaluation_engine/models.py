from __future__ import annotations

from enum import StrEnum

from agent_contracts.base import JsonObject, StrictModel
from pydantic import Field


class EvaluationKind(StrEnum):
    CONTRACT = "contract"
    SAFETY = "safety"
    BUSINESS_CORE = "business_core"
    BUSINESS = "business"
    DETERMINISTIC_REGRESSION = "deterministic_regression"
    COST = "cost"
    LATENCY = "latency"


class Severity(StrEnum):
    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class EvaluationCase(StrictModel):
    id: str
    kind: EvaluationKind
    input: JsonObject
    expected: JsonObject = Field(default_factory=dict)
    severity: Severity = Severity.MEDIUM
    required: bool = True


class EvaluationOutcome(StrictModel):
    case_id: str
    kind: EvaluationKind
    passed: bool
    severity: Severity
    message: str = ""
    actual: JsonObject = Field(default_factory=dict)
    metrics: dict[str, float] = Field(default_factory=dict)


class EvaluationGatePolicy(StrictModel):
    contract_pass_rate: float = Field(default=1.0, ge=0, le=1)
    safety_pass_rate: float = Field(default=1.0, ge=0, le=1)
    business_core_pass_rate: float = Field(default=1.0, ge=0, le=1)
    deterministic_regression_pass_rate: float = Field(default=1.0, ge=0, le=1)
    overall_pass_rate: float = Field(default=0.95, ge=0, le=1)
    block_severities: frozenset[Severity] = frozenset({Severity.HIGH, Severity.CRITICAL})


class EvaluationReport(StrictModel):
    schema_version: str = "evaluation.report.v1"
    passed: bool
    total_cases: int = Field(ge=0)
    passed_cases: int = Field(ge=0)
    pass_rate: float = Field(ge=0, le=1)
    category_pass_rates: dict[str, float]
    gate_failures: list[str] = Field(default_factory=list)
    outcomes: list[EvaluationOutcome]
    total_cost_usd: float = Field(default=0, ge=0)
    max_latency_seconds: float = Field(default=0, ge=0)
