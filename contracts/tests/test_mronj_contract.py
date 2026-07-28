from __future__ import annotations

import pytest
from agent_contracts.mronj import DentalHistory, MedicationRecord, MRONJPatientProfile
from pydantic import ValidationError


def test_mronj_profile_is_strict_and_normalized() -> None:
    profile = MRONJPatientProfile(
        age=62,
        cancer_type=" 乳腺癌 ",
        medications=[MedicationRecord(name=" 地舒单抗 ", duration_months=12)],
        dental_history=DentalHistory(recent_extraction=True),
        oral_symptoms=["拔牙创口不愈"],
    )
    assert profile.cancer_type == "乳腺癌"
    assert profile.medications[0].name == "地舒单抗"


def test_mronj_profile_rejects_unknown_medication_fields() -> None:
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        MRONJPatientProfile.model_validate(
            {"medications": [{"name": "地舒单抗", "invented": True}]}
        )
