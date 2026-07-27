from __future__ import annotations

import pytest
from agent_contracts import LiteratureRecord
from algorithm_core import (
    AlgorithmExecutionContext,
    AlgorithmManifestValidator,
    CapabilityCatalog,
    build_literature_paper_manifest,
)
from algorithm_core.handlers import RunSolutionHandler
from builtin_capabilities.catalog import builtin_manifests
from builtin_capabilities.literature import (
    literature_catalog_query,
    literature_evidence_retrieve,
    literature_fulltext_resolve,
)
from builtin_capabilities.runtime import (
    CapabilityExecutionContext,
    MemoryWorkspaceArtifactStore,
)

PAPER_TEXT = """Traceable Literature Workflow
Ada Researcher
2025

Abstract

This paper studies traceable downstream processing.

1 Methods

The method records source evidence for every reported finding.

2 Results

The results show improved evidence coverage for the literature workflow.

3 Conclusion

Traceable evidence improves review quality.
"""


def _catalog() -> list[dict[str, object]]:
    return [
        {
            "id": "paper-primary",
            "title": "Traceable Literature Workflow",
            "abstract": "Evidence coverage for downstream processing.",
            "pmid": "1001",
            "doi": "10.1000/traceable",
            "journal": "Journal of Evidence",
            "publication_year": 2025,
            "topic_ids": ["downstream"],
            "full_text_sources": [
                {
                    "id": "source-preprint",
                    "source_kind": "artifact",
                    "access": "open",
                    "quality_rank": 2,
                    "paper_source": {
                        "filename": "traceable-preprint.md",
                        "text": PAPER_TEXT,
                    },
                },
                {
                    "id": "source-publisher",
                    "source_kind": "artifact",
                    "access": "open",
                    "quality_rank": 1,
                    "paper_source": {
                        "filename": "traceable-publisher.md",
                        "text": PAPER_TEXT,
                    },
                },
            ],
        },
        {
            "id": "paper-duplicate",
            "title": "Duplicate Traceable Record",
            "doi": "10.1000/traceable",
            "publication_year": 2024,
            "topic_ids": ["downstream"],
        },
        {
            "id": "paper-other-topic",
            "title": "Unrelated Upstream Study",
            "abstract": "Upstream cultivation only.",
            "publication_year": 2026,
            "topic_ids": ["upstream"],
        },
    ]


def _context(run_id: str) -> CapabilityExecutionContext:
    return CapabilityExecutionContext(
        workspace_id="workspace-a",
        run_id=run_id,
        invocation_id=f"invoke-{run_id}",
        artifact_workspace=MemoryWorkspaceArtifactStore("workspace-a", run_id),
    )


def test_fulltext_contract_rejects_paths_and_fetch_urls() -> None:
    with pytest.raises(ValueError, match="must not expose paths or fetch URLs"):
        LiteratureRecord.model_validate(
            {
                "id": "unsafe-record",
                "title": "Unsafe source",
                "full_text_sources": [
                    {
                        "id": "unsafe-source",
                        "paper_source": {
                            "filename": "unsafe.pdf",
                            "text": "content",
                            "download_url": "https://untrusted.example/paper.pdf",
                        },
                    }
                ],
            }
        )


@pytest.mark.asyncio
async def test_catalog_query_deduplicates_filters_and_paginates() -> None:
    result = await literature_catalog_query(
        _context("catalog-query"),
        {
            "literature_catalog": _catalog(),
            "literature_query": {
                "topic_id": "downstream",
                "search": "traceable evidence",
                "sort": "newest",
                "page": 1,
                "page_size": 10,
            },
            "literature_selection": {"record_id": "paper-primary"},
        },
    )

    page = result.output["literature_page"]
    assert page["total"] == 1
    assert [item["id"] for item in page["items"]] == ["paper-primary"]
    assert page["available_years"] == [2025]


@pytest.mark.asyncio
async def test_fulltext_resolve_prefers_open_best_ranked_materialized_source() -> None:
    page_result = await literature_catalog_query(
        _context("fulltext-page"),
        {
            "literature_catalog": _catalog(),
            "literature_query": {"topic_id": "downstream"},
            "literature_selection": {"record_id": "paper-primary"},
        },
    )
    result = await literature_fulltext_resolve(
        _context("fulltext-resolve"),
        {
            "literature_page": page_result.output["literature_page"],
            "literature_selection": {"record_id": "paper-primary"},
        },
    )

    assert result.output["literature_fulltext_source"]["id"] == "source-publisher"
    assert result.output["artifact_payload"]["filename"] == "traceable-publisher.md"
    assert "url" not in result.output["artifact_payload"]
    assert "file_path" not in result.output["artifact_payload"]


@pytest.mark.asyncio
async def test_literature_manifest_runs_into_paper_analysis_and_retrieves_evidence() -> None:
    catalog = CapabilityCatalog(builtin_manifests())
    manifest = build_literature_paper_manifest(catalog)
    AlgorithmManifestValidator(catalog).validate(manifest)

    result = await RunSolutionHandler(catalog=catalog).execute(
        AlgorithmExecutionContext(
            algorithm_task_id="literature-paper-run",
            trace_id="literature-paper-run",
            workspace_id="workspace-a",
            artifact_workspace=MemoryWorkspaceArtifactStore("workspace-a", "literature-paper-run"),
        ),
        {
            "kind": "RUN_SOLUTION",
            "manifest": manifest.model_dump(mode="json"),
            "entrypoint": "main",
            "input": {
                "literature_catalog": _catalog(),
                "literature_query": {"topic_id": "downstream", "search": "traceable"},
                "literature_selection": {"record_id": "paper-primary"},
            },
        },
    )

    evidence = await literature_evidence_retrieve(
        _context("evidence-retrieve"),
        {
            "structured_paper_analysis": result.output,
            "literature_question": "Which method improved evidence coverage?",
        },
    )
    context = evidence.output["literature_evidence_context"]
    assert result.output["identity"]["title"] == "Traceable Literature Workflow"
    assert context["retrieved_chunks"]
    assert context["seed_chunk_ids"]
