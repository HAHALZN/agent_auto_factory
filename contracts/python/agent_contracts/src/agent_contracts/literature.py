from __future__ import annotations

from enum import StrEnum

from pydantic import Field, field_validator, model_validator

from agent_contracts.base import JsonObject, StrictModel


class LiteratureSort(StrEnum):
    RELEVANCE = "relevance"
    NEWEST = "newest"
    OLDEST = "oldest"
    TITLE = "title"


class LiteratureFullTextSource(StrictModel):
    """A platform-materialized full-text candidate.

    Capability workers never dereference provider URLs or local paths. The
    connector boundary must materialize validated bytes into ``paper_source``
    before a paper workflow can select it.
    """

    id: str = Field(min_length=1)
    paper_source: JsonObject
    source_kind: str = Field(default="artifact", min_length=1)
    access: str = Field(default="open", min_length=1)
    quality_rank: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def validate_paper_source(self) -> LiteratureFullTextSource:
        filename = self.paper_source.get("filename")
        has_content = bool(self.paper_source.get("content_base64")) or isinstance(
            self.paper_source.get("text"), str
        )
        if not isinstance(filename, str) or not filename.strip():
            raise ValueError("full-text source requires paper_source.filename")
        if not has_content:
            raise ValueError(
                "full-text source requires paper_source.content_base64 or paper_source.text"
            )
        if any(key in self.paper_source for key in ("file_path", "url", "download_url")):
            raise ValueError("full-text source must not expose paths or fetch URLs")
        return self


class LiteratureRecord(StrictModel):
    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    abstract: str = ""
    pmid: str | None = None
    doi: str | None = None
    journal: str = ""
    publication_year: int | None = Field(default=None, ge=1000, le=9999)
    topic_ids: list[str] = Field(default_factory=list)
    full_text_sources: list[LiteratureFullTextSource] = Field(default_factory=list)

    @field_validator("pmid", "doi", mode="before")
    @classmethod
    def normalize_optional_identifier(cls, value: object) -> str | None:
        normalized = str(value or "").strip()
        return normalized or None


class LiteratureQuery(StrictModel):
    topic_id: str | None = None
    search: str = Field(default="", max_length=500)
    publication_year: int | None = Field(default=None, ge=1000, le=9999)
    sort: LiteratureSort = LiteratureSort.RELEVANCE
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)


class LiteratureSelection(StrictModel):
    record_id: str = Field(min_length=1)
    full_text_source_id: str | None = None
