from __future__ import annotations

import base64
import hashlib
import html
import io
import json
import re
from collections import defaultdict
from itertools import pairwise
from pathlib import PurePath
from typing import Any, Literal

from agent_contracts import (
    ChunkRelation,
    ChunkUnderstanding,
    EvidenceLink,
    ExtractionUnit,
    GeneratorInfo,
    KnowledgeStatement,
    LineageDag,
    PaperAnalysisConfig,
    PaperChunk,
    PaperDocumentIdentity,
    PaperQualityReport,
    PaperSection,
    RawContentUnit,
    SourceReference,
    StructuredPaperAnalysis,
    content_sha256,
)
from agent_contracts.base import JsonObject
from agent_contracts.paper import LineageEdge, LineageNode, PaperQualityIssue
from docx import Document
from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError as JsonSchemaValidationError
from model_gateway import ModelGateway, ModelGatewayError, ModelProfile
from pypdf import PdfReader

from builtin_capabilities.paper_resources import (
    PAPER_BLOCK_CLASSIFIER,
    PAPER_RELATION_CLASSIFIER,
    PAPER_SECTION_ANALYSIS,
    PAPER_SYNTHESIS,
    PaperModelResource,
)
from builtin_capabilities.runtime import (
    CapabilityExecutionContext,
    CapabilityExecutionResult,
)

HEADING_NAMES = {
    "abstract",
    "introduction",
    "background",
    "related work",
    "methods",
    "method",
    "methodology",
    "materials and methods",
    "results",
    "discussion",
    "conclusion",
    "conclusions",
    "limitations",
    "references",
}
WORD_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9_-]{2,}|[\u4e00-\u9fff]{2,}")
SENTENCE_PATTERN = re.compile(r"(?<=[.!?。！？])\s+|\n+")


async def paper_ingest(
    context: CapabilityExecutionContext,
    state: JsonObject,
) -> CapabilityExecutionResult:
    payload = _source_payload(state)
    filename = str(payload["filename"])
    content = _decode_payload(payload)
    extension = PurePath(filename).suffix.lower()
    if extension not in {".pdf", ".docx", ".txt", ".md"}:
        raise ValueError("paper ingest supports PDF, DOCX, TXT, and Markdown sources")
    pages = _extract_pages(content, extension)
    warnings: list[str] = []
    text = "\n".join(pages).strip()
    if not text:
        if extension != ".pdf":
            raise ValueError("paper source contains no extractable text")
        pages = ["[Scanned PDF page 1: no extractable text; OCR required]"]
        text = pages[0]
        warnings.append(
            "paper.ingest used scanned-pdf fallback because no extractable text was available"
        )
    digest = hashlib.sha256(content).hexdigest()
    artifact_id = str(payload.get("artifact_id") or f"source-{digest[:16]}")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    identity = PaperDocumentIdentity(
        document_id=f"paper-{digest[:20]}",
        title=lines[0][:500],
        authors=_infer_authors(lines[1:4]),
        doi=_infer_doi(text),
        publication_year=_infer_year(text),
        source_artifact_id=artifact_id,
        content_sha256=digest,
        language=str(_config(state).language),
    )
    units: list[RawContentUnit] = []
    ordinal = 0
    document_offset = 0
    for page_number, page in enumerate(pages, start=1):
        page_cursor = 0
        for paragraph in _paragraphs(page):
            kind = _classify_content_unit(paragraph)
            unit_id = _stable_id("unit", identity.document_id, str(ordinal), paragraph)
            local_offset = page.find(paragraph, page_cursor)
            if local_offset < 0:
                local_offset = page.find(paragraph)
            start_offset = (
                document_offset + local_offset if local_offset >= 0 else None
            )
            end_offset = (
                start_offset + len(paragraph) if start_offset is not None else None
            )
            if local_offset >= 0:
                page_cursor = local_offset + len(paragraph)
            source = SourceReference(
                id=f"source-{unit_id}",
                document_id=identity.document_id,
                content_unit_id=unit_id,
                page_number=page_number,
                quote=paragraph[:1000],
                start_offset=start_offset,
                end_offset=end_offset,
            )
            units.append(
                RawContentUnit(
                    id=unit_id,
                    document_id=identity.document_id,
                    kind=kind,
                    text=paragraph,
                    ordinal=ordinal,
                    page_number=page_number,
                    source=source,
                )
            )
            ordinal += 1
        document_offset += len(page) + 1
    artifact = await context.artifact_workspace.write_json(
        "01-ingest.json",
        {
            "identity": identity.model_dump(mode="json"),
            "raw_content_units": [unit.model_dump(mode="json") for unit in units],
        },
    )
    output = {
        **state,
        "paper_config": _config(state).model_dump(mode="json"),
        "paper_identity": identity.model_dump(mode="json"),
        "raw_content_units": [unit.model_dump(mode="json") for unit in units],
        "paper_warnings": _unique([*_paper_warnings(state), *warnings]),
    }
    return CapabilityExecutionResult(
        output=output,
        artifacts=[artifact],
        warnings=warnings,
        metrics={"paper.raw_units": float(len(units))},
    )


