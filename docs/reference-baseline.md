# Reference behavior baseline

The MRONJ compatibility baseline is the read-only repository
`/home/zhongnan/workspace/ai_agent` at commit:

```text
b765f9d9d425f7c0528d5e57b3a254bc378a1371
```

The baseline sources are limited to:

- MRONJ patient profile, validation, scoring, classification, and result behavior.
- The two contract-driven text and record execution paths.
- Degraded behavior when an LLM is unavailable.
- Capability planning based on `requires`, `provides`, and worker allowlists.
- De-identified examples asserted by the reference MRONJ tests.
- Paper-analysis contracts, parser fallbacks, chunk/section/relation analysis,
  extraction, evidence-bounded knowledge, lineage DAG, synthesis, and export behavior.
- The reference planner's allowlist, forbidden-capability, missing-information,
  and bounded-preview validation semantics.

The pinned Git object was verified directly with:

```bash
git -C /home/zhongnan/workspace/ai_agent show \
  b765f9d9d425f7c0528d5e57b3a254bc378a1371:PamiAgent/tests/test_mronj_domain.py
```

The reference files used for behavior extraction are `contracts.py`,
`impl/drug_classifier.py`, `impl/profile_parser.py`, `impl/profile_validator.py`,
`impl/risk_scorer.py`, `knowledge/risk_factors.py`, and
`tests/test_mronj_domain.py` below `PamiAgent/app/domains/mronj`. The current
working tree of the reference repository is not trusted as evidence; only Git
objects at the pinned commit are read.

For paper analysis, the reviewed baseline files are
`PamiAgent/app/domains/paper_analysis/contracts.py`,
`PamiAgent/app/domains/paper_analysis/tasks.py`,
`PamiAgent/app/domains/paper_analysis/flow.py`,
`PamiAgent/app/domains/paper_analysis/planner.py`,
`PamiAgent/app/domains/paper_analysis/plan_validator.py`,
`PamiAgent/app/domains/paper_analysis/skill.yaml`, and the corresponding
`PamiAgent/tests/test_paper_analysis*.py` files. Their behavior was rebuilt
against the current contracts and execution context; no baseline module,
Prefect flow, local directory, SQLite database, Redis key, API, or UI is imported.

The independent fixtures and reviewed resources currently have these hashes:

```text
ff800468f3d9c0cdc13065a9904fa586572e640c6d059627cf23b514809bc4ec  tests/fixtures/mronj/golden-cases.v1.json
63fbfc223d563adaf8656817ea6fc88bc35c4ab9f93a1361d16763d9dd13689f  algorithm/solutions/mronj/knowledge/drug-risk-catalog.v1.json
e4b16dd018f84163affe2072c5df4d1e20644041af1172619dfa385903838456  algorithm/solutions/mronj/prompts/consultation.v1.md
e4b32c71c7dd1039a0b0faa757afc08813653727011859ed831ab4653af908aa  algorithm/solutions/mronj/prompts/record-extraction.v1.md
```

The new project must not import `PamiAgent` at runtime or use its local runtime
storage. Compatibility tests are distinct from clinical validation: a matching
legacy result does not constitute medical approval.
