# Paper analysis sandbox

The paper workflow is a native Agent Auto Factory solution. PamiAgent commit
`b765f9d9d425f7c0528d5e57b3a254bc378a1371` is a read-only behavior baseline and
is not copied into the image or imported at runtime.

The standard solution starts with three reusable document atoms, then composes
the paper-specific analysis capabilities:

```text
artifact.bind
  -> artifact.inspect
  -> document.extract
  -> paper.normalize
  -> paper.structure-parse
       ├─> paper.relation-analyze ──────────────────────┐
       └─> paper.chunk-understand                       │
             ├─> paper.section-analyze ─────────────┐   │
             └─> paper.extraction-build             │   │
                   -> paper.knowledge-build ───────> paper.graph-build
                                                    └─> paper.synthesize
                                                          -> paper.export
```

`artifact.bind` creates an execution-scoped reference with a SHA-256 digest;
`artifact.inspect` validates the file signature and supported type; and
`document.extract` emits reusable full text, page boundaries, tables, hashes,
warnings, and extraction metadata. `paper.normalize` consumes that structure and
does not decode or parse the uploaded file again. Any future document workflow can
compose the same three atoms without copying paper-specific code.
`document_preparation`, `paper_normalization`, and
`result_delivery` are fixed boundary blocks.
`semantic_analysis` and `knowledge_evidence` can be customized or used inside a
bounded adaptive block. Relation analysis runs in parallel with chunk understanding;
section analysis and evidence extraction run in parallel after chunk understanding.
Call `build_standard_paper_manifest(..., parallel_analysis=False)` when a deployment
prefers the equivalent fully sequential DAG.
Parsing and export cannot be placed inside a dynamic
planner. Every model-dependent stage has a deterministic fallback; invalid
model output and confidence below the configured threshold are recorded in
warnings and provenance instead of silently entering the knowledge package.
PDF, DOCX, Markdown, and UTF-8 text sources are accepted. A valid scanned PDF
without an extractable text layer produces an explicit OCR-required degraded
record rather than an untraceable result; malformed PDF and DOCX containers are
rejected.

The public paper configuration fields are `analysis_goal`, `output_language`,
`analysis_depth`, the four model enable switches, `confidence_threshold`, and
`max_evidence_links`. Legacy `goal`, `language`, and `depth` values remain
read-compatible but are never emitted into a new manifest.

The test sandbox can be executed without infrastructure:

```bash
uv run pytest algorithm/tests/test_paper_sandbox.py -q
```

It proves the fixed chain, PDF/DOCX/scanned-PDF handling, typed source offsets,
one-to-three evidence links, review flags, lineage DAG validity, deterministic
digest, model and MinerU fallback, artifact path confinement, database payload
compaction, resource closure, all four customization classifications, customer
rule-version proposal, and cross-block second confirmation.

With Compose running, create a paper-oriented design whose input schema requires
`paper_source` and whose output requires `result`, apply the generated proposal,
then either paste a source payload for a lightweight text test, or upload one
`.pdf`, `.docx`, `.txt`, `.md`, or `.json` file in the sandbox. Upload mode
stores the object in Runtime, sends only its `ArtifactRef` to Builder, and
hydrates bytes only inside the Algorithm Worker. The text form is:

```json
{
  "entrypoint": "main",
  "input": {
    "paper_source": {
      "artifact_id": "paper-demo",
      "filename": "paper.md",
      "content_type": "text/markdown",
      "content_base64": "<base64 encoded UTF-8 paper>"
    }
  }
}
```

The browser calls only Builder and Business Task APIs. Algorithm workers write
intermediate and exported objects under
`workspaces/{workspace_id}/runs/{run_id}/paper/`. Production uses the configured
S3-compatible object store; tests use isolated in-memory or temporary stores.
The database records only bounded state summaries, counts, stable digests, and
artifact descriptors for paper work. The complete analysis is the immutable
`paper-analysis.json` artifact; the lineage view is also published as
`paper-lineage.svg`.

Customer customization is always proposed before it is applied. Configuration
changes are restricted to JSON pointers declared by the capability manifest.
Composition can only use visible locked capabilities. Workspace prompt, policy,
schema, knowledge, or model changes create a resource draft; a
`CapabilityMaintainer` or `PlatformAdmin` must approve it before the proposal can
be applied. A missing capability produces `CAPABILITY_GAP` and never a fake
placeholder node. Customer resource versions are content-addressed SemVer values
such as `1.0.0+1a2b3c4d5e6f`; approving the same content is idempotent, while new
content creates a new immutable version.