async def paper_structure_parse(
    context: CapabilityExecutionContext,
    state: JsonObject,
) -> CapabilityExecutionResult:
    identity = PaperDocumentIdentity.model_validate(state["paper_identity"])
    units = [RawContentUnit.model_validate(item) for item in _list(state, "raw_content_units")]
    config = _config(state)
    sections: list[PaperSection] = []
    section_units: dict[str, list[RawContentUnit]] = defaultdict(list)
    current_id = "section-root"
    current_title = "Document"
    current_ordinal = 0
    sections.append(
        PaperSection(
            id=current_id,
            document_id=identity.document_id,
            title=current_title,
            ordinal=current_ordinal,
        )
    )
    for unit in units:
        if unit.kind == "heading":
            current_ordinal += 1
            current_title = unit.text[:300]
            current_id = _stable_id(
                "section",
                identity.document_id,
                str(current_ordinal),
                current_title,
            )
            sections.append(
                PaperSection(
                    id=current_id,
                    document_id=identity.document_id,
                    title=current_title,
                    level=_heading_level(current_title),
                    ordinal=current_ordinal,
                    content_unit_ids=[unit.id],
                )
            )
            section_units[current_id].append(unit)
        else:
            section_units[current_id].append(unit)
    sections = [
        section.model_copy(
            update={
                "content_unit_ids": [unit.id for unit in section_units.get(section.id, [])]
                or section.content_unit_ids
            }
        )
        for section in sections
        if section_units.get(section.id) or section.id != "section-root"
    ]
    if not sections:
        sections = [
            PaperSection(
                id="section-root",
                document_id=identity.document_id,
                title="Document",
                ordinal=0,
                content_unit_ids=[unit.id for unit in units],
            )
        ]
        section_units["section-root"] = units

    chunk_size = {
        "compact": 1800,
        "standard": 1200,
        "deep": 700,
    }[config.depth.value]
    chunks: list[PaperChunk] = []
    for section in sections:
        content_units = section_units.get(section.id, [])
        current: list[RawContentUnit] = []
        length = 0
        ordinal = 0
        for unit in content_units:
            if unit.kind == "heading":
                continue
            if current and length + len(unit.text) > chunk_size:
                chunks.append(_make_chunk(identity.document_id, section.id, ordinal, current))
                ordinal += 1
                current = []
                length = 0
            current.append(unit)
            length += len(unit.text)
        if current:
            chunks.append(_make_chunk(identity.document_id, section.id, ordinal, current))
    if not chunks:
        raise ValueError("paper structure parsing produced no text chunks")
    artifact = await context.artifact_workspace.write_json(
        "02-structure.json",
        {
            "sections": [item.model_dump(mode="json") for item in sections],
            "chunks": [item.model_dump(mode="json") for item in chunks],
        },
    )
    warnings = [
        "paper.structure-parse used deterministic fallback because MinerU is unavailable"
    ]
    return CapabilityExecutionResult(
        output={
            **state,
            "paper_sections": [item.model_dump(mode="json") for item in sections],
            "paper_chunks": [item.model_dump(mode="json") for item in chunks],
            "paper_warnings": _unique([*_paper_warnings(state), *warnings]),
        },
        artifacts=[artifact],
        warnings=warnings,
        metrics={
            "paper.sections": float(len(sections)),
            "paper.chunks": float(len(chunks)),
        },
    )


async def paper_chunk_understand(
    context: CapabilityExecutionContext,
    state: JsonObject,
    *,
    gateway: ModelGateway | None = None,
    profile: ModelProfile | None = None,
) -> CapabilityExecutionResult:
    config = _config(state)
    chunks = [PaperChunk.model_validate(item) for item in _list(state, "paper_chunks")]
    outputs: list[ChunkUnderstanding] = []
    warnings: list[str] = []
    for chunk in chunks:
        fallback = _understand_fallback(chunk)
        value, generator = await _model_or_fallback(
            enabled=config.enable_block_llm,
            gateway=gateway,
            profile=profile,
            resource=PAPER_BLOCK_CLASSIFIER,
            payload={"goal": config.goal, "language": config.language, "chunk": chunk.text},
            fallback=fallback,
            confidence_threshold=config.confidence_threshold,
        )
        if generator.warnings:
            warnings.extend(generator.warnings)
        outputs.append(
            ChunkUnderstanding(
                chunk_id=chunk.id,
                summary=str(value["summary"]),
                concepts=[str(item) for item in value.get("concepts", [])],
                claims=[str(item) for item in value.get("claims", [])],
                methods=[str(item) for item in value.get("methods", [])],
                entities=[str(item) for item in value.get("entities", [])],
                confidence=float(value["confidence"]),
                generator=generator,
            )
        )
    artifact = await context.artifact_workspace.write_jsonl(
        "03-chunk-understanding.jsonl",
        [item.model_dump(mode="json") for item in outputs],
    )
    merged_warnings = _unique([*_paper_warnings(state), *warnings])
    return CapabilityExecutionResult(
        output={
            **state,
            "chunk_understandings": [item.model_dump(mode="json") for item in outputs],
            "paper_warnings": merged_warnings,
        },
        artifacts=[artifact],
        warnings=merged_warnings,
        metrics={"paper.understood_chunks": float(len(outputs))},
    )


