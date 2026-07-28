from __future__ import annotations

import base64
from io import BytesIO

import pytest
from builtin_capabilities.files import (
    bind_artifact,
    extract_document_text,
    inspect_artifact,
    inspect_file,
)
from pypdf import PdfWriter
from pypdf.generic import DictionaryObject, NameObject, StreamObject


@pytest.mark.asyncio
async def test_text_document_is_inspected_and_extracted() -> None:
    state = {
        "message": "评估风险",
        "artifact_payload": {
            "filename": "record.txt",
            "content_type": "text/plain",
            "content_base64": base64.b64encode("患者使用地舒单抗。".encode()).decode(),
        },
    }
    state = await inspect_file(state)
    state = await extract_document_text(state)
    assert state["file_profile"]["detected_content_type"] == "text/plain"
    assert "地舒单抗" in state["document_content"]["text"]


@pytest.mark.asyncio
async def test_shared_artifact_chain_normalizes_paper_source() -> None:
    state = await bind_artifact(
        {
            "paper_source": {
                "artifact_id": "uploaded-paper-1",
                "filename": "paper.md",
                "content_type": "text/markdown",
                "text": "# Paper\n\nTraceable generic capabilities.",
            }
        }
    )
    state = await inspect_artifact(state)
    state = await extract_document_text(state)

    assert state["artifact_ref"]["artifact_id"] == "uploaded-paper-1"
    assert state["artifact_profile"]["extension"] == ".md"
    assert "generic capabilities" in state["document_content"]["text"]
    assert state["document_content"]["pages"] == [
        {"page_number": 1, "text": "# Paper\n\nTraceable generic capabilities."}
    ]
    assert state["document_content"]["content_sha256"] == state["artifact_ref"]["sha256"]


@pytest.mark.asyncio
async def test_unsupported_extension_is_rejected() -> None:
    with pytest.raises(ValueError, match="unsupported"):
        await inspect_file(
            {
                "artifact_payload": {
                    "filename": "record.exe",
                    "content_base64": base64.b64encode(b"MZ").decode(),
                }
            }
        )


@pytest.mark.asyncio
async def test_text_pdf_is_extracted_without_ocr() -> None:
    content = _pdf_with_text("Patient uses denosumab for cancer treatment.")
    state = await inspect_file(
        {
            "artifact_payload": {
                "filename": "record.pdf",
                "content_type": "application/pdf",
                "content_base64": base64.b64encode(content).decode(),
            }
        }
    )
    state = await extract_document_text(state)
    assert state["file_profile"]["detected_content_type"] == "application/pdf"
    assert "denosumab" in state["document_content"]["text"]
    assert state["document_content"]["degraded"] is False


@pytest.mark.asyncio
async def test_scanned_pdf_returns_explicit_degradation() -> None:
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    output = BytesIO()
    writer.write(output)
    state = await extract_document_text(
        {
            "artifact_payload": {
                "filename": "scan.pdf",
                "content_type": "application/pdf",
                "content_base64": base64.b64encode(output.getvalue()).decode(),
            }
        }
    )
    assert state["document_content"]["degraded"] is True
    assert "OCR" in state["document_content"]["warnings"][0]


def _pdf_with_text(text: str) -> bytes:
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    font_ref = writer._add_object(font)  # type: ignore[attr-defined]
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})}
    )
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = StreamObject()
    stream.set_data(f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1"))
    page[NameObject("/Contents")] = writer._add_object(stream)  # type: ignore[attr-defined]
    output = BytesIO()
    writer.write(output)
    return output.getvalue()
