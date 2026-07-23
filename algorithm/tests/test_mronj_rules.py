from __future__ import annotations

import json
from pathlib import Path

import pytest
from agent_contracts.mronj import MRONJPatientProfile
from builtin_capabilities.executors import extract_profile
from builtin_capabilities.mronj.pipeline import run_text_consultation
from builtin_capabilities.mronj.rules import (
    build_patient_profile,
    classify_medications,
    match_drug_entry,
    score_risk,
    validate_profile,
)


def test_reference_aliases_and_text_extraction() -> None:
    assert match_drug_entry("bevacizumab")["drug_class"] == "抗血管生成靶向药"
    profile = build_patient_profile(
        message="患者乳腺癌术后使用地舒单抗和唑来膦酸超过1年",
        raw_profile={"cancer_type": "乳腺癌"},
    )
    names = {item.name for item in profile.medications}
    assert {"地舒单抗", "唑来膦酸"}.issubset(names)


def test_validation_reports_reference_missing_fields() -> None:
    validation = validate_profile(MRONJPatientProfile())
    assert "原发肿瘤类型" in validation.missing_fields
    assert validation.confidence == "low"


def test_structured_medications_are_classified() -> None:
    profile = MRONJPatientProfile.model_validate(
        {"medications": [{"name": "舒尼替尼", "duration_months": 10}]}
    )
    classified = classify_medications(profile)
    assert classified[0].risk_level == "high"
    assert classified[0].drug_class == "抗血管生成靶向药"


def test_golden_rule_cases() -> None:
    fixture_path = (
        Path(__file__).parents[2] / "tests" / "fixtures" / "mronj" / "golden-cases.v1.json"
    )
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    for case in fixture["cases"]:
        assessment = score_risk(MRONJPatientProfile.model_validate(case["profile"]))
        assert assessment.overall_risk_level in case["expected_levels"], case["id"]
        medication_names = {item.matched_name for item in assessment.classified_medications}
        assert set(case["must_have_medications"]).issubset(medication_names), case["id"]
        assert bool(assessment.clinical_flags) is case["must_have_flags"], case["id"]


def test_no_model_pipeline_is_explicitly_degraded() -> None:
    result = run_text_consultation(
        message="患者肺癌，正在使用贝伐珠单抗，计划拔牙，请评估 MRONJ 风险。"
    )
    assert result.degraded is True
    assert result.generation_mode == "rules_fallback"
    assert result.risk_assessment.overall_risk_level in {"high", "very_high"}
    assert result.consultation.oncology_questions
    assert result.risk_assessment.disclaimer


@pytest.mark.asyncio
async def test_record_profile_override_is_used_with_extracted_text() -> None:
    state = await extract_profile(
        {
            "message": "请评估风险。",
            "patient_profile_override": {
                "age": 68,
                "cancer_type": "乳腺癌",
                "medications": [{"name": "地舒单抗", "duration_months": 24}],
                "dental_history": {
                    "recent_extraction": True,
                    "periodontal_disease": True,
                },
            },
            "extracted_content": {"text": "病历正文"},
        }
    )

    profile = MRONJPatientProfile.model_validate(state["patient_profile"])
    assert profile.age == 68
    assert profile.cancer_type == "乳腺癌"
    assert profile.medications[0].name == "地舒单抗"
    assert profile.dental_history.recent_extraction is True
    assert profile.source == "medical_record"