async def paper_section_analyze(
    context: CapabilityExecutionContext,
    state: JsonObject,
    *,
    gateway: ModelGateway | None = None,
    profile: ModelProfile | None = None,
) -> CapabilityExecutionResult:
    config = _config(state)
    sections = [PaperSection.model_validate(item) for item in _list(state, "paper_sections")]
    chunks = [PaperChunk.model_validate(item) for item in _list(state, "paper_chunks")]
    understandings = {
        item.chunk_id: item
        for item in (
            ChunkUnderstanding.model_validate(value)
            for value in _list(state, "chunk_understandings")
        )
    }
    chunks_by_section: dict[str, list[PaperChunk]] = defaultdict(list)
    for chunk in chunks:
        chunks_by_section[chunk.section_id].append(chunk)
    analyses: list[JsonObject] = []
    warnings: list[str] = []
    for section in sections:
        summaries = [
            understandings[chunk.id].summary
            for chunk in chunks_by_section[section.id]
            if chunk.id in understandings
        ]
        fallback: JsonObject = {
            "purpose": section.title,
            "findings": summaries[:5],
            "limitations": [],
            "confidence": min(
                (
                    understandings[chunk.id].confidence
                    for chunk in chunks_by_section[section.id]
                    if chunk.id in understandings
                ),
                default=0.6,
            ),
        }
        value, generator = await _model_or_fallback(
            enabled=config.enable_section_llm,
            gateway=gateway,
            profile=profile,
            resource=PAPER_SECTION_ANALYSIS,
            payload={"section": section.model_dump(mode="json"), "summaries": summaries},
            fallback=fallback,
            confidence_threshold=config.confidence_threshold,
        )
        warnings.extend(generator.warnings)
        analyses.append(
            {
                "section_id": section.id,
                **value,
                "generator": generator.model_dump(mode="json"),
            }
        )
    artifact = await context.artifact_workspace.write_json(
        "04-section-analysis.json",
        analyses,
    )
    merged_warnings = _unique([*_paper_warnings(state), *warnings])
    return CapabilityExecutionResult(
        output={
            **state,
            "section_analyses": analyses,
            "paper_warnings": merged_warnings,
        },
        artifacts=[artifact],
        warnings=merged_warnings,
    )


async def paper_relation_analyze(
    context: CapabilityExecutionContext,
    state: JsonObject,
    *,
    gateway: ModelGateway | None = None,
    profile: ModelProfile | None = None,
) -> CapabilityExecutionResult:
    config = _config(state)
    chunks = [PaperChunk.model_validate(item) for item in _list(state, "paper_chunks")]
    relations: list[ChunkRelation] = []
    warnings: list[str] = []
    for source, target in pairwise(chunks):
        fallback: JsonObject = {
            "relation_type": "precedes",
            "description": "Adjacent chunks follow the paper's source order.",
            "confidence": 0.75,
        }
        value, generator = await _model_or_fallback(
            enabled=config.enable_relation_llm,
            gateway=gateway,
            profile=profile,
            resource=PAPER_RELATION_CLASSIFIER,
            payload={"source": source.text, "target": target.text},
            fallback=fallback,
            confidence_threshold=config.confidence_threshold,
        )
        warnings.extend(generator.warnings)
        relations.append(
            ChunkRelation(
                id=_stable_id("relation", source.id, target.id),
                source_chunk_id=source.id,
                target_chunk_id=target.id,
                relation_type=value["relation_type"],
                description=str(value["description"]),
                confidence=float(value["confidence"]),
                evidence_source_ids=[
                    source.source_references[0].id,
                    target.source_references[0].id,
                ],
                generator=generator,
            )
        )
    artifact = await context.artifact_workspace.write_jsonl(
        "05-relations.jsonl",
        [item.model_dump(mode="json") for item in relations],
    )
    merged_warnings = _unique([*_paper_warnings(state), *warnings])
    return CapabilityExecutionResult(
        output={
            **state,
            "chunk_relations": [item.model_dump(mode="json") for item in relations],
            "paper_warnings": merged_warnings,
        },
        artifacts=[artifact],
        warnings=merged_warnings,
    )


async def paper_extraction_build(
    context: CapabilityExecutionContext,
    state: JsonObject,
) -> CapabilityExecutionResult:
    config = _config(state)
    chunks = {
        item.id: item
        for item in (PaperChunk.model_validate(value) for value in _list(state, "paper_chunks"))
    }
    understandings = [
        ChunkUnderstanding.model_validate(value) for value in _list(state, "chunk_understandings")
    ]
    links: list[EvidenceLink] = []
    extractions: list[ExtractionUnit] = []
    for understanding in understandings:
        chunk = chunks[understanding.chunk_id]
        values = understanding.claims or [understanding.summary]
        for index, value in enumerate(values[:3]):
            extraction_id = _stable_id("extraction", understanding.chunk_id, str(index), value)
            link_ids: list[str] = []
            for reference in chunk.source_references[: config.max_evidence_links]:
                link_id = _stable_id("evidence", reference.id, extraction_id)
                links.append(
                    EvidenceLink(
                        id=link_id,
                        source_reference_id=reference.id,
                        target_id=extraction_id,
                        relation="supports",
                        quote=reference.quote[:1000],
                        confidence=understanding.confidence,
                    )
                )
                link_ids.append(link_id)
            extractions.append(
                ExtractionUnit(
                    id=extraction_id,
                    field_name="claim" if understanding.claims else "summary",
                    value=value,
                    value_type="text",
                    confidence=understanding.confidence,
                    evidence_link_ids=link_ids,
                    review_required=understanding.confidence < config.confidence_threshold,
                    generator=understanding.generator,
                )
            )
    artifact = await context.artifact_workspace.write_json(
        "06-extractions.json",
        {
            "extractions": [item.model_dump(mode="json") for item in extractions],
            "evidence_links": [item.model_dump(mode="json") for item in links],
        },
    )
    return CapabilityExecutionResult(
        output={
            **state,
            "extraction_units": [item.model_dump(mode="json") for item in extractions],
            "evidence_links": [item.model_dump(mode="json") for item in links],
        },
        artifacts=[artifact],
        metrics={
            "paper.extractions": float(len(extractions)),
            "paper.review_required": float(sum(item.review_required for item in extractions)),
        },
    )


