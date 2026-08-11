# V2 thin-client, algorithm-centred architecture

## Ownership

| Layer | Owns | Must not own |
|---|---|---|
| Frontend | input, rendering, SSE, confirmation, graph projection | facts, risk, auto-build loops |
| Control API | auth, tenant/RLS, packages, artifacts, release/run triggers | goals, candidates, topology |
| Algorithm | requirement ledger, clarification, retrieval, risk, planning, feedback | capability execution |
| Runtime | Graph IR validation/compilation, durable execution, pause/resume | natural-language planning |
| Capability Runtime | package member invocation and idempotent result cache | graph selection |

## Algorithm path

```text
message
-> structured RequirementFact candidates
-> ledger deduplication/conflict/source tracking
-> Goal DAG
-> package-only catalog hard filtering
-> PostgreSQL FTS/tag/schema/case recall
-> template + skill + atomic candidate set
-> deterministic risk evaluation
-> Beam Search (width 20)
-> template/composition score competition
-> path-sensitive Graph validation
-> WorkflowDraft
```

Hard filters cover package status, workspace, runtime compatibility,
permissions, forbidden data transfer, allowed/forbidden data classes and side
effects, cumulative budget, latency SLA, and required confirmations. They
execute before scoring and cannot be overridden by a model or feedback. Scoring uses
goal coverage, lexical relevance, requirement readiness, historical quality,
reliability, risk, cost, latency, reuse, and graph size. Equivalent Beam states
are deduplicated by their versioned selected set.

The LLM is restricted to fact extraction and user-facing explanations. An
optional `EmbeddingProvider` interface exists for a future semantic recall
channel; V2 has no vector-database deployment dependency.

## Feedback closure

Plan acceptance, sandbox outcomes, production success/failure and human
intervention are written as immutable planning feedback events. Capability-level
aggregates use neutral Bayesian priors so new
capabilities begin at 0.5 instead of being suppressed. The aggregate affects
only deterministic candidate ranking. It can never relax permissions, package
status, approvals, data policy, or the executable allowlist.

## Delivery boundary

`workflow.graph.v2` is runtime neutral. Nodes are start/end, capability, skill,
subgraph, router, AND join, validator, human task, or adapter. Edges carry
control semantics and explicit data mappings. Release locks pin graph hash,
package hash, versioned capability references, and risk decisions. Sandbox and
production use the same validator, execution-plan compiler, LangGraph adapter,
policy evaluator, and Capability Package resolver.

Graph V3 preserves this execution path and adds a Business Stage abstraction.
The stage keeps business input/output and acceptance stable while the runtime
chooses automation or an unassigned Human Task Provider. See
[Business Stage execution](business-stage-execution.md).
