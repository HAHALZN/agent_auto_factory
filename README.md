# Agent Auto Factory

Agent Auto Factory is a manifest-driven platform for turning structured business
requirements into reviewed, evaluated, immutable agent solutions. The built-in
layer focuses on reusable file, document, structured-generation, evaluation,
and orchestration capabilities; domain workflows are installed separately.
The algorithm plane also includes a traceable paper-analysis
sandbox and customer customization engine with versioned resources,
deterministic fallbacks, evidence links, lineage, and workspace-scoped artifacts.

The source-of-truth chain is:

```text
RequirementVersion
  -> Build
  -> ManifestRevision
  -> EvaluationReport
  -> Review
  -> PublishedSolution + SolutionLock
  -> RuntimeGraph
```

Natural-language edits and DAG edits both create validated manifest patches.
Only an explicitly applied revision can be evaluated, approved, published, and
compiled into LangGraph.

New planning, revision, evaluation, and runtime work is represented by a
BusinessTask. The business control plane reliably submits it to an isolated
Algorithm API, which schedules horizontally scalable workers through its own
Redis Streams queue. Prefect and the legacy runtime runner remain available only
as feature-flagged migration facades while in-flight legacy work drains.

## Repository layout

```text
frontend/console/         Vue 3 console and browser-facing tests
backend/services/         Builder, Runtime, and Business Task control-plane APIs
backend/packages/         Platform SDK and capability registry
algorithm/capabilities/   Reviewed capability manifests and executors
algorithm/solutions/      Versioned prompts, knowledge, and solution resources
algorithm/services/       Internal Algorithm API
algorithm/workers/        Redis Streams algorithm workers
algorithm/*               Planning, runtime, model, and evaluation packages
contracts/                Python contracts, JSON Schemas, and OpenAPI documents
infra/                    Compose and database bootstrap assets
backend/migrations/       Alembic migrations
*/tests/                  Responsibility-owned unit and integration tests
docs/                     Architecture decisions and operational documentation
```

## Prerequisites

- Docker Engine with Docker Compose
- Optional local development: Python 3.11 and `uv`
- Optional frontend development: Node.js 22+ and npm 11+

## Start the development stack

```bash
cp .env.example .env
docker compose up -d --build
docker compose ps
```

Expected endpoints after startup:

```text
Builder API       http://127.0.0.1:18101/health
Runtime API       http://127.0.0.1:18002/health
Capability Worker http://127.0.0.1:18003/internal/health
Business Task API http://127.0.0.1:18005/health
MinIO Console      http://127.0.0.1:19001
Web Console        http://127.0.0.1:17700
```

The default stack does not start Prefect. Legacy Prefect orchestration remains
feature-flagged in code but is not a prerequisite for design, customization, or
paper sandbox execution.

## Development commands

```bash
uv sync --all-packages --all-extras
uv run pytest
uv run ruff check .
uv run mypy

cd frontend/console
npm ci
npm run typecheck
npm run test
npm run build
```

The reference behavior baseline is the read-only PamiAgent tree at commit
`b765f9d9d425f7c0528d5e57b3a254bc378a1371`. This project never imports that
package at runtime.

Operational recovery, security boundaries, and repeatable acceptance evidence
are documented in [control/execution plane separation](docs/control-execution-plane.md),
[operations](docs/operations.md),
[security model](docs/security-model.md), and
[v1 acceptance evidence](docs/acceptance-evidence.md). Paper workflow inputs and
customer customization gates are documented in
[paper analysis sandbox](docs/paper-analysis-sandbox.md). The governed
library-to-paper boundary is documented in
[literature acquisition](docs/literature-acquisition.md).