async def paper_knowledge_build(
    context: CapabilityExecutionContext,
    state: JsonObject,
    *,
    gateway: ModelGateway | None = None,
    profile: ModelProfile | None = None,
) -> CapabilityExecutionResult:
    del gateway, profile
    config = _config(state)
    customer_policy = _bound_resource(state, "knowledge_rules")
    extractions = [
        ExtractionUnit.model_validate(value) for value in _list(state, "extraction_units")
    ]
    knowledge: list[KnowledgeStatement] = []
    warnings: list[str] = []
    for extraction in extractions:
        generator = extraction.generator
        if config.enable_knowledge_llm and generator.generator == "deterministic":
            warnings.append(
                "paper knowledge generation used deterministic evidence-preserving fallback"
            )
            generator = generator.model_copy(
                update={
                    "generator": "model_fallback",
                    "resource_id": PAPER_SYNTHESIS.id,
                    "resource_version": PAPER_SYNTHESIS.version,
                    "resource_sha256": PAPER_SYNTHESIS.ref.content_sha256,
                    "warnings": ["knowledge model was unavailable; extraction text was preserved"],
                }
            )
        knowledge.append(
            KnowledgeStatement(
                id=_stable_id("knowledge", extraction.id),
                statement=str(extraction.value),
                kind="claim" if extraction.field_name == "claim" else "finding",
                confidence=extraction.confidence,
                evidence_link_ids=extraction.evidence_link_ids[: config.max_evidence_links],
                qualifiers={
                    "review_required": extraction.review_required,
                    "review_action": (
                        customer_policy.get("low_confidence_action", "flag")
                        if extraction.review_required
                        else "none"
                    ),
                    "classifications": customer_policy.get("classifications", {}),
                    "business_terms": customer_policy.get("business_terms", {}),
                },
                generator=generator,
            )
        )
    artifact = await context.artifact_workspace.write_jsonl(
        "07-knowledge.jsonl",
        [item.model_dump(mode="json") for item in knowledge],
    )
    merged_warnings = _unique([*_paper_warnings(state), *warnings])
    return CapabilityExecutionResult(
        output={
            **state,
            "knowledge_statements": [item.model_dump(mode="json") for item in knowledge],
            "paper_warnings": merged_warnings,
        },
        artifacts=[artifact],
        warnings=merged_warnings,
    )


async def paper_graph_build(
    context: CapabilityExecutionContext,
    state: JsonObject,
) -> CapabilityExecutionResult:
    identity = PaperDocumentIdentity.model_validate(state["paper_identity"])
    units = [RawContentUnit.model_validate(item) for item in _list(state, "raw_content_units")]
    chunks = [PaperChunk.model_validate(item) for item in _list(state, "paper_chunks")]
    relations = [ChunkRelation.model_validate(item) for item in _list(state, "chunk_relations")]
    extractions = [ExtractionUnit.model_validate(item) for item in _list(state, "extraction_units")]
    evidence = [EvidenceLink.model_validate(item) for item in _list(state, "evidence_links")]
    knowledge = [
        KnowledgeStatement.model_validate(item) for item in _list(state, "knowledge_statements")
    ]
    nodes = [
        LineageNode(
            id=identity.document_id,
            kind="document",
            label=identity.title,
            digest=identity.content_sha256,
        )
    ]
    nodes.extend(
        LineageNode(id=item.id, kind="content_unit", label=item.text[:100]) for item in units
    )
    nodes.extend(LineageNode(id=item.id, kind="chunk", label=item.text[:100]) for item in chunks)
    nodes.extend(
        LineageNode(id=item.id, kind="relation", label=item.relation_type) for item in relations
    )
    nodes.extend(
        LineageNode(id=item.id, kind="extraction", label=str(item.value)[:100])
        for item in extractions
    )
    nodes.extend(LineageNode(id=item.id, kind="evidence") for item in evidence)
    nodes.extend(
        LineageNode(id=item.id, kind="knowledge", label=item.statement[:100]) for item in knowledge
    )
    edges: list[LineageEdge] = [
        LineageEdge(source=identity.document_id, target=item.id, relation="contains")
        for item in units
    ]
    unit_ids = {unit.id for unit in units}
    for chunk in chunks:
        for unit_id in chunk.source_unit_ids:
            if unit_id in unit_ids:
                edges.append(LineageEdge(source=unit_id, target=chunk.id, relation="derived_from"))
    evidence_by_target: dict[str, list[EvidenceLink]] = defaultdict(list)
    chunk_by_source_reference = {
        reference.id: chunk.id
        for chunk in chunks
        for reference in chunk.source_references
    }
    for link in evidence:
        evidence_by_target[link.target_id].append(link)
        source_chunk_id = chunk_by_source_reference.get(link.source_reference_id)
        if source_chunk_id:
            edges.append(
                LineageEdge(
                    source=source_chunk_id,
                    target=link.target_id,
                    relation="derived_from",
                )
            )
        edges.append(LineageEdge(source=link.target_id, target=link.id, relation="generated"))
    extraction_by_evidence = {link.id: link.target_id for link in evidence}
    for statement in knowledge:
        for evidence_id in statement.evidence_link_ids:
            extraction_id = extraction_by_evidence.get(evidence_id)
            if extraction_id:
                edges.append(
                    LineageEdge(
                        source=extraction_id,
                        target=statement.id,
                        relation="supports",
                    )
                )
    for relation in relations:
        edges.append(
            LineageEdge(
                source=relation.source_chunk_id,
                target=relation.id,
                relation="generated",
            )
        )
    lineage = LineageDag(nodes=nodes, edges=edges)
    artifact = await context.artifact_workspace.write_json(
        "08-lineage.json",
        lineage.model_dump(mode="json"),
    )
    await context.artifact_workspace.write_bytes(
        "08-lineage.svg",
        _lineage_svg(lineage).encode("utf-8"),
        content_type="image/svg+xml",
    )
    image_artifact = await context.artifact_workspace.publish(
        "08-lineage.svg",
        filename="paper-lineage.svg",
        content_type="image/svg+xml",
    )
    return CapabilityExecutionResult(
        output={**state, "lineage_dag": lineage.model_dump(mode="json")},
        artifacts=[artifact, image_artifact],
    )


