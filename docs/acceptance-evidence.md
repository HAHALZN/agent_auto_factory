# v1 acceptance evidence

The commands below are repeatable acceptance gates; IDs and timings are expected
to differ by host. Evidence must be gathered from a clean run and not inferred
from source code alone.

```bash
uv run ruff check contracts backend algorithm tests
uv run mypy
uv run pytest -m "not integration and not e2e"
uv run pytest -m integration
npm --prefix frontend/console run generate:api
npm --prefix frontend/console run typecheck
npm --prefix frontend/console run test
npm --prefix frontend/console run build
CI=1 CONSOLE_BASE_URL=http://127.0.0.1:17700 npm --prefix frontend/console run test:e2e
```

The browser test covers Requirement creation and confirmation, Manifest
generation, natural-language Patch review, a new Revision, constrained DAG
correction, a second Revision, deterministic evaluation, independent review,
immutable publication, Runtime execution, SSE, and versioned degraded output.
New planning, design, evaluation, and sandbox operations use BusinessTask,
Algorithm API, the isolated algorithm Redis Stream, and Algorithm Worker. The
API first returns the persisted task state and the Console polls it; Prefect is
only a feature-flagged migration facade and is not started by the default stack.

The July 23, 2026 final local regression contains 106 non-integration tests and 8 real-service
integration tests. The integration suite exercises concurrent approval
resolution, SSE resume from `Last-Event-ID`, missing Artifact objects, and model
timeout fallback in addition to the primary build/runtime workflows.
The migration CI path was also executed against an empty PostgreSQL instance:
the business database upgraded through `0011_customer_customization`, the
algorithm database upgraded through `0001_algorithm_execution_plane`, and
LangGraph checkpoint tables were initialized.

The paper sandbox adds 17 focused tests covering the fixed ten-capability
pipeline, deterministic replay, PDF/DOCX/scanned input, source offsets, evidence
and lineage integrity, model and MinerU fallback, workspace artifact confinement,
resource closure, customer customization, legacy-revision migration, and
database payload compaction. A real Compose acceptance run applied a
content-addressed workspace rule version at confidence threshold `0.9`, produced
one low-confidence extraction requiring human review, and registered 16
artifacts including `paper-analysis.json` and `paper-lineage.svg`. The same
workspace revision passed evaluation and independent review, then published
`paper-analysis-standard@1.0.0` with release artifact SHA-256
`4456ac99472198e086c484d091a55a357418474b3f4c7d38687536d463bd2d05`.

The July 23, 2026 local Compose audit additionally established: 100 concurrent
Run creates produced 100 unique persisted Runs with successful idempotency
replay; after Runner restart 99 completed and the one Redis-notification failure
exposed by that audit was fixed. A repeat Redis interruption then completed
10/10 Runs successfully through PostgreSQL result fallback. A subsequent
Capability Worker termination exercise also recovered 10/10 Runs. A 200-request
Runtime catalog sample at concurrency 10 measured p50 130.9 ms and p95 240.9 ms
against the 500 ms ordinary-API target. The 100-way saturation sample measured
p95 1858.2 ms; this is retained as capacity evidence, not represented as meeting
the ordinary-load latency target.

Text and real PDF paths both produced `mronj.result.v1`; PDF provenance recorded
`pypdf`, a reviewed `patient_profile_override` was applied by
`mronj.profile-extract@1.0.1`, deterministic scoring returned `very_high`, and
the public result excluded the original message. Two Runs pinned to Solution
`1.0.0` returned byte-equivalent JSON results with the same Manifest hash after
newer releases existed.

Published manifests pin every release Schema, Prompt, Policy, Knowledge file,
Model Profile, and Evaluation Set by semantic version and SHA-256. The release
integration test re-hashes each locked file directly from the ZIP. The
OpenAI-compatible Gateway records model usage when configured and produces
`rules_fallback` without changing deterministic risk scores on timeout or
invalid output. A post-E2E scan of application and Prefect logs found none of
the exercised medical phrases, bearer tokens, prompts, or development secrets.
