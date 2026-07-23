import pytest
from fastapi import HTTPException
from runtime_api.main import _safe_filename
from runtime_api.repository import sanitize_event_payload


def test_event_payload_redacts_sensitive_content_recursively() -> None:
    payload = sanitize_event_payload(
        {
            "node_id": "risk_score",
            "input": {"message": "private medical record"},
            "nested": {"prompt": "hidden", "count": 2},
        }
    )
    assert payload == {
        "node_id": "risk_score",
        "input": "[REDACTED]",
        "nested": {"prompt": "[REDACTED]", "count": 2},
    }


@pytest.mark.parametrize(
    "filename",
    ["../record.pdf", "folder/record.pdf", "folder\\record.pdf", "bad\x00name.pdf"],
)
def test_artifact_filename_rejects_paths_and_control_bytes(filename: str) -> None:
    with pytest.raises(HTTPException) as captured:
        _safe_filename(filename)
    assert captured.value.status_code == 400