async def paper_synthesize(
    context: CapabilityExecutionContext,
    state: JsonObject,
    *,
    gateway: ModelGateway | None = None,
    profile: ModelProfile | None = None,
) -> CapabilityExecutionResult:
    config = _config(state)
    identity = PaperDocumentIdentity.model_validate(state["paper_identity"])
    sections = [PaperSection.model_validate(item) for item in _list(state, "paper_sections")]
    chunks = [PaperChunk.model_validate(item) for item in _list(state, "paper_chunks")]
    understandings = [
        ChunkUnderstanding.model_validate(item) for item in _list(state, "chunk_understandings")
    ]
    section_analyses = [
        item for item in _list(state, "section_analyses") if isinstance(item, dict)
    ]
    relations = [ChunkRelation.model_validate(item) for item in _list(state, "chunk_relations")]
    extractions = [ExtractionUnit.model_validate(item) for item in _list(state, "extraction_units")]
    evidence = [EvidenceLink.model_validate(item) for item in _list(state, "evidence_links")]
    knowledge = [
        KnowledgeStatement.model_validate(item) for item in _list(state, "knowledge_statements")
    ]
    lineage = LineageDag.model_validate(state["lineage_dag"])
    fallback_summary = " ".join(item.statement for item in knowledge[:5]).strip()
    if not fallback_summary:
        fallback_summary = " ".join(item.summary for item in understandings[:3]).strip()
    fallback_summary = fallback_summary or identity.title
    summary_value, generator = await _model_or_fallback(
        enabled=config.enable_knowledge_llm,
        gateway=gateway,
        profile=profile,
        resource=PAPER_SYNTHESIS,
        payload={
            "goal": config.goal,
            "title": identity.title,
            "knowledge": [item.model_dump(mode="json") for item in knowledge],
        },
        fallback={"summary": fallback_summary},
        confidence_threshold=None,
    )
    # Confidence review is decided by the extraction stage's versioned policy.
    # Recomputing it with the synthesis node's config could silently undo a
    # customer threshold that is intentionally scoped to extraction/knowledge.
    low_confidence = sum(item.review_required for item in extractions)
    review_required = sum(item.review_required for item in extractions)
    linked = sum(bool(item.evidence_link_ids) for item in knowledge)
    coverage = min(1.0, len(understandings) / max(len(chunks), 1))
    evidence_coverage = linked / max(len(knowledge), 1)
    issues: list[PaperQualityIssue] = []
    if low_confidence:
        issues.append(
            PaperQualityIssue(
                code="LOW_CONFIDENCE_EXTRACTION",
                message=f"{low_confidence} extraction(s) require confidence review",
                severity="warning",
                related_ids=[
                    item.id for item in extractions if item.review_required
                ],
            )
        )
    if evidence_coverage < 1:
        issues.append(
            PaperQualityIssue(
                code="EVIDENCE_COVERAGE_INCOMPLETE",
                message="some knowledge statements do not have evidence links",
                severity="error",
            )
        )
    quality = PaperQualityReport(
        passed=not any(issue.severity == "error" for issue in issues),
        coverage=coverage,
        evidence_coverage=evidence_coverage,
        low_confidence_count=low_confidence,
        review_required_count=review_required,
        issues=issues,
        warnings=_unique([*_paper_warnings(state), *generator.warnings]),
    )
    accumulated_warnings = _unique([*_paper_warnings(state), *generator.warnings])
    provisional: JsonObject = {
        "schema_version": "paper.analysis.v1",
        "identity": identity.model_dump(mode="json"),
        "sections": [item.model_dump(mode="json") for item in sections],
        "chunks": [item.model_dump(mode="json") for item in chunks],
        "understandings": [item.model_dump(mode="json") for item in understandings],
        "section_analyses": section_analyses,
        "relations": [item.model_dump(mode="json") for item in relations],
        "extractions": [item.model_dump(mode="json") for item in extractions],
        "evidence_links": [item.model_dump(mode="json") for item in evidence],
        "knowledge": [item.model_dump(mode="json") for item in knowledge],
        "lineage": lineage.model_dump(mode="json"),
        "quality": quality.model_dump(mode="json"),
        "summary": str(summary_value["summary"]),
        "generator": generator.model_dump(mode="json"),
        "warnings": accumulated_warnings,
    }
    analysis = StructuredPaperAnalysis(
        **provisional,
        deterministic_digest="0" * 64,
    )
    analysis = analysis.model_copy(
        update={
            "deterministic_digest": content_sha256(
                analysis.model_dump(mode="json", exclude={"deterministic_digest"})
            )
        }
    )
    artifact = await context.artifact_workspace.write_json(
        "09-analysis.json",
        analysis.model_dump(mode="json"),
    )
    return CapabilityExecutionResult(
        output={**state, "structured_paper_analysis": analysis.model_dump(mode="json")},
        artifacts=[artifact],
        warnings=analysis.warnings,
    )


