from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from agent_contracts import (
    LiteratureFullTextSource,
    LiteratureQuery,
    LiteratureRecord,
    LiteratureSelection,
    LiteratureSort,
    StructuredPaperAnalysis,
)
from agent_contracts.base import JsonObject

from builtin_capabilities.bindings import capability_binding
from builtin_capabilities.runtime import CapabilityExecutionContext, CapabilityExecutionResult

_TOKEN_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_+.-]{1,}|[\u4e00-\u9fff]{2,}")
_STOPWORDS = frozenset(
    {
        "about",
        "after",
        "also",
        "analysis",
        "between",
        "from",
        "into",
        "paper",
        "study",
        "that",
        "their",
        "these",
        "this",
        "with",
    }
)


@capability_binding("literature.catalog-query")
async def literature_catalog_query(
    context: CapabilityExecutionContext,
    state: JsonObject,
) -> CapabilityExecutionResult:
    """Filter a connector-provided catalog without reaching into its storage."""
    query = LiteratureQuery.model_validate(state["literature_query"])
    records = _deduplicate_records(_records(state.get("literature_catalog")))
    filtered = [record for record in records if _matches_query(record, query)]
    ordered = _order_records(filtered, query)
    start = (query.page - 1) * query.page_size
    page = ordered[start : start + query.page_size]
    payload = {
        "items": [record.model_dump(mode="json") for record in page],
        "total": len(ordered),
        "available_years": sorted(
            {record.publication_year for record in filtered if record.publication_year},
            reverse=True,
        ),
        "query": query.model_dump(mode="json"),
    }
    artifact = await context.artifact_workspace.write_json("00-literature-page.json", payload)
    return CapabilityExecutionResult(
        output={
            **state,
            "literature_page": payload,
        },
        artifacts=[artifact],
        metrics={
            "literature.catalog_records": float(len(records)),
            "literature.match_count": float(len(ordered)),
        },
    )


@capability_binding("literature.record-select")
async def literature_record_select(
    context: CapabilityExecutionContext,
    state: JsonObject,
) -> CapabilityExecutionResult:
    """Select one catalog record, defaulting deterministically to the first result."""
    del context
    page = state.get("literature_page")
    if not isinstance(page, dict):
        raise ValueError("literature_page must be an object")
    records = _records(page.get("items"))
    if not records:
        raise ValueError("literature_page contains no selectable records")
    requested = str(state.get("literature_record_id") or "").strip()
    record = (
        next((item for item in records if item.id == requested), None) if requested else records[0]
    )
    if record is None:
        raise ValueError("literature_record_id is not present in the current page")
    source_id = str(state.get("full_text_source_id") or "").strip() or None
    selection = LiteratureSelection(record_id=record.id, full_text_source_id=source_id)
    return CapabilityExecutionResult(
        output={**state, "literature_selection": selection.model_dump(mode="json")},
        metrics={"literature.selected_records": 1.0},
    )


@capability_binding("literature.fulltext-resolve")
async def literature_fulltext_resolve(
    context: CapabilityExecutionContext,
    state: JsonObject,
) -> CapabilityExecutionResult:
    """Choose a materialized full-text artifact for the next paper workflow."""
    page = state.get("literature_page")
    if not isinstance(page, dict):
        raise ValueError("literature_page must be an object")
    records = _records(page.get("items"))
    selection = LiteratureSelection.model_validate(state["literature_selection"])
    record = next((item for item in records if item.id == selection.record_id), None)
    if record is None:
        raise ValueError("selected literature record is not present in the current page")
    source = _select_full_text_source(record, selection.full_text_source_id)
    if source is None:
        raise ValueError("selected literature record has no materialized full-text source")
    artifact_payload = dict(source.paper_source)
    artifact_payload.setdefault("artifact_id", source.id)
    payload = {
        "record": record.model_dump(mode="json"),
        "source": source.model_dump(mode="json"),
        "artifact_payload": artifact_payload,
    }
    artifact = await context.artifact_workspace.write_json("01-fulltext-selection.json", payload)
    return CapabilityExecutionResult(
        output={
            **state,
            "literature_record": payload["record"],
            "literature_fulltext_source": payload["source"],
            "artifact_payload": artifact_payload,
        },
        artifacts=[artifact],
        metrics={"literature.fulltext_candidates": float(len(record.full_text_sources))},
    )


