from __future__ import annotations

import base64
import hashlib
import io
import json
from pathlib import PurePath
from typing import Any

from agent_contracts.base import JsonObject
from docx import Document
from pypdf import PdfReader

from builtin_capabilities.bindings import capability_binding

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md", ".json"}


@capability_binding("file.inspect")
async def inspect_file(state: JsonObject) -> JsonObject:
    payload = _payload(state)
    filename = str(payload["filename"])
    extension = PurePath(filename).suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"unsupported document extension: {extension or '(none)'}")
    content = _decode(payload)
    detected = _detect_content_type(content, extension)
    claimed = str(payload.get("content_type") or "application/octet-stream")
    return {
        **state,
        "file_profile": {
            "filename": filename,
            "extension": extension,
            "claimed_content_type": claimed,
            "detected_content_type": detected,
            "size_bytes": len(content),
            "supported": True,
        },
    }


@capability_binding("artifact.bind")
async def bind_artifact(state: JsonObject) -> JsonObject:
    """Create a stable, execution-scoped ArtifactRef from an uploaded payload."""
    payload = _payload(state)
    content = _decode(payload)
    filename = str(payload["filename"])
    return {
        **state,
        "artifact_payload": payload,
        "artifact_ref": {
            "artifact_id": str(payload.get("artifact_id") or ""),
            "filename": filename,
            "content_type": str(payload.get("content_type") or "application/octet-stream"),
            "size_bytes": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
        },
    }


@capability_binding("artifact.inspect")
async def inspect_artifact(state: JsonObject) -> JsonObject:
    inspected = await inspect_file(state)
    return {**state, "artifact_profile": inspected["file_profile"]}


@capability_binding("document.extract")
@capability_binding("document.text-extract")
async def extract_document_text(state: JsonObject) -> JsonObject:
    payload = _payload(state)
    filename = str(payload["filename"])
    extension = PurePath(filename).suffix.lower()
    content = _decode(payload)
    warnings: list[str] = []
    tables: list[dict[str, Any]] = []
    pages: list[dict[str, Any]] = []
    if extension in {".txt", ".md"}:
        text = content.decode("utf-8-sig")
        pages = [{"page_number": 1, "text": text}]
        method = "utf8_text"
    elif extension == ".json":
        parsed = json.loads(content.decode("utf-8-sig"))
        text = json.dumps(parsed, ensure_ascii=False, indent=2)
        pages = [{"page_number": 1, "text": text}]
        method = "json"
    elif extension == ".docx":
        if not content.startswith(b"PK"):
            raise ValueError("invalid DOCX container")
        try:
            document = Document(io.BytesIO(content))
        except Exception as exc:
            raise ValueError("DOCX document cannot be parsed") from exc
        blocks = [paragraph.text for paragraph in document.paragraphs if paragraph.text]
        for index, table in enumerate(document.tables, start=1):
            rows = [[cell.text for cell in row.cells] for row in table.rows]
            tables.append(
                {
                    "title": f"Table {index}",
                    "rows": rows,
                }
            )
            blocks.append("\n".join(" | ".join(row) for row in rows))
        text = "\n\n".join(blocks)
        pages = [{"page_number": 1, "text": text}]
        method = "python-docx"
    elif extension == ".pdf":
        if not content.startswith(b"%PDF-"):
            raise ValueError("invalid PDF signature")
        try:
            reader = PdfReader(io.BytesIO(content))
        except Exception as exc:
            raise ValueError("PDF document cannot be parsed") from exc
        pages = [
            {"page_number": index, "text": page.extract_text() or ""}
            for index, page in enumerate(reader.pages, start=1)
        ]
        text = "\n".join(str(page["text"]) for page in pages).strip()
        method = "pypdf"
        if not text:
            warnings.append("PDF 未提取到文本，可能为扫描文档；v1 不提供 OCR。")
    else:
        raise ValueError(f"unsupported document extension: {extension}")
    artifact_ref = state.get("artifact_ref")
    document_content = {
        "artifact_id": (
            str(artifact_ref.get("artifact_id") or "")
            if isinstance(artifact_ref, dict)
            else str(payload.get("artifact_id") or "")
        ),
        "filename": filename,
        "content_type": str(payload.get("content_type") or "application/octet-stream"),
        "content_sha256": hashlib.sha256(content).hexdigest(),
        "size_bytes": len(content),
        "text": text,
        "pages": pages,
        "tables": tables[:8],
        "warnings": warnings,
        "extraction_method": method,
        "degraded": bool(warnings),
    }
    return {
        **state,
        "document_content": document_content,
    }


def _payload(state: JsonObject) -> JsonObject:
    payload = state.get("artifact_payload", state.get("paper_source"))
    if not isinstance(payload, dict):
        raise ValueError("artifact_payload or paper_source must be an object")
    if not payload.get("filename"):
        raise ValueError("artifact payload requires filename")
    if payload.get("content_base64"):
        return payload
    text = payload.get("text")
    if not isinstance(text, str):
        raise ValueError("artifact payload requires content_base64 or text")
    return {
        **payload,
        "content_base64": base64.b64encode(text.encode("utf-8")).decode("ascii"),
    }


def _decode(payload: JsonObject) -> bytes:
    try:
        return base64.b64decode(str(payload["content_base64"]), validate=True)
    except (ValueError, TypeError) as exc:
        raise ValueError("artifact content is not valid base64") from exc


def _detect_content_type(content: bytes, extension: str) -> str:
    if content.startswith(b"%PDF-"):
        return "application/pdf"
    if content.startswith(b"PK\x03\x04") and extension == ".docx":
        return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    if extension == ".json":
        return "application/json"
    return "text/markdown" if extension == ".md" else "text/plain"