async def paper_section_synthesize(
    context: CapabilityExecutionContext,
    state: JsonObject,
    *,
    gateway: ModelGateway | None = None,
    profile: ModelProfile | None = None,
) -> CapabilityExecutionResult:
    config = _config(state)
    identity = PaperDocumentIdentity.model_validate(state["paper_identity"])
    sections = [PaperSection.model_validate(item) for item in _list(state, "paper_sections")]
    chunks = [PaperChunk.model_validate(item) for item in _list(state, "paper_chunks")]
    understandings = [
        ChunkUnderstanding.model_validate(item) for item in _list(state, "chunk_understandings")
    ]
    section_analyses = [
        item for item in _list(state, "section_analyses") if isinstance(item, dict)
    ]
    summary_parts: list[str] = []
    for analysis in section_analyses:
        findings = analysis.get("findings")
        if isinstance(findings, list):
            summary_parts.extend(str(item) for item in findings[:2] if str(item).strip())
        purpose = analysis.get("purpose")
        if purpose and not findings:
            summary_parts.append(str(purpose))
    fallback_summary = " ".join(summary_parts[:6]).strip()
    if not fallback_summary:
        fallback_summary = " ".join(item.summary for item in understandings[:3]).strip()
    fallback_summary = fallback_summary or identity.title
    summary_value, generator = await _model_or_fallback(
        enabled=config.enable_section_llm,
        gateway=gateway,
        profile=profile,
        resource=PAPER_SYNTHESIS,
        payload={
            "goal": config.goal,
            "title": identity.title,
            "section_analyses": section_analyses,
        },
        fallback={"summary": fallback_summary},
        confidence_threshold=None,
    )
    warnings = _unique([*_paper_warnings(state), *generator.warnings])
    quality = PaperQualityReport(
        passed=True,
        coverage=min(1.0, len(understandings) / max(len(chunks), 1)),
        evidence_coverage=1.0,
        issues=[],
        warnings=warnings,
    )
    provisional: JsonObject = {
        "schema_version": "paper.analysis.v1",
        "identity": identity.model_dump(mode="json"),
        "sections": [item.model_dump(mode="json") for item in sections],
        "chunks": [item.model_dump(mode="json") for item in chunks],
        "understandings": [item.model_dump(mode="json") for item in understandings],
        "section_analyses": section_analyses,
        "relations": [],
        "extractions": [],
        "evidence_links": [],
        "knowledge": [],
        "lineage": LineageDag().model_dump(mode="json"),
        "quality": quality.model_dump(mode="json"),
        "summary": str(summary_value["summary"]),
        "generator": generator.model_dump(mode="json"),
        "warnings": warnings,
    }
    analysis = StructuredPaperAnalysis(
        **provisional,
        deterministic_digest="0" * 64,
    )
    analysis = analysis.model_copy(
        update={
            "deterministic_digest": content_sha256(
                analysis.model_dump(mode="json", exclude={"deterministic_digest"})
            )
        }
    )
    artifact = await context.artifact_workspace.write_json(
        "05-section-analysis.json",
        analysis.model_dump(mode="json"),
    )
    return CapabilityExecutionResult(
        output={**state, "structured_paper_analysis": analysis.model_dump(mode="json")},
        artifacts=[artifact],
        warnings=analysis.warnings,
    )


async def paper_export(
    context: CapabilityExecutionContext,
    state: JsonObject,
) -> CapabilityExecutionResult:
    analysis = StructuredPaperAnalysis.model_validate(state["structured_paper_analysis"])
    json_artifact = await context.artifact_workspace.write_json(
        "10-export/analysis.json",
        analysis.model_dump(mode="json"),
    )
    knowledge_artifact = await context.artifact_workspace.write_jsonl(
        "10-export/knowledge.jsonl",
        [item.model_dump(mode="json") for item in analysis.knowledge],
    )
    markdown = _markdown_report(analysis).encode("utf-8")
    report_artifact = await context.artifact_workspace.write_bytes(
        "10-export/report.md",
        markdown,
        content_type="text/markdown",
    )
    published = [
        await context.artifact_workspace.publish(
            "10-export/analysis.json",
            filename="paper-analysis.json",
            content_type="application/json",
        ),
        await context.artifact_workspace.publish(
            "10-export/knowledge.jsonl",
            filename="paper-knowledge.jsonl",
            content_type="application/x-ndjson",
        ),
        await context.artifact_workspace.publish(
            "10-export/report.md",
            filename="paper-analysis.md",
            content_type="text/markdown",
        ),
    ]
    return CapabilityExecutionResult(
        output={
            **state,
            "paper_export": {
                "analysis_digest": analysis.deterministic_digest,
                "artifacts": [item.model_dump(mode="json") for item in published],
            },
            "result": analysis.model_dump(mode="json"),
        },
        artifacts=[json_artifact, knowledge_artifact, report_artifact, *published],
    )


def _source_payload(state: JsonObject) -> JsonObject:
    value = state.get("paper_source", state.get("artifact_payload"))
    if not isinstance(value, dict):
        raise ValueError("paper_source or artifact_payload must be an object")
    if not value.get("filename"):
        raise ValueError("paper source requires filename")
    if not value.get("content_base64") and value.get("text") is None:
        raise ValueError("paper source requires content_base64 or text")
    return value


def _decode_payload(payload: JsonObject) -> bytes:
    if payload.get("content_base64"):
        try:
            return base64.b64decode(str(payload["content_base64"]), validate=True)
        except (ValueError, TypeError) as exc:
            raise ValueError("paper source is not valid base64") from exc
    return str(payload.get("text") or "").encode("utf-8")


