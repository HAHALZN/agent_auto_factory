from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, cast

from agent_contracts.mronj import (
    ClassifiedMedication,
    DrugRisk,
    MedicationRecord,
    MRONJPatientProfile,
    OralRiskFactor,
    ProfileValidation,
    RiskAssessment,
    RiskLevel,
)

_RISK_RANK = {"unknown": -1, "low": 0, "moderate": 1, "high": 2, "very_high": 3}
_CATALOG_PATH = (
    Path(__file__).resolve().parents[4]
    / "solutions"
    / "mronj"
    / "knowledge"
    / "drug-risk-catalog.v1.json"
)


@lru_cache(maxsize=1)
def load_catalog() -> dict[str, Any]:
    with _CATALOG_PATH.open(encoding="utf-8") as handle:
        catalog = cast(dict[str, Any], json.load(handle))
    if catalog.get("schema_version") != "mronj.drug-risk-catalog.v1":
        raise ValueError("unsupported MRONJ risk catalog schema")
    return catalog


def build_patient_profile(
    *, message: str, raw_profile: MRONJPatientProfile | dict[str, Any] | None = None
) -> MRONJPatientProfile:
    profile = (
        raw_profile
        if isinstance(raw_profile, MRONJPatientProfile)
        else MRONJPatientProfile.model_validate(raw_profile or {})
    )
    if not profile.medications and message.strip():
        medications = extract_medications_from_text(message)
        if medications:
            profile = profile.model_copy(
                update={
                    "medications": medications,
                    "source": "structured+text_extraction" if raw_profile else "text_extraction",
                }
            )
    if not profile.raw_text:
        profile = profile.model_copy(update={"raw_text": message.strip()})
    return profile


def extract_medications_from_text(text: str) -> list[MedicationRecord]:
    lowered = text.lower()
    medications: list[MedicationRecord] = []
    seen: set[str] = set()
    for alias in load_catalog()["text_extraction_aliases"]:
        key = _normalize_drug_name(alias)
        if key in seen or (alias.lower() not in lowered and alias not in text):
            continue
        seen.add(key)
        entry = match_drug_entry(alias)
        medications.append(
            MedicationRecord(
                name=alias,
                drug_class=str(entry.get("drug_class", "")) if entry else "",
                is_active=True,
            )
        )
    return medications


def match_drug_entry(name: str) -> dict[str, Any] | None:
    normalized = _normalize_drug_name(name)
    if not normalized:
        return None
    for entry in load_catalog()["drug_entries"]:
        for alias in entry["aliases"]:
            candidate = _normalize_drug_name(alias)
            if candidate and (candidate in normalized or normalized in candidate):
                return dict(entry)
    return None


def classify_medications(profile: MRONJPatientProfile) -> list[ClassifiedMedication]:
    classified: list[ClassifiedMedication] = []
    for medication in profile.medications:
        name = medication.name or medication.generic_name
        if not name:
            continue
        entry = match_drug_entry(name)
        values = medication.model_dump()
        values["drug_class"] = str(entry["drug_class"]) if entry else "未识别"
        classified.append(
            ClassifiedMedication(
                **values,
                matched_name=name,
                risk_level=str(entry["risk_level"]) if entry else "low",
                risk_notes=(
                    str(entry["notes"])
                    if entry
                    else "未在内置药物库中命中，建议人工核对药品通用名。"
                ),
            )
        )
    return classified


def validate_profile(profile: MRONJPatientProfile) -> ProfileValidation:
    missing: list[str] = []
    if not profile.cancer_type:
        missing.append("原发肿瘤类型")
    if not profile.medications:
        missing.append("抗肿瘤药物名称")
    elif not any(item.duration_months is not None for item in profile.medications):
        missing.append("药物累计使用时长")
    if not any(profile.dental_history.model_dump().values()):
        missing.append("口腔操作史")
    if not profile.oral_symptoms:
        missing.append("当前口腔症状")
    confidence = "high" if not missing else "medium" if len(missing) <= 2 else "low"
    return ProfileValidation(
        missing_fields=missing,
        confidence=confidence,
        is_actionable=len(missing) < 4,
        summary=(
            "患者画像信息较完整，可进入风险评分。"
            if confidence == "high"
            else f"画像信息不完整，缺失：{', '.join(missing)}。"
        ),
    )


