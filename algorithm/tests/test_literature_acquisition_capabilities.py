from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import pytest
from builtin_capabilities.definitions import builtin_definitions
from builtin_capabilities.literature import literature_record_select
from builtin_capabilities.literature_acquisition import (
    literature_catalog_merge,
    literature_keyword_plan_build,
    literature_oa_resolve,
    literature_oa_select,
    literature_pubmed_fetch_metadata,
    literature_pubmed_plan_select,
    literature_pubmed_search,
)
from builtin_capabilities.runtime import CapabilityExecutionContext, MemoryWorkspaceArtifactStore


def _context(run_id: str) -> CapabilityExecutionContext:
    return CapabilityExecutionContext(
        workspace_id="workspace-a",
        run_id=run_id,
        invocation_id=f"invoke-{run_id}",
        artifact_workspace=MemoryWorkspaceArtifactStore("workspace-a", run_id),
    )


@pytest.mark.asyncio
async def test_keyword_plan_builds_independent_pubmed_queries() -> None:
    result = await literature_keyword_plan_build(
        _context("keyword-plan"),
        {
            "pubmed_required_terms": ["antibody"],
            "keyword_rows": [
                {"topic_id": "purification", "primary_keywords": "chromatography; filtration"},
                "formulation, stability",
            ],
        },
    )

    plans = result.output["pubmed_query_plans"]
    assert len(plans) == 2
    assert plans[0]["topic_id"] == "purification"
    assert plans[0]["term"] == (
        'antibody AND ("chromatography"[Title/Abstract] OR "filtration"[Title/Abstract])'
    )
    assert plans[1]["topic_id"] == "topic-2"


@pytest.mark.asyncio
async def test_generated_candidate_lists_have_deterministic_default_selection() -> None:
    pubmed = await literature_pubmed_plan_select(
        _context("pubmed-plan-select"),
        {
            "pubmed_query_plans": [
                {"id": "plan-1", "term": "antibody"},
                {"id": "plan-2", "term": "vaccine"},
            ]
        },
    )
    oa = await literature_oa_select(
        _context("oa-select"),
        {
            "oa_candidates": [
                {"id": "oa-1", "source": "unpaywall", "url": "https://example.org/1.pdf"},
                {"id": "oa-2", "source": "unpaywall", "url": "https://example.org/2.pdf"},
            ]
        },
    )
    record = await literature_record_select(
        _context("record-select"),
        {
            "literature_page": {
                "items": [
                    {"id": "paper-1", "title": "First paper"},
                    {"id": "paper-2", "title": "Second paper"},
                ]
            }
        },
    )

    assert pubmed.output["pubmed_query"]["id"] == "plan-1"
    assert oa.output["oa_candidate"]["id"] == "oa-1"
    assert record.output["literature_selection"]["record_id"] == "paper-1"


@pytest.mark.asyncio
async def test_pubmed_search_fetch_and_merge_use_normalized_records() -> None:
    async def fake_http_get(url: str, timeout_seconds: float) -> tuple[bytes, str]:
        del timeout_seconds
        path = urlparse(url).path
        if path.endswith("esearch.fcgi"):
            assert parse_qs(urlparse(url).query)["term"] == ["antibody"]
            return (
                b"<eSearchResult><Count>2</Count><IdList><Id>101</Id><Id>102</Id></IdList></eSearchResult>",
                "application/xml",
            )
        assert path.endswith("efetch.fcgi")
        return (
            b"""
            <PubmedArticleSet>
              <PubmedArticle>
                    <MedlineCitation><PMID>101</PMID><Article>
                      <ArticleTitle>Traceable antibody study</ArticleTitle>
                  <Abstract><AbstractText>Grounded abstract.</AbstractText></Abstract>
                      <Journal><JournalIssue><PubDate><Year>2025</Year></PubDate></JournalIssue>
                        <Title>Journal A</Title>
                      </Journal>
                </Article></MedlineCitation>
                    <PubmedData><ArticleIdList>
                      <ArticleId IdType='doi'>10.1000/TRACE</ArticleId>
                    </ArticleIdList></PubmedData>
              </PubmedArticle>
            </PubmedArticleSet>
            """,
            "application/xml",
        )

    searched = await literature_pubmed_search(
        _context("pubmed-search"),
        {"entrez_email": "research@example.com", "pubmed_query": {"term": "antibody", "limit": 10}},
        http_get=fake_http_get,
    )
    fetched = await literature_pubmed_fetch_metadata(
        _context("pubmed-fetch"),
        {"entrez_email": "research@example.com", "pubmed_pmids": searched.output["pubmed_pmids"]},
        http_get=fake_http_get,
    )
    merged = await literature_catalog_merge(
        _context("catalog-merge"),
        {
            "literature_catalog": [
                {"id": "old", "title": "Old duplicate", "doi": "10.1000/trace"},
            ],
            "pubmed_records": fetched.output["pubmed_records"],
        },
    )

    assert searched.output["pubmed_search"]["total"] == 2
    record = fetched.output["pubmed_records"][0]
    assert record["pmid"] == "101"
    assert record["publication_year"] == 2025
    assert merged.output["literature_catalog"] == [record]