def _extract_pages(content: bytes, extension: str) -> list[str]:
    if extension == ".pdf":
        if not content.startswith(b"%PDF-"):
            raise ValueError("invalid PDF signature")
        try:
            reader = PdfReader(io.BytesIO(content))
            return [(page.extract_text() or "").strip() for page in reader.pages]
        except Exception as exc:
            raise ValueError("paper PDF cannot be parsed") from exc
    if extension == ".docx":
        if not content.startswith(b"PK"):
            raise ValueError("invalid DOCX container")
        try:
            document = Document(io.BytesIO(content))
            blocks = [paragraph.text.strip() for paragraph in document.paragraphs]
            blocks.extend(
                " | ".join(cell.text.strip() for cell in row.cells)
                for table in document.tables
                for row in table.rows
            )
            return ["\n\n".join(block for block in blocks if block)]
        except Exception as exc:
            raise ValueError("paper DOCX cannot be parsed") from exc
    try:
        return [content.decode("utf-8-sig")]
    except UnicodeDecodeError as exc:
        raise ValueError("paper text must be UTF-8") from exc


def _paragraphs(text: str) -> list[str]:
    blocks = [
        re.sub(r"\s+", " ", item).strip()
        for item in re.split(r"\n\s*\n|(?<=\.)\n(?=[A-Z0-9])", text)
    ]
    if len(blocks) == 1:
        blocks = [line.strip() for line in text.splitlines()]
    return [item for item in blocks if item]


def _is_heading(text: str) -> bool:
    normalized = re.sub(r"^\d+(?:\.\d+)*[.)]?\s*", "", text.strip()).lower()
    if normalized in HEADING_NAMES:
        return True
    return (
        len(text) <= 100
        and not re.search(r"[.!?。！？]$", text)
        and bool(re.match(r"^(?:\d+(?:\.\d+)*\s+|[A-Z][A-Z\s-]{3,}$)", text))
    )


def _classify_content_unit(
    text: str,
) -> Literal["heading", "paragraph", "table", "figure", "formula", "reference"]:
    stripped = text.strip()
    lowered = stripped.lower()
    if _is_heading(stripped):
        return "heading"
    if re.match(r"^(?:references|bibliography)\b", lowered) or re.match(
        r"^\[\d+\]\s+",
        stripped,
    ):
        return "reference"
    if re.match(r"^(?:figure|fig\.)\s*\d+", lowered) or stripped.startswith("!["):
        return "figure"
    if re.search(r"\$\$.*\$\$|\\begin\{equation\}|^[A-Za-z]\s*=\s*[^=]+$", stripped):
        return "formula"
    if "|" in stripped and stripped.count("|") >= 2:
        return "table"
    return "paragraph"


def _heading_level(text: str) -> int:
    match = re.match(r"^(\d+(?:\.\d+)*)", text)
    return min(10, match.group(1).count(".") + 1) if match else 1


def _make_chunk(
    document_id: str,
    section_id: str,
    ordinal: int,
    units: list[RawContentUnit],
) -> PaperChunk:
    text = "\n".join(item.text for item in units).strip()
    return PaperChunk(
        id=_stable_id("chunk", document_id, section_id, str(ordinal), text),
        document_id=document_id,
        section_id=section_id,
        ordinal=ordinal,
        text=text,
        source_unit_ids=[item.id for item in units],
        source_references=[
            item.source.model_copy(
                update={
                    "chunk_id": _stable_id("chunk", document_id, section_id, str(ordinal), text)
                }
            )
            for item in units
        ],
        token_count=len(text.split()),
    )


def _understand_fallback(chunk: PaperChunk) -> JsonObject:
    sentences = [item.strip() for item in SENTENCE_PATTERN.split(chunk.text) if item.strip()]
    summary = (sentences[0] if sentences else chunk.text)[:1200]
    words = WORD_PATTERN.findall(chunk.text)
    counts: dict[str, int] = defaultdict(int)
    for word in words:
        counts[word.lower()] += 1
    concepts = [
        word for word, _ in sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:8]
    ]
    claims = [
        sentence[:1000]
        for sentence in sentences
        if re.search(r"\b(?:show|demonstrat|found|result|suggest|indicat|conclud)", sentence, re.I)
    ][:3]
    methods = [
        sentence[:1000]
        for sentence in sentences
        if re.search(
            r"\b(?:method|experiment|dataset|sample|model|algorithm|procedure)",
            sentence,
            re.I,
        )
    ][:3]
    return {
        "summary": summary,
        "concepts": concepts,
        "claims": claims,
        "methods": methods,
        "entities": concepts[:5],
        "confidence": 0.72 if len(chunk.text) >= 80 else 0.55,
    }


def _lineage_svg(lineage: LineageDag) -> str:
    width = 960
    row_height = 34
    height = max(120, 60 + row_height * len(lineage.nodes))
    node_ids = {node.id: index for index, node in enumerate(lineage.nodes)}
    edge_lines: list[str] = []
    for edge in lineage.edges:
        source_index = node_ids[edge.source]
        target_index = node_ids[edge.target]
        source_y = 45 + source_index * row_height
        target_y = 45 + target_index * row_height
        edge_lines.append(
            f'<path d="M 280 {source_y} C 420 {source_y}, 540 {target_y}, '
            f'680 {target_y}" fill="none" stroke="#94a3b8" stroke-width="1"/>'
        )
    node_lines = [
        (
            f'<g><circle cx="250" cy="{45 + index * row_height}" r="7" '
            f'fill="#2563eb"/><text x="270" y="{50 + index * row_height}" '
            f'font-family="sans-serif" font-size="12">{html.escape(node.kind)}: '
            f'{html.escape((node.label or node.id)[:72])}</text></g>'
        )
        for index, node in enumerate(lineage.nodes)
    ]
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}"><rect width="100%" height="100%" fill="white"/>'
        '<text x="24" y="24" font-family="sans-serif" font-size="16" '
        'font-weight="bold">Paper lineage</text>'
        f'{"".join(edge_lines)}{"".join(node_lines)}</svg>'
    )


