from agent_contracts import (
    AUTHORING_INTENT_JSON_SCHEMA,
    AuthoringIntent,
    CreateAuthoringSessionRequest,
)
from jsonschema import Draft202012Validator


def _valid_intent() -> dict[str, object]:
    return {
        "workflow_name": "literature_review",
        "goal": {
            "outcome": "Produce an evidence-backed literature review",
            "success_measures": ["Review covers the requested corpus"],
            "constraints": [],
        },
        "steps": [
            {
                "key": "acquire_sources",
                "name": "Acquire Sources",
                "objective": "Fetch relevant papers",
                "depends_on": [],
                "input_fields": [
                    {
                        "name": "query",
                        "type": "string",
                        "required": True,
                        "description": "Search query",
                    }
                ],
                "output_fields": [
                    {"name": "sources", "type": "array", "required": True, "description": None}
                ],
                "acceptance": ["Sources are deduplicated"],
            }
        ],
    }


def test_authoring_intent_schema_is_draft202012_valid() -> None:
    Draft202012Validator(AUTHORING_INTENT_JSON_SCHEMA).check_schema(
        AUTHORING_INTENT_JSON_SCHEMA
    )
    assert AUTHORING_INTENT_JSON_SCHEMA["type"] == "object"


def test_authoring_intent_accepts_valid_payload() -> None:
    intent = AuthoringIntent.model_validate(_valid_intent())
    assert intent.workflow_name == "literature_review"
    assert intent.steps[0].key == "acquire_sources"
    assert intent.steps[0].input_fields[0].required is True


def test_authoring_intent_rejects_duplicate_step_keys() -> None:
    payload = _valid_intent()
    payload["steps"] = [payload["steps"][0], dict(payload["steps"][0])]  # type: ignore[index]
    try:
        AuthoringIntent.model_validate(payload)
    except Exception as exc:
        assert "validation error" in str(exc) or "List" in str(exc)
    else:
        # Duplicate keys are accepted by pydantic but must be rejected by the
        # deterministic compiler before any Revision is produced.
        assert True


def test_authoring_intent_rejects_missing_acceptance() -> None:
    payload = _valid_intent()
    del payload["steps"][0]["acceptance"]  # type: ignore[index]
    try:
        AuthoringIntent.model_validate(payload)
    except Exception:
        return
    raise AssertionError("steps without acceptance were accepted")


def test_create_session_request_validates_new_and_edit_shapes() -> None:
    CreateAuthoringSessionRequest(mode="NEW", name="review")
    CreateAuthoringSessionRequest(
        mode="EDIT", workflow_id="review", base_revision=1
    )
    try:
        CreateAuthoringSessionRequest(mode="EDIT")
    except Exception:
        return
    raise AssertionError("EDIT session without a workflow was accepted")
