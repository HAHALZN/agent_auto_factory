"""Bounded PubMed and open-access acquisition capabilities.

This module deliberately separates remote acquisition from the existing
``literature.*`` catalog and paper-analysis capabilities.  It never writes to
an external database, follows only an Unpaywall-supplied open-access PDF URL,
and materializes downloaded bytes into the run artifact workspace.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import ipaddress
import json
import os
import re
from collections.abc import Awaitable, Callable, Iterable, Mapping
from io import BytesIO
from urllib.parse import quote, urlencode, urlparse
from urllib.request import Request, urlopen

from agent_contracts import LiteratureRecord
from agent_contracts.base import JsonObject
from defusedxml import ElementTree  # type: ignore[import-untyped]
from pypdf import PdfReader

from builtin_capabilities.bindings import capability_binding
from builtin_capabilities.runtime import CapabilityExecutionContext, CapabilityExecutionResult

NCBI_EUTILS_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
UNPAYWALL_API_URL = "https://api.unpaywall.org/v2"
MAX_PUBMED_RESULTS = 10_000
MAX_FETCH_PMIDS = 500
MAX_PDF_BYTES = 50 * 1024 * 1024
_SAFE_FILENAME = re.compile(r"[^A-Za-z0-9._-]+")

HttpGet = Callable[[str, float], Awaitable[tuple[bytes, str]]]


@capability_binding("literature.keyword-plan-build")
async def literature_keyword_plan_build(
    context: CapabilityExecutionContext,
    state: JsonObject,
) -> CapabilityExecutionResult:
    """Normalize user-provided keyword rows into independently runnable plans."""
    del context
    rows = state.get("keyword_rows")
    if not isinstance(rows, list) or not rows:
        raise ValueError("keyword_rows must be a non-empty list")
    required_terms = _text_list(state.get("pubmed_required_terms"))
    plans: list[dict[str, object]] = []
    for index, row in enumerate(rows, start=1):
        topic_id, keywords = _keyword_row(row, index)
        clauses = [f'"{term}"[Title/Abstract]' for term in keywords]
        all_terms = [*required_terms, f"({' OR '.join(clauses)})"]
        plans.append(
            {
                "id": f"pubmed-plan-{index}",
                "topic_id": topic_id,
                "keywords": keywords,
                "term": " AND ".join(all_terms),
            }
        )
    return CapabilityExecutionResult(
        output={**state, "pubmed_query_plans": plans},
        metrics={"literature.pubmed_query_plans": float(len(plans))},
    )


@capability_binding("literature.pubmed-search")
async def literature_pubmed_search(
    context: CapabilityExecutionContext,
    state: JsonObject,
    *,
    http_get: HttpGet | None = None,
) -> CapabilityExecutionResult:
    """Search PubMed ESearch and return a bounded, traceable PMID page."""
    del context
    query = _object(state, "pubmed_query")
    term = _required_text(query, "term", max_length=4_000)
    limit = _bounded_int(
        query.get("limit", 100),
        name="pubmed_query.limit",
        upper=MAX_PUBMED_RESULTS,
    )
    params: dict[str, str | int] = {
        "db": "pubmed",
        "term": term,
        "retmode": "xml",
        "retmax": limit,
        "sort": str(query.get("sort") or "relevance"),
        "tool": "agent-auto-factory",
        "email": _entrez_email(state),
    }
    start_date = _optional_text(query.get("start_date"))
    end_date = _optional_text(query.get("end_date"))
    if start_date or end_date:
        params["datetype"] = "pdat"
        if start_date:
            params["mindate"] = start_date
        if end_date:
            params["maxdate"] = end_date
    api_key = _optional_text(state.get("ncbi_api_key")) or os.getenv("NCBI_API_KEY", "")
    if api_key:
        params["api_key"] = api_key
    response = await (http_get or _http_get)(_url(f"{NCBI_EUTILS_URL}/esearch.fcgi", params), 20.0)
    root = _xml(response[0], "PubMed ESearch")
    total = _int_text(root.findtext("Count"))
    pmids = _unique_text(item.text for item in root.findall("./IdList/Id"))
    search = {
        "term": term,
        "total": total,
        "pmids": pmids,
        "returned": len(pmids),
        "limit": limit,
        "start_date": start_date,
        "end_date": end_date,
    }
    return CapabilityExecutionResult(
        output={**state, "pubmed_search": search, "pubmed_pmids": pmids},
        metrics={
            "literature.pubmed_total": float(total),
            "literature.pubmed_returned": float(len(pmids)),
        },
    )


@capability_binding("literature.pubmed-plan-select")
async def literature_pubmed_plan_select(
    context: CapabilityExecutionContext,
    state: JsonObject,
) -> CapabilityExecutionResult:
    """Choose one generated PubMed plan for execution, defaulting to the first."""
    del context
    plans = state.get("pubmed_query_plans")
    if not isinstance(plans, list) or not plans:
        raise ValueError("pubmed_query_plans must be a non-empty list")
    requested = _optional_text(state.get("pubmed_plan_id"))
    plan = (
        next(
            (item for item in plans if isinstance(item, dict) and item.get("id") == requested),
            None,
        )
        if requested
        else plans[0]
    )
    if not isinstance(plan, dict):
        raise ValueError("selected PubMed query plan is invalid")
    _required_text(plan, "term", max_length=4_000)
    return CapabilityExecutionResult(output={**state, "pubmed_query": dict(plan)})


@capability_binding("literature.pubmed-fetch-metadata")
async def literature_pubmed_fetch_metadata(
    context: CapabilityExecutionContext,
    state: JsonObject,
    *,
    http_get: HttpGet | None = None,
) -> CapabilityExecutionResult:
    """Fetch and normalize PubMed article metadata for a bounded PMID set."""
    del context
    raw_pmids = state.get("pubmed_pmids")
    if not isinstance(raw_pmids, list):
        raise ValueError("pubmed_pmids must be a list")
    pmids = _unique_text(raw_pmids)
    if not pmids:
        return CapabilityExecutionResult(output={**state, "pubmed_records": []})
    if len(pmids) > MAX_FETCH_PMIDS:
        raise ValueError(f"pubmed_pmids exceeds the maximum of {MAX_FETCH_PMIDS}")
    params: dict[str, str] = {
        "db": "pubmed",
        "id": ",".join(pmids),
        "retmode": "xml",
        "tool": "agent-auto-factory",
        "email": _entrez_email(state),
    }
    api_key = _optional_text(state.get("ncbi_api_key")) or os.getenv("NCBI_API_KEY", "")
    if api_key:
        params["api_key"] = api_key
    response = await (http_get or _http_get)(_url(f"{NCBI_EUTILS_URL}/efetch.fcgi", params), 30.0)
    root = _xml(response[0], "PubMed EFetch")
    records = [_article_to_record(article) for article in root.findall(".//PubmedArticle")]
    records.extend(_article_to_record(article) for article in root.findall(".//PubmedBookArticle"))
    records = [record for record in records if record is not None]
    return CapabilityExecutionResult(
        output={**state, "pubmed_records": records},
        metrics={"literature.pubmed_metadata_records": float(len(records))},
    )


@capability_binding("literature.catalog-merge")
async def literature_catalog_merge(
    context: CapabilityExecutionContext,
    state: JsonObject,
) -> CapabilityExecutionResult:
    """Merge fetched records into a connector-provided in-memory catalog."""
    del context
    existing = _records(state.get("literature_catalog", []), "literature_catalog")
    fetched = _records(state.get("pubmed_records"), "pubmed_records")
    merged: dict[str, LiteratureRecord] = {}
    for record in [*existing, *fetched]:
        merged[_record_key(record)] = record
    catalog = [item.model_dump(mode="json") for _, item in sorted(merged.items())]
    return CapabilityExecutionResult(
        output={**state, "literature_catalog": catalog},
        metrics={"literature.catalog_records": float(len(catalog))},
    )


@capability_binding("literature.oa-resolve")
async def literature_oa_resolve(
    context: CapabilityExecutionContext,
    state: JsonObject,
    *,
    http_get: HttpGet | None = None,
) -> CapabilityExecutionResult:
    """Find legal OA PDF candidates through Unpaywall without downloading them."""
    del context
    email = _optional_text(state.get("oa_email")) or os.getenv("UNPAYWALL_EMAIL", "")
    if not email:
        raise ValueError("oa_email or UNPAYWALL_EMAIL is required for open-access resolution")
    records = _records(state.get("pubmed_records", state.get("literature_catalog", [])), "records")
    candidates: list[dict[str, object]] = []
    getter = http_get or _http_get
    for record in records:
        if not record.doi:
            continue
        url = _url(
            f"{UNPAYWALL_API_URL}/{quote(record.doi, safe='')}",
            {"email": email},
        )
        payload_bytes, _ = await getter(url, 20.0)
        payload = _json_object(payload_bytes, "Unpaywall response")
        if payload.get("is_oa") is not True:
            continue
        location = _best_oa_location(payload)
        pdf_url = _optional_text(location.get("url_for_pdf"))
        if not pdf_url:
            continue
        _validate_external_url(pdf_url)
        candidates.append(
            {
                "id": f"oa:{record.id}",
                "record_id": record.id,
                "pmid": record.pmid,
                "doi": record.doi,
                "source": "unpaywall",
                "url": pdf_url,
                "license": _optional_text(location.get("license")),
                "host_type": _optional_text(location.get("host_type")),
                "version": _optional_text(location.get("version")),
            }
        )
    return CapabilityExecutionResult(
        output={**state, "oa_candidates": candidates},
        metrics={"literature.oa_candidates": float(len(candidates))},
    )


@capability_binding("literature.oa-download")
async def literature_oa_download(
    context: CapabilityExecutionContext,
    state: JsonObject,
    *,
    http_get: HttpGet | None = None,
) -> CapabilityExecutionResult:
    """Materialize one approved OA candidate into the run artifact workspace."""
    candidate = _object(state, "oa_candidate")
    if candidate.get("source") != "unpaywall":
        raise ValueError("oa_candidate must originate from literature.oa-resolve")
    url = _required_text(candidate, "url", max_length=4_000)
    _validate_external_url(url)
    payload, content_type = await (http_get or _http_get)(url, 60.0)
    if len(payload) > MAX_PDF_BYTES:
        raise ValueError("OA PDF exceeds the 50 MiB download limit")
    if not payload.startswith(b"%PDF-"):
        raise ValueError("OA download is not a PDF")
    filename = _pdf_filename(candidate)
    artifact = await context.artifact_workspace.write_bytes(
        f"literature/oa/{filename}",
        payload,
        content_type="application/pdf",
    )
    artifact_payload: JsonObject = {
        "artifact_id": artifact.artifact_id,
        "filename": filename,
        "content_type": "application/pdf",
        "content_base64": base64.b64encode(payload).decode("ascii"),
    }
    source = {
        "id": str(candidate.get("id") or f"oa:{hashlib.sha256(payload).hexdigest()[:16]}"),
        "source_kind": "artifact",
        "access": "open",
        "quality_rank": 1,
        "paper_source": artifact_payload,
    }
    return CapabilityExecutionResult(
        output={
            **state,
            "artifact_payload": artifact_payload,
            "literature_fulltext_source": source,
            "oa_download": {
                "artifact_id": artifact.artifact_id,
                "sha256": hashlib.sha256(payload).hexdigest(),
                "size_bytes": len(payload),
                "content_type": content_type or "application/pdf",
            },
        },
        artifacts=[artifact],
        metrics={"literature.oa_pdf_bytes": float(len(payload))},
    )


@capability_binding("literature.oa-select")
async def literature_oa_select(
    context: CapabilityExecutionContext,
    state: JsonObject,
) -> CapabilityExecutionResult:
    """Choose one OA candidate, defaulting deterministically to the first."""
    del context
    candidates = state.get("oa_candidates")
    if not isinstance(candidates, list) or not candidates:
        raise ValueError("oa_candidates must be a non-empty list")
    requested = _optional_text(state.get("oa_candidate_id"))
    candidate = (
        next(
            (item for item in candidates if isinstance(item, dict) and item.get("id") == requested),
            None,
        )
        if requested
        else candidates[0]
    )
    if not isinstance(candidate, dict):
        raise ValueError("oa_candidate_id is not present in the available candidates")
    return CapabilityExecutionResult(output={**state, "oa_candidate": dict(candidate)})


@capability_binding("literature.pdf-validate")
async def literature_pdf_validate(
    context: CapabilityExecutionContext,
    state: JsonObject,
) -> CapabilityExecutionResult:
    """Verify a materialized PDF before it reaches the paper-analysis pipeline."""
    del context
    payload = _object(state, "artifact_payload")
    encoded = _required_text(payload, "content_base64", max_length=MAX_PDF_BYTES * 2)
    try:
        content = base64.b64decode(encoded, validate=True)
    except (TypeError, ValueError) as exc:
        raise ValueError("artifact_payload.content_base64 is invalid") from exc
    if not content.startswith(b"%PDF-"):
        raise ValueError("artifact payload is not a PDF")
    try:
        reader = PdfReader(BytesIO(content))
        page_count = len(reader.pages)
    except Exception as exc:
        raise ValueError("artifact payload is an unreadable PDF") from exc
    if page_count < 1:
        raise ValueError("artifact payload has no PDF pages")
    validation = {
        "valid": True,
        "page_count": page_count,
        "size_bytes": len(content),
        "sha256": hashlib.sha256(content).hexdigest(),
    }
    return CapabilityExecutionResult(output={**state, "pdf_validation": validation})


async def _http_get(url: str, timeout_seconds: float) -> tuple[bytes, str]:
    def request() -> tuple[bytes, str]:
        headers = {"User-Agent": "agent-auto-factory-literature/1.0"}
        with urlopen(Request(url, headers=headers), timeout=timeout_seconds) as response:  # noqa: S310
            return response.read(MAX_PDF_BYTES + 1), response.headers.get_content_type()

    return await asyncio.to_thread(request)


def _article_to_record(article: ElementTree.Element) -> dict[str, object] | None:
    pmid = _element_text(article.find("./MedlineCitation/PMID"))
    title = _element_text(article.find("./MedlineCitation/Article/ArticleTitle"))
    if not pmid or not title:
        return None
    abstract_elements = article.findall("./MedlineCitation/Article/Abstract/AbstractText")
    abstract = "\n".join(_element_text(item) for item in abstract_elements).strip()
    journal = _element_text(article.find("./MedlineCitation/Article/Journal/Title"))
    doi = ""
    for identifier in article.findall("./PubmedData/ArticleIdList/ArticleId"):
        if str(identifier.attrib.get("IdType", "")).lower() == "doi":
            doi = _element_text(identifier)
            break
    year = _publication_year(article)
    return LiteratureRecord(
        id=f"pubmed:{pmid}",
        title=title,
        abstract=abstract,
        pmid=pmid,
        doi=doi or None,
        journal=journal,
        publication_year=year,
    ).model_dump(mode="json")


def _publication_year(article: ElementTree.Element) -> int | None:
    candidates = (
        article.findtext("./MedlineCitation/Article/Journal/JournalIssue/PubDate/Year"),
        article.findtext("./MedlineCitation/DateCompleted/Year"),
        article.findtext("./MedlineCitation/Article/Journal/JournalIssue/PubDate/MedlineDate"),
    )
    for candidate in candidates:
        if candidate:
            match = re.search(r"(?:19|20)\d{2}", candidate)
            if match:
                return int(match.group())
    return None


def _best_oa_location(payload: JsonObject) -> JsonObject:
    best = payload.get("best_oa_location")
    if isinstance(best, dict):
        return best
    locations = payload.get("oa_locations")
    if isinstance(locations, list):
        for item in locations:
            if isinstance(item, dict) and _optional_text(item.get("url_for_pdf")):
                return item
    return {}


def _records(value: object, name: str) -> list[LiteratureRecord]:
    if not isinstance(value, list):
        raise ValueError(f"{name} must be a list")
    return [LiteratureRecord.model_validate(item) for item in value]


def _record_key(record: LiteratureRecord) -> str:
    if record.doi:
        return f"doi:{record.doi.lower()}"
    if record.pmid:
        return f"pmid:{record.pmid}"
    return f"id:{record.id}"


def _keyword_row(value: object, index: int) -> tuple[str, list[str]]:
    if isinstance(value, str):
        topic_id = f"topic-{index}"
        raw_keywords: object = value
    elif isinstance(value, dict):
        topic_id = _optional_text(value.get("topic_id")) or f"topic-{index}"
        raw_keywords = value.get("keywords", value.get("primary_keywords", ""))
    else:
        raise ValueError(f"keyword_rows[{index - 1}] must be a string or object")
    keywords = _text_list(raw_keywords)
    if not keywords:
        raise ValueError(f"keyword_rows[{index - 1}] has no keywords")
    return topic_id, keywords


def _text_list(value: object) -> list[str]:
    if isinstance(value, str):
        items: Iterable[object] = re.split(r"[,;\n|]+", value)
    elif isinstance(value, list):
        items = value
    elif value is None:
        return []
    else:
        raise ValueError("keyword values must be a string or list")
    return _unique_text(items)


def _unique_text(values: Iterable[object]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = str(value or "").strip()
        if text and text not in seen:
            seen.add(text)
            result.append(text)
    return result


def _object(state: JsonObject, name: str) -> JsonObject:
    value = state.get(name)
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be an object")
    return value


def _required_text(value: JsonObject, name: str, *, max_length: int) -> str:
    text = _optional_text(value.get(name))
    if not text:
        raise ValueError(f"{name} is required")
    if len(text) > max_length:
        raise ValueError(f"{name} exceeds {max_length} characters")
    return text


def _optional_text(value: object) -> str:
    return str(value or "").strip()


def _bounded_int(value: object, *, name: str, upper: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ValueError(f"{name} must be an integer")
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be an integer") from exc
    if not 1 <= parsed <= upper:
        raise ValueError(f"{name} must be between 1 and {upper}")
    return parsed


def _entrez_email(state: JsonObject) -> str:
    email = _optional_text(state.get("entrez_email")) or os.getenv("ENTREZ_EMAIL", "")
    if not email:
        raise ValueError("entrez_email or ENTREZ_EMAIL is required for PubMed requests")
    return email


def _url(base: str, params: Mapping[str, str | int]) -> str:
    return f"{base}?{urlencode(params)}"


def _xml(payload: bytes, source: str) -> ElementTree.Element:
    try:
        return ElementTree.fromstring(payload)
    except ElementTree.ParseError as exc:
        raise ValueError(f"{source} returned invalid XML") from exc


def _json_object(payload: bytes, source: str) -> JsonObject:
    try:
        value = json.loads(payload)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{source} returned invalid JSON") from exc
    if not isinstance(value, dict):
        raise ValueError(f"{source} must be a JSON object")
    return value


def _element_text(element: ElementTree.Element | None) -> str:
    return "".join(element.itertext()).strip() if element is not None else ""


def _int_text(value: str | None) -> int:
    try:
        return int(value or "0")
    except ValueError as exc:
        raise ValueError("PubMed ESearch returned an invalid result count") from exc


def _pdf_filename(candidate: JsonObject) -> str:
    seed = _optional_text(candidate.get("pmid")) or _optional_text(candidate.get("doi"))
    safe = _SAFE_FILENAME.sub("_", seed).strip("._")[:120] or "open-access-paper"
    return f"{safe}.pdf"


def _validate_external_url(value: str) -> None:
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username:
        raise ValueError("OA PDF URL must be an absolute HTTP(S) URL without credentials")
    host = parsed.hostname
    try:
        address = ipaddress.ip_address(host)
    except ValueError as exc:
        if host.lower() in {"localhost", "localhost.localdomain"}:
            raise ValueError("OA PDF URL must not target localhost") from exc
        return
    if address.is_private or address.is_loopback or address.is_link_local or address.is_reserved:
        raise ValueError("OA PDF URL must not target a private address")
