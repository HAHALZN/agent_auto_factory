from __future__ import annotations

from agent_contracts.mronj import (
    ConsultationAdvice,
    MRONJPatientProfile,
    MRONJProvenance,
    MRONJResult,
    RiskAssessment,
)

from builtin_capabilities.mronj.rules import (
    build_patient_profile,
    score_risk,
    validate_profile,
)


def run_text_consultation(
    *,
    message: str,
    patient_profile: MRONJPatientProfile | dict[str, object] | None = None,
    manifest_sha256: str = "0" * 64,
    solution_version: str = "1.0.0",
) -> MRONJResult:
    """Run the deterministic, no-model MRONJ compatibility path."""
    profile = build_patient_profile(message=message, raw_profile=patient_profile)
    validation = validate_profile(profile)
    assessment = score_risk(profile)
    advice = _fallback_advice(assessment)
    return MRONJResult(
        patient_profile=profile,
        profile_validation=validation,
        risk_assessment=assessment,
        consultation=advice,
        degraded=True,
        generation_mode="rules_fallback",
        warnings=["模型服务不可用或未配置，已使用确定性规则与固定建议模板。"],
        provenance=MRONJProvenance(
            manifest_sha256=manifest_sha256,
            solution_version=solution_version,
            ruleset_version=assessment.ruleset_version,
        ),
    )


def _fallback_advice(assessment: RiskAssessment) -> ConsultationAdvice:
    summaries = {
        "very_high": "当前评估为极高风险，建议谨慎进行有创口腔操作并尽快多学科会诊。",
        "high": "当前评估为高风险，需重点确认肿瘤用药方案与口腔操作史。",
        "moderate": "当前评估为中等风险，建议补充用药时长并评估口腔治疗时机。",
        "low": "当前评估为低风险，但仍需确认完整肿瘤用药信息。",
        "unknown": "当前信息不足以判断风险，请先补充肿瘤用药与口腔病史。",
    }
    missing = ", ".join(assessment.missing_information) or "无"
    return ConsultationAdvice(
        summary=summaries[assessment.overall_risk_level],
        risk_interpretation=assessment.drug_risk.summary,
        oral_management=[
            "完善口腔检查与影像资料（曲面断层/CBCT）。",
            "记录当前口腔症状、拔牙/种植史与牙周炎情况。",
        ],
        oncology_questions=[
            "患者当前及既往使用的抗肿瘤药物名称、剂量与疗程？",
            "是否使用双膦酸盐、地舒单抗或抗血管生成靶向药？",
            "肿瘤科是否计划调整用药或进行手术/放疗？",
        ],
        referral_recommendation="存在极高风险药物或疑似症状时，建议口腔科与肿瘤科联合会诊。",
        patient_education=[
            "主动提供完整的肿瘤专科用药清单。",
            "持续牙痛、创口不愈、骨暴露或瘘管时应尽快复诊。",
        ],
        confidence_notes=f"模型服务不可用，当前为规则引擎降级结果。缺失信息：{missing}。",
    )
