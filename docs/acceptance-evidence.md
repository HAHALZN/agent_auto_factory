# v1 acceptance evidence

The commands below are repeatable acceptance gates; IDs and timings are expected
to differ by host. Evidence must be gathered from a clean run and not inferred
from source code alone.

```bash
uv run ruff check packages services builtin_capabilities scripts tests migrations
uv run mypy packages services builtin_capabilities scripts
uv run pytest -m "not integration and not e2e"
uv run pytest -m integration
npm --prefix web run generate:api
npm --prefix web run typecheck
npm --prefix web run test
npm --prefix web run build
CI=1 CONSOLE_BASE_URL=http://127.0.0.1:15173 npm --prefix web run test:e2e
```

The browser test covers Requirement creation and confirmation, Manifest
generation, natural-language Patch review, a new Revision, constrained DAG
correction, a second Revision, deterministic evaluation, independent review,
immutable publication, Runtime execution, SSE, and versioned degraded output.
Builder planning and evaluation are Prefect
Deployment runs: the API first returns `PLANNING` or `EVALUATING`, and the
Console follows the persisted Build until the independent Worker completes.

The final local regression contains 59 non-integration tests and 8 real-service
integration tests. The integration suite exercises concurrent approval
resolution, SSE resume from `Last-Event-ID`, missing Artifact objects, and model
timeout fallback in addition to the primary build/runtime workflows.
The migration CI path was also executed against an empty PostgreSQL instance:
all revisions upgraded from `0001` through `0006`, LangGraph checkpoint tables
were initialized, and `alembic check` reported no pending operations.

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
