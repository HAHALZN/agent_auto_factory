# Governed literature acquisition

The paper-analysis sandbox already contains the paper-internal atoms: secure
artifact processing, parsing, structure, semantic understanding, extraction,
evidence, lineage, synthesis, and export. This extension adds the missing
library-to-paper boundary without importing PamiAgent's local SQLite database,
filesystem paths, or HTTP clients into the Algorithm worker.

The resulting composition is:

```text
connector materializes records and full-text artifacts
  -> literature.catalog-query
  -> literature.fulltext-resolve
  -> artifact.bind
  -> artifact.inspect
  -> document.extract
  -> existing fixed paper analysis chain
  -> literature.evidence-retrieve (optional post-analysis read path)
```

`literature.catalog-query` is a deterministic read-model operation. It accepts
a connector-provided `literature_catalog`, removes duplicate DOI/PMID/title
records, filters by topic/year/query, ranks records, and returns a bounded
page. It does not query a database or remote provider.

`literature.fulltext-resolve` selects an explicitly chosen record and one
already materialized full-text source. A source must contain the same managed
`paper_source` payload that the artifact boundary accepts. Paths and download
URLs are rejected, so a workflow cannot turn user input into a server-side
request or read arbitrary files.

`literature.evidence-retrieve` is a deterministic Graph-RAG read atom. It
scores chunks from a validated `StructuredPaperAnalysis`, expands direct
grounded relations, and returns no more than twelve source-linked chunks. A
separate answer-generation capability may consume this context later, but must
remain model-governed and may not replace evidence retrieval.

The platform connector is responsible for PubMed/Europe PMC/Crossref queries,
provider rate limits, open-access policy, downloads, malware scanning, and
uploading validated content into the workspace artifact store. Those are
external integration concerns rather than Algorithm Worker responsibilities.
Before enabling a live connector, add a provider allowlist, per-provider
idempotency key, request audit record, rate-limit policy, content-size limit,
and ownership/access-right validation. The Algorithm manifest is then built by
`build_literature_paper_manifest`; it starts only after the connector has
materialized the candidate list and full-text payload.
