from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import Field, model_validator

from agent_contracts.base import JsonObject, Sha256, StrictModel


class PaperAnalysisDepth(StrEnum):
    COMPACT = "compact"
    STANDARD = "standard"
    DEEP = "deep"


class GeneratorInfo(StrictModel):
    generator: Literal["deterministic", "model", "model_fallback"]
    resource_id: str | None = None
    resource_version: str | None = None
    resource_sha256: Sha256 | None = None
    model: str | None = None
    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    warnings: list[str] = Field(default_factory=list)


class SourceReference(StrictModel):
    id: str = Field(min_length=1)
    document_id: str = Field(min_length=1)
    content_unit_id: str | None = None
    section_id: str | None = None
    chunk_id: str | None = None
    page_number: int | None = Field(default=None, ge=1)
    quote: str = ""
    start_offset: int | None = Field(default=None, ge=0)
    end_offset: int | None = Field(default=None, ge=0)
    metadata: JsonObject = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_offsets(self) -> SourceReference:
        if (
            self.start_offset is not None
            and self.end_offset is not None
            and self.end_offset < self.start_offset
        ):
            raise ValueError("end_offset must not precede start_offset")
        return self


class PaperDocumentIdentity(StrictModel):
    document_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    authors: list[str] = Field(default_factory=list)
    doi: str | None = None
    publication_year: int | None = Field(default=None, ge=1000, le=9999)
    source_artifact_id: str = Field(min_length=1)
    content_sha256: Sha256
    language: str = "en"


class RawContentUnit(StrictModel):
    id: str = Field(min_length=1)
    document_id: str = Field(min_length=1)
    kind: Literal["title", "heading", "paragraph", "table", "figure", "formula", "reference"]
    text: str = ""
    ordinal: int = Field(ge=0)
    page_number: int | None = Field(default=None, ge=1)
    source: SourceReference
    metadata: JsonObject = Field(default_factory=dict)


class PaperSection(StrictModel):
    id: str = Field(min_length=1)
    document_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    level: int = Field(default=1, ge=1, le=10)
    ordinal: int = Field(ge=0)
    parent_id: str | None = None
    content_unit_ids: list[str] = Field(default_factory=list)
    metadata: JsonObject = Field(default_factory=dict)


class PaperChunk(StrictModel):
    id: str = Field(min_length=1)
    document_id: str = Field(min_length=1)
    section_id: str = Field(min_length=1)
    ordinal: int = Field(ge=0)
    text: str = Field(min_length=1)
    source_unit_ids: list[str] = Field(min_length=1)
    source_references: list[SourceReference] = Field(min_length=1)
    token_count: int = Field(default=0, ge=0)


class ChunkUnderstanding(StrictModel):
    chunk_id: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    concepts: list[str] = Field(default_factory=list)
    claims: list[str] = Field(default_factory=list)
    methods: list[str] = Field(default_factory=list)
    entities: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0, le=1)
    generator: GeneratorInfo


class ChunkRelation(StrictModel):
    id: str = Field(min_length=1)
    source_chunk_id: str = Field(min_length=1)
    target_chunk_id: str = Field(min_length=1)
    relation_type: Literal[
        "supports",
        "contradicts",
        "extends",
        "uses",
        "compares",
        "precedes",
        "related",
    ]
    description: str = ""
    confidence: float = Field(ge=0, le=1)
    evidence_source_ids: list[str] = Field(default_factory=list)
    generator: GeneratorInfo


class EvidenceLink(StrictModel):
    id: str = Field(min_length=1)
    source_reference_id: str = Field(min_length=1)
    target_id: str = Field(min_length=1)
    relation: Literal["supports", "contradicts", "mentions", "derived_from"]
    quote: str = ""
    confidence: float = Field(ge=0, le=1)


class ExtractionUnit(StrictModel):
    id: str = Field(min_length=1)
    field_name: str = Field(min_length=1)
    value: object
    value_type: str = Field(min_length=1)
    confidence: float = Field(ge=0, le=1)
    evidence_link_ids: list[str] = Field(default_factory=list, max_length=3)
    review_required: bool = False
    generator: GeneratorInfo


class KnowledgeStatement(StrictModel):
    id: str = Field(min_length=1)
    statement: str = Field(min_length=1)
    kind: Literal["claim", "finding", "method", "limitation", "definition", "recommendation"]
    confidence: float = Field(ge=0, le=1)
    evidence_link_ids: list[str] = Field(default_factory=list, max_length=3)
    qualifiers: JsonObject = Field(default_factory=dict)
    generator: GeneratorInfo


