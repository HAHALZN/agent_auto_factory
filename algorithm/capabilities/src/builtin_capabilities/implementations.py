"""Immutable deployment-side implementation closure for builtin Providers."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from types import MappingProxyType
from typing import Any

Binding = Callable[..., Awaitable[Any]]


def implementations() -> Mapping[str, Binding]:
    from builtin_capabilities.files import (
        bind_artifact,
        extract_document_text,
        inspect_artifact,
        inspect_file,
    )
    from builtin_capabilities.literature import (
        literature_catalog_query,
        literature_evidence_retrieve,
        literature_fulltext_resolve,
        literature_record_select,
    )
    from builtin_capabilities.literature_acquisition import (
        literature_catalog_merge,
        literature_keyword_plan_build,
        literature_oa_download,
        literature_oa_resolve,
        literature_oa_select,
        literature_pdf_validate,
        literature_pubmed_fetch_metadata,
        literature_pubmed_plan_select,
        literature_pubmed_search,
    )
    from builtin_capabilities.paper import (
        paper_chunk_understand,
        paper_export,
        paper_extraction_build,
        paper_graph_build,
        paper_knowledge_build,
        paper_normalize,
        paper_relation_analyze,
        paper_section_analyze,
        paper_section_synthesize,
        paper_structure_parse,
        paper_synthesize,
    )
    from builtin_capabilities.runtime_adapters import (
        evaluate_rule_assertions,
        evaluate_schema_validity,
        structured_generate,
    )

    return MappingProxyType(
        {
            "artifact.bind": bind_artifact,
            "artifact.inspect": inspect_artifact,
            "document.extract": extract_document_text,
            "literature.catalog-query": literature_catalog_query,
            "literature.record-select": literature_record_select,
            "literature.fulltext-resolve": literature_fulltext_resolve,
            "literature.evidence-retrieve": literature_evidence_retrieve,
            "literature.keyword-plan-build": literature_keyword_plan_build,
            "literature.pubmed-plan-select": literature_pubmed_plan_select,
            "literature.pubmed-search": literature_pubmed_search,
            "literature.pubmed-fetch-metadata": literature_pubmed_fetch_metadata,
            "literature.catalog-merge": literature_catalog_merge,
            "literature.oa-resolve": literature_oa_resolve,
            "literature.oa-select": literature_oa_select,
            "literature.oa-download": literature_oa_download,
            "literature.pdf-validate": literature_pdf_validate,
            "file.inspect": inspect_file,
            "document.text-extract": extract_document_text,
            "llm.structured-generate": structured_generate,
            "evaluation.schema-validity": evaluate_schema_validity,
            "evaluation.rule-assertion": evaluate_rule_assertions,
            "paper.normalize": paper_normalize,
            "paper.structure-parse": paper_structure_parse,
            "paper.chunk-understand": paper_chunk_understand,
            "paper.section-analyze": paper_section_analyze,
            "paper.section-synthesize": paper_section_synthesize,
            "paper.relation-analyze": paper_relation_analyze,
            "paper.extraction-build": paper_extraction_build,
            "paper.knowledge-build": paper_knowledge_build,
            "paper.graph-build": paper_graph_build,
            "paper.synthesize": paper_synthesize,
            "paper.export": paper_export,
        }
    )