@capability_binding("literature.evidence-retrieve")
async def literature_evidence_retrieve(
    context: CapabilityExecutionContext,
    state: JsonObject,
) -> CapabilityExecutionResult:
    """Return a bounded, grounded context from a completed paper analysis."""
    analysis = StructuredPaperAnalysis.model_validate(state["structured_paper_analysis"])
    question = _required_text(state, "literature_question")
    question_tokens = _tokens(question)
    understanding_by_chunk = {item.chunk_id: item for item in analysis.understandings}
    scored: list[tuple[float, int, Any]] = []
    for index, chunk in enumerate(analysis.chunks):
        understanding = understanding_by_chunk.get(chunk.id)
        corpus = " ".join(
            [
                chunk.text,
                understanding.summary if understanding else "",
                *(understanding.concepts if understanding else []),
                *(understanding.claims if understanding else []),
                *(understanding.methods if understanding else []),
            ]
        )
        overlap = _tokens(corpus) & question_tokens
        score = float(len(overlap)) + len(overlap) / max(1, len(question_tokens))
        if overlap or not question_tokens:
            scored.append((score, index, chunk))
    if not scored:
        scored = [(0.0, index, chunk) for index, chunk in enumerate(analysis.chunks)]
    seeds = sorted(scored, key=lambda item: (-item[0], item[1]))[:6]
    selected_scores = {chunk.id: score for score, _, chunk in seeds}
    relation_paths: list[dict[str, object]] = []
    known_chunk_ids = {chunk.id for chunk in analysis.chunks}
    for relation in analysis.relations:
        if (
            relation.source_chunk_id not in known_chunk_ids
            or relation.target_chunk_id not in known_chunk_ids
        ):
            continue
        if (
            relation.source_chunk_id not in selected_scores
            and relation.target_chunk_id not in selected_scores
        ):
            continue
        source_score = selected_scores.get(relation.source_chunk_id, 0.0)
        target_score = selected_scores.get(relation.target_chunk_id, 0.0)
        if relation.source_chunk_id in selected_scores:
            selected_scores[relation.target_chunk_id] = max(
                selected_scores.get(relation.target_chunk_id, 0.0),
                source_score + relation.confidence * 0.4,
            )
        if relation.target_chunk_id in selected_scores:
            selected_scores[relation.source_chunk_id] = max(
                selected_scores.get(relation.source_chunk_id, 0.0),
                target_score + relation.confidence * 0.4,
            )
        relation_paths.append(
            {
                "relation_id": relation.id,
                "source_chunk_id": relation.source_chunk_id,
                "target_chunk_id": relation.target_chunk_id,
                "relation_type": relation.relation_type,
                "confidence": relation.confidence,
                "evidence_source_ids": relation.evidence_source_ids,
                "description": relation.description,
            }
        )
    chunk_by_id = {chunk.id: chunk for chunk in analysis.chunks}
    ordered_ids = sorted(selected_scores, key=lambda key: (-selected_scores[key], key))[:12]
    selected_ids = set(ordered_ids)
    retrieved_chunks = []
    for chunk_id in ordered_ids:
        chunk = chunk_by_id[chunk_id]
        understanding = understanding_by_chunk.get(chunk_id)
        retrieved_chunks.append(
            {
                "chunk_id": chunk.id,
                "section_id": chunk.section_id,
                "text": chunk.text[:1600],
                "summary": understanding.summary if understanding else chunk.text[:320],
                "source_reference_ids": [source.id for source in chunk.source_references],
                "retrieval_score": round(selected_scores[chunk_id], 3),
            }
        )
    context_payload = {
        "retrieval": "seed_chunks_plus_relation_expansion",
        "question": question,
        "seed_chunk_ids": [chunk.id for _, _, chunk in seeds],
        "retrieved_chunks": retrieved_chunks,
        "relation_paths": [
            item
            for item in relation_paths
            if item["source_chunk_id"] in selected_ids and item["target_chunk_id"] in selected_ids
        ][:12],
    }
    artifact = await context.artifact_workspace.write_json(
        "11-evidence-context.json",
        context_payload,
    )
    return CapabilityExecutionResult(
        output={**state, "literature_evidence_context": context_payload},
        artifacts=[artifact],
        metrics={"literature.retrieved_chunks": float(len(retrieved_chunks))},
    )


def _records(value: object) -> list[LiteratureRecord]:
    if not isinstance(value, list):
        raise ValueError("literature catalog items must be a list")
    return [LiteratureRecord.model_validate(item) for item in value]


def _deduplicate_records(records: Iterable[LiteratureRecord]) -> list[LiteratureRecord]:
    seen: set[str] = set()
    result: list[LiteratureRecord] = []
    for record in records:
        identity = (
            record.doi.casefold() if record.doi else record.pmid or _normalized_title(record.title)
        )
        if identity in seen:
            continue
        seen.add(identity)
        result.append(record)
    return result


def _matches_query(record: LiteratureRecord, query: LiteratureQuery) -> bool:
    if query.topic_id and query.topic_id not in record.topic_ids:
        return False
    if query.publication_year and query.publication_year != record.publication_year:
        return False
    search_tokens = _tokens(query.search)
    if not search_tokens:
        return True
    corpus = " ".join(
        [record.title, record.abstract, record.pmid or "", record.doi or "", record.journal]
    )
    return bool(search_tokens & _tokens(corpus))


def _order_records(
    records: list[LiteratureRecord],
    query: LiteratureQuery,
) -> list[LiteratureRecord]:
    if query.sort is LiteratureSort.TITLE:
        return sorted(records, key=lambda item: (item.title.casefold(), item.id))
    if query.sort is LiteratureSort.OLDEST:
        return sorted(records, key=lambda item: (item.publication_year or 0, item.id))
    if query.sort is LiteratureSort.NEWEST:
        return sorted(records, key=lambda item: (-(item.publication_year or 0), item.id))
    search_tokens = _tokens(query.search)
    return sorted(
        records,
        key=lambda item: (
            -len(search_tokens & _tokens(f"{item.title} {item.abstract}")),
            -(item.publication_year or 0),
            item.id,
        ),
    )


def _select_full_text_source(
    record: LiteratureRecord,
    source_id: str | None,
) -> LiteratureFullTextSource | None:
    if source_id:
        return next((item for item in record.full_text_sources if item.id == source_id), None)
    candidates = sorted(
        record.full_text_sources,
        key=lambda item: (item.access.casefold() != "open", item.quality_rank, item.id),
    )
    return candidates[0] if candidates else None


def _required_text(state: JsonObject, field: str) -> str:
    value = state.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


def _tokens(value: str) -> set[str]:
    return {
        token.casefold()
        for token in _TOKEN_PATTERN.findall(value)
        if token.casefold() not in _STOPWORDS
    }


def _normalized_title(value: str) -> str:
    return " ".join(_TOKEN_PATTERN.findall(value.casefold()))