def score_risk(profile: MRONJPatientProfile) -> RiskAssessment:
    catalog = load_catalog()
    classified = classify_medications(profile)
    drug_risk = _aggregate_drug_risk(classified)
    oral_factors, oral_score = _collect_oral_factors(profile)
    total_score = (
        drug_risk.score
        + oral_score
        + _duration_risk_bonus(classified)
        + _symptom_risk_bonus(profile.oral_symptoms)
    )
    overall = _score_to_level(total_score, drug_risk.max_level)
    return RiskAssessment(
        overall_risk_level=overall,
        risk_score=total_score,
        classified_medications=classified,
        drug_risk=drug_risk,
        oral_risk_factors=oral_factors,
        missing_information=_missing_information(profile, classified),
        clinical_flags=_clinical_flags(profile, classified, overall),
        disclaimer=(
            "本评估为辅助决策工具，不能替代临床诊断；"
            "肿瘤用药方案、剂量与疗程需由肿瘤专科确认。"
        ),
        ruleset_version=str(catalog["ruleset_version"]),
    )


def _aggregate_drug_risk(medications: list[ClassifiedMedication]) -> DrugRisk:
    if not medications:
        return DrugRisk(
            max_level="unknown",
            score=0,
            summary="未识别到明确的抗肿瘤高风险用药。",
        )
    max_level: RiskLevel = "low"
    score = 0
    for medication in medications:
        score += _RISK_RANK[medication.risk_level] * 2
        if _RISK_RANK[medication.risk_level] > _RISK_RANK[max_level]:
            max_level = medication.risk_level
    names = ", ".join(item.matched_name for item in medications)
    return DrugRisk(
        max_level=max_level,
        score=score,
        summary=f"识别到 {len(medications)} 种相关用药，最高药物风险等级为 {max_level}：{names}。",
    )


def _collect_oral_factors(profile: MRONJPatientProfile) -> tuple[list[OralRiskFactor], int]:
    values = profile.dental_history.model_dump()
    factors: list[OralRiskFactor] = []
    score = 0
    for key, policy in load_catalog()["oral_risk_factors"].items():
        if values.get(key):
            factors.append(OralRiskFactor(key=key, label=str(policy["label"])))
            score += int(policy["weight"])
    return factors, score


def _duration_risk_bonus(medications: list[ClassifiedMedication]) -> int:
    bonus = 0
    for medication in medications:
        months = medication.duration_months
        if months is None:
            continue
        if months >= 24:
            bonus += 3
        elif months >= 12:
            bonus += 2
        elif months >= 6:
            bonus += 1
    return bonus


def _symptom_risk_bonus(symptoms: list[str]) -> int:
    text = " ".join(symptoms)
    hits = sum(1 for keyword in load_catalog()["symptom_keywords"] if keyword in text)
    return min(hits * 2, 6)


def _score_to_level(score: int, drug_level: RiskLevel) -> RiskLevel:
    if drug_level == "very_high" and score >= 6:
        return "very_high"
    if score >= 10 or drug_level == "very_high":
        return "very_high"
    if score >= 6 or drug_level == "high":
        return "high"
    if score >= 3 or drug_level == "moderate":
        return "moderate"
    if drug_level == "unknown" and score == 0:
        return "unknown"
    return "low"


def _missing_information(
    profile: MRONJPatientProfile, medications: list[ClassifiedMedication]
) -> list[str]:
    missing: list[str] = []
    if not profile.cancer_type:
        missing.append("原发肿瘤类型")
    if not medications:
        missing.append("具体抗肿瘤药物名称与通用名")
    if not any(item.duration_months is not None for item in medications):
        missing.append("抗肿瘤药物累计使用时长")
    if not any(profile.dental_history.model_dump().values()):
        missing.append("口腔操作史（拔牙/种植/牙周炎等）")
    if not profile.oral_symptoms:
        missing.append("当前口腔症状描述")
    return missing


def _clinical_flags(
    profile: MRONJPatientProfile,
    medications: list[ClassifiedMedication],
    overall: RiskLevel,
) -> list[str]:
    flags: list[str] = []
    if overall in {"high", "very_high"} and profile.dental_history.recent_extraction:
        flags.append("高危用药背景下近期拔牙/颌骨手术，需重点排除活动性 MRONJ。")
    if overall in {"high", "very_high"} and not profile.cancer_type:
        flags.append("药物风险较高但肿瘤诊疗信息不完整，建议发起肿瘤专科会诊。")
    if any(item.risk_level == "very_high" for item in medications):
        flags.append("存在双膦酸盐或地舒单抗等极高风险药物，口腔有创操作前需多学科评估。")
    symptom_text = " ".join(profile.oral_symptoms)
    if any(keyword in symptom_text for keyword in ("骨暴露", "坏死", "瘘管")):
        flags.append("已出现疑似 MRONJ 典型症状，建议尽快影像检查并联系肿瘤科确认用药方案。")
    return flags


def _normalize_drug_name(name: str) -> str:
    return re.sub(r"[\s\-_/]+", "", name.strip().lower())
