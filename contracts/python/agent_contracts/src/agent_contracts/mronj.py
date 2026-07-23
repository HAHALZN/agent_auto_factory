from __future__ import annotations

from typing import Literal

from pydantic import Field

from agent_contracts.base import JsonObject, StrictModel
from agent_contracts.common import ArtifactRef

RiskLevel = Literal["low", "moderate", "high", "very_high", "unknown"]


class MedicationRecord(StrictModel):
    name: str = ""
    generic_name: str = ""
    drug_class: str = ""
    duration_months: float | None = Field(default=None, ge=0)
    dose: str = ""
    route: str = ""
    is_active: bool | None = None


class DentalHistory(StrictModel):
    recent_extraction: bool = False
    dental_implant: bool = False
    periodontal_disease: bool = False
    radiation_therapy: bool = False
    bisphosphonate_use: bool = False
    steroid_use: bool = False
    diabetes: bool = False
    smoking: bool = False


class MRONJPatientProfile(StrictModel):
    age: int | None = Field(default=None, ge=0, le=130)
    sex: str = ""
    cancer_type: str = ""
    cancer_stage: str = ""
    medications: list[MedicationRecord] = Field(default_factory=list)
    dental_history: DentalHistory = Field(default_factory=DentalHistory)
    oral_symptoms: list[str] = Field(default_factory=list)
    raw_text: str = ""
    source: str = "structured"


class MRONJTextInput(StrictModel):
    message: str = Field(min_length=1)
    patient_profile: MRONJPatientProfile | None = None
    locale: str = "zh-CN"


class MRONJRecordInput(StrictModel):
    artifact_ref: ArtifactRef
    message: str = "请根据这份病历评估 MRONJ 风险并给出会诊建议。"
    patient_profile_override: MRONJPatientProfile | None = None
    locale: str = "zh-CN"


class ProfileValidation(StrictModel):
    missing_fields: list[str] = Field(default_factory=list)
    confidence: Literal["low", "medium", "high"]
    is_actionable: bool
    summary: str


class ClassifiedMedication(MedicationRecord):
    matched_name: str
    risk_level: RiskLevel
    risk_notes: str


class DrugRisk(StrictModel):
    max_level: RiskLevel
    score: int = Field(ge=0)
    summary: str


class OralRiskFactor(StrictModel):
    key: str
    label: str


class RiskAssessment(StrictModel):
    overall_risk_level: RiskLevel
    risk_score: int = Field(ge=0)
    classified_medications: list[ClassifiedMedication] = Field(default_factory=list)
    drug_risk: DrugRisk
    oral_risk_factors: list[OralRiskFactor] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    clinical_flags: list[str] = Field(default_factory=list)
    disclaimer: str
    ruleset_version: str


class ConsultationAdvice(StrictModel):
    summary: str
    risk_interpretation: str = ""
    oral_management: list[str] = Field(default_factory=list)
    oncology_questions: list[str] = Field(default_factory=list)
    referral_recommendation: str = ""
    patient_education: list[str] = Field(default_factory=list)
    confidence_notes: str = ""


class RecordSource(StrictModel):
    artifact_id: str
    filename: str
    content_type: str
    sha256: str
    extraction_method: str


class MRONJProvenance(StrictModel):
    manifest_sha256: str
    solution_version: str
    ruleset_version: str
    prompt_versions: list[str] = Field(default_factory=list)
    model_profile: str | None = None
    metadata: JsonObject = Field(default_factory=dict)


class MRONJResult(StrictModel):
    schema_version: Literal["mronj.result.v1"] = "mronj.result.v1"
    patient_profile: MRONJPatientProfile
    profile_validation: ProfileValidation
    risk_assessment: RiskAssessment
    consultation: ConsultationAdvice
    record_source: RecordSource | None = None
    degraded: bool
    generation_mode: Literal["model", "rules_fallback"]
    warnings: list[str] = Field(default_factory=list)
    provenance: MRONJProvenance