class LineageNode(StrictModel):
    id: str = Field(min_length=1)
    kind: Literal[
        "document",
        "content_unit",
        "section",
        "chunk",
        "understanding",
        "relation",
        "extraction",
        "evidence",
        "knowledge",
        "analysis",
        "artifact",
    ]
    label: str = ""
    digest: Sha256 | None = None
    metadata: JsonObject = Field(default_factory=dict)


class LineageEdge(StrictModel):
    source: str = Field(min_length=1)
    target: str = Field(min_length=1)
    relation: Literal[
        "contains",
        "derived_from",
        "supports",
        "contradicts",
        "generated",
        "exported_as",
    ]


class LineageDag(StrictModel):
    nodes: list[LineageNode] = Field(default_factory=list)
    edges: list[LineageEdge] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_dag(self) -> LineageDag:
        node_ids = [node.id for node in self.nodes]
        if len(node_ids) != len(set(node_ids)):
            raise ValueError("lineage node ids must be unique")
        known = set(node_ids)
        adjacency: dict[str, set[str]] = {node_id: set() for node_id in known}
        for edge in self.edges:
            if edge.source not in known or edge.target not in known:
                raise ValueError("lineage edge references an unknown node")
            if edge.source == edge.target:
                raise ValueError("lineage self edges are not allowed")
            adjacency[edge.source].add(edge.target)
        temporary: set[str] = set()
        permanent: set[str] = set()

        def visit(node_id: str) -> None:
            if node_id in permanent:
                return
            if node_id in temporary:
                raise ValueError(f"lineage graph contains a cycle at {node_id}")
            temporary.add(node_id)
            for target in sorted(adjacency[node_id]):
                visit(target)
            temporary.remove(node_id)
            permanent.add(node_id)

        for node_id in sorted(known):
            visit(node_id)
        return self


class PaperQualityIssue(StrictModel):
    code: str = Field(min_length=1)
    message: str = Field(min_length=1)
    severity: Literal["info", "warning", "error"]
    related_ids: list[str] = Field(default_factory=list)


class PaperQualityReport(StrictModel):
    passed: bool
    coverage: float = Field(ge=0, le=1)
    evidence_coverage: float = Field(ge=0, le=1)
    low_confidence_count: int = Field(default=0, ge=0)
    review_required_count: int = Field(default=0, ge=0)
    issues: list[PaperQualityIssue] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class StructuredPaperAnalysis(StrictModel):
    schema_version: Literal["paper.analysis.v1"] = "paper.analysis.v1"
    identity: PaperDocumentIdentity
    sections: list[PaperSection]
    chunks: list[PaperChunk]
    understandings: list[ChunkUnderstanding]
    section_analyses: list[JsonObject] = Field(default_factory=list)
    relations: list[ChunkRelation]
    extractions: list[ExtractionUnit]
    evidence_links: list[EvidenceLink]
    knowledge: list[KnowledgeStatement]
    lineage: LineageDag
    quality: PaperQualityReport
    summary: str
    generator: GeneratorInfo
    warnings: list[str] = Field(default_factory=list)
    deterministic_digest: Sha256


class PaperAnalysisConfig(StrictModel):
    analysis_goal: str = Field(
        default="Produce a traceable structured analysis of the paper",
        min_length=1,
    )
    output_language: str = Field(default="en", min_length=2, max_length=20)
    analysis_depth: PaperAnalysisDepth = PaperAnalysisDepth.STANDARD
    enable_block_llm: bool = True
    enable_section_llm: bool = True
    enable_relation_llm: bool = True
    enable_knowledge_llm: bool = True
    confidence_threshold: float = Field(default=0.65, ge=0, le=1)
    max_evidence_links: int = Field(default=3, ge=1, le=3)

    @model_validator(mode="before")
    @classmethod
    def accept_legacy_field_names(cls, data: object) -> object:
        if not isinstance(data, dict):
            return data
        normalized = dict(data)
        for legacy, current in (
            ("goal", "analysis_goal"),
            ("language", "output_language"),
            ("depth", "analysis_depth"),
        ):
            if legacy in normalized and current not in normalized:
                normalized[current] = normalized.pop(legacy)
        return normalized

    @property
    def goal(self) -> str:
        return self.analysis_goal

    @property
    def language(self) -> str:
        return self.output_language

    @property
    def depth(self) -> PaperAnalysisDepth:
        return self.analysis_depth