async def _model_or_fallback(
    *,
    enabled: bool,
    gateway: ModelGateway | None,
    profile: ModelProfile | None,
    resource: PaperModelResource,
    payload: JsonObject,
    fallback: JsonObject,
    confidence_threshold: float | None,
) -> tuple[JsonObject, GeneratorInfo]:
    fallback_reason = "model_disabled"
    if enabled and gateway is not None and profile is not None:
        try:
            response = await gateway.structured_generate(
                profile=profile,
                messages=[
                    {"role": "system", "content": resource.prompt},
                    {
                        "role": "user",
                        "content": json.dumps(payload, ensure_ascii=False, sort_keys=True),
                    },
                ],
                output_schema=resource.output_schema,
            )
            Draft202012Validator(resource.output_schema).validate(response.output)
            confidence = response.output.get("confidence")
            if (
                confidence_threshold is not None
                and isinstance(confidence, (float, int))
                and float(confidence) < confidence_threshold
            ):
                fallback_reason = "model_confidence_below_threshold"
            else:
                return (
                    dict(response.output),
                    GeneratorInfo(
                        generator="model",
                        resource_id=resource.id,
                        resource_version=resource.version,
                        resource_sha256=resource.ref.content_sha256,
                        model=response.model,
                        prompt_tokens=response.usage.prompt_tokens,
                        completion_tokens=response.usage.completion_tokens,
                    ),
                )
        except (
            JsonSchemaValidationError,
            ModelGatewayError,
            ValueError,
            TypeError,
        ) as exc:
            fallback_reason = f"model_invalid_or_unavailable:{type(exc).__name__}"
    elif enabled:
        fallback_reason = "model_not_configured"
    Draft202012Validator(resource.output_schema).validate(fallback)
    warning = f"{resource.id} used deterministic fallback ({fallback_reason})"
    return (
        fallback,
        GeneratorInfo(
            generator="model_fallback" if enabled else "deterministic",
            resource_id=resource.id,
            resource_version=resource.version,
            resource_sha256=resource.ref.content_sha256,
            warnings=[warning],
        ),
    )


def _config(state: JsonObject) -> PaperAnalysisConfig:
    # The runtime injects the active manifest node config under ``config``.
    # Prefer it over the ingest snapshot so block-scoped customizations take
    # effect at the exact capability where they were approved.
    value = state.get("config") or state.get("paper_config") or {}
    return PaperAnalysisConfig.model_validate(value)


def _bound_resource(state: JsonObject, slot: str) -> JsonObject:
    raw_bindings = state.get("_resource_bindings")
    raw_resources = state.get("_resolved_resources")
    if not isinstance(raw_bindings, dict) or not isinstance(raw_resources, dict):
        return {}
    reference = raw_bindings.get(slot)
    if not isinstance(reference, dict):
        return {}
    resource_id = str(reference.get("id") or "")
    version = str(reference.get("version") or "")
    if not resource_id.startswith("workspace."):
        return {}
    value = raw_resources.get(f"{resource_id}@{version}")
    if not isinstance(value, dict):
        raise ValueError(f"bound workspace resource is unresolved: {resource_id}@{version}")
    expected_sha256 = str(reference.get("content_sha256") or "")
    if content_sha256(value) != expected_sha256:
        raise ValueError(f"bound workspace resource hash mismatch: {resource_id}@{version}")
    return value


def _list(state: JsonObject, key: str) -> list[Any]:
    value = state.get(key)
    if not isinstance(value, list):
        raise ValueError(f"{key} must be a list")
    return value


def _paper_warnings(state: JsonObject) -> list[str]:
    value = state.get("paper_warnings", [])
    return [str(item) for item in value] if isinstance(value, list) else []


def _stable_id(prefix: str, *parts: str) -> str:
    digest = hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:20]
    return f"{prefix}-{digest}"


def _infer_authors(lines: list[str]) -> list[str]:
    if not lines:
        return []
    candidate = lines[0]
    if len(candidate) > 300 or candidate.lower() in HEADING_NAMES:
        return []
    return [item.strip() for item in re.split(r",|;|\band\b", candidate) if item.strip()][:20]


def _infer_doi(text: str) -> str | None:
    match = re.search(r"\b10\.\d{4,9}/[-._;()/:A-Za-z0-9]+\b", text)
    return match.group(0).rstrip(".,;)") if match else None


def _infer_year(text: str) -> int | None:
    match = re.search(r"\b(?:19|20)\d{2}\b", text[:3000])
    return int(match.group(0)) if match else None


def _markdown_report(analysis: StructuredPaperAnalysis) -> str:
    findings = "\n".join(f"- {item.statement}" for item in analysis.knowledge[:20])
    issues = "\n".join(f"- [{item.severity}] {item.message}" for item in analysis.quality.issues)
    return (
        f"# {analysis.identity.title}\n\n"
        f"{analysis.summary}\n\n"
        "## Grounded findings\n\n"
        f"{findings or '- No grounded findings were produced.'}\n\n"
        "## Quality\n\n"
        f"- Coverage: {analysis.quality.coverage:.2f}\n"
        f"- Evidence coverage: {analysis.quality.evidence_coverage:.2f}\n"
        f"- Review required: {analysis.quality.review_required_count}\n"
        f"{issues}\n\n"
        f"Digest: `{analysis.deterministic_digest}`\n"
    )


def _unique(values: list[str]) -> list[str]:
    return list(dict.fromkeys(value for value in values if value))