@pytest.mark.asyncio
async def test_oa_resolution_only_returns_unpaywall_pdf_candidates() -> None:
    async def fake_http_get(url: str, timeout_seconds: float) -> tuple[bytes, str]:
        del timeout_seconds
        assert "api.unpaywall.org" in url
        return (
            (
                b'{"is_oa": true, "best_oa_location": '
                b'{"url_for_pdf": "https://example.org/paper.pdf", '
                b'"license": "cc-by", "host_type": "repository", '
                b'"version": "publishedVersion"}}'
            ),
            "application/json",
        )

    result = await literature_oa_resolve(
        _context("oa-resolve"),
        {
            "oa_email": "research@example.com",
            "pubmed_records": [
                {"id": "pubmed:101", "title": "OA paper", "pmid": "101", "doi": "10.1000/oa"}
            ],
        },
        http_get=fake_http_get,
    )

    assert result.output["oa_candidates"] == [
        {
            "id": "oa:pubmed:101",
            "record_id": "pubmed:101",
            "pmid": "101",
            "doi": "10.1000/oa",
            "source": "unpaywall",
            "url": "https://example.org/paper.pdf",
            "license": "cc-by",
            "host_type": "repository",
            "version": "publishedVersion",
        }
    ]


def test_pubmed_acquisition_capabilities_are_published() -> None:
    identifiers = {manifest.id for manifest in builtin_definitions()}
    assert {
        "literature.keyword-plan-build",
        "literature.pubmed-search",
        "literature.pubmed-fetch-metadata",
        "literature.catalog-merge",
        "literature.oa-resolve",
        "literature.oa-download",
        "literature.pdf-validate",
        "literature.pubmed-plan-select",
        "literature.oa-select",
        "literature.record-select",
    }.issubset(identifiers)


def test_runtime_inputs_publish_type_role_widget_examples_and_defaults() -> None:
    manifests = {manifest.id: manifest for manifest in builtin_definitions()}
    query = manifests["literature.pubmed-search"].input_schema["properties"]["pubmed_query"]
    document = manifests["paper.normalize"].input_schema["properties"]["document_content"]

    assert query["type"] == "object"
    assert query["x-input-role"] == "runtime_business"
    assert query["x-widget"] == "pubmed_query"
    assert query["default"]["limit"] == 20
    assert query["examples"][0]["term"] == "large language model"
    assert document["x-input-role"] == "upstream"


def test_internal_dynamic_control_is_not_published_as_an_atomic_capability() -> None:
    identifiers = {manifest.id for manifest in builtin_definitions()}

    assert "control.dynamic-agent" not in identifiers


def test_builtin_capability_schemas_publish_localized_field_metadata() -> None:
    manifests = {manifest.id: manifest for manifest in builtin_definitions()}
    evidence = manifests["literature.evidence-retrieve"]
    fulltext = manifests["literature.fulltext-resolve"]

    evidence_field = evidence.output_schema["properties"]["literature_evidence_context"]
    internal_field = fulltext.output_schema["properties"]["artifact_payload"]
    assert evidence_field["title"] == "论文证据上下文"
    assert evidence_field["x-output-role"] == "deliverable"
    assert internal_field["title"] == "内部文件内容"
    assert internal_field["x-output-role"] == "intermediate"
