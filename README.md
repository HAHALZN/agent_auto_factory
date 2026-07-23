# Agent Auto Factory

Agent Auto Factory is a manifest-driven platform for turning structured business
requirements into reviewed, evaluated, immutable agent solutions. Version 1
ships the complete MRONJ pilot path while keeping business rules out of the
runtime service.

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

Build planning and evaluation are asynchronous Prefect Deployments. Published
Solution Locks pin Capability executors and all release resources by version
and SHA-256. Runtime uses an OpenAI-compatible versioned Model Profile when the
deployment supplies model settings and otherwise completes through the reviewed
deterministic fallback.

## Repository layout

```text
services/                 Builder, Runtime, Runner, and Capability Worker apps
packages/                 Shared contracts and platform libraries
solutions/mronj/          Versioned MRONJ prompts, knowledge, and solution data
builtin_capabilities/     Reviewed in-image capability implementations
web/                      Vue 3 console
infra/                    Compose and database bootstrap assets
migrations/               Alembic migrations
tests/                    Unit, contract, integration, and end-to-end tests
docs/                     Architecture decisions and operational documentation
```

## Prerequisites

- Docker Engine with Docker Compose
- Optional local development: Python 3.11 and `uv`
- Optional frontend development: Node.js 22+ and npm 11+

## Start the development stack

```bash
cp .env.example .env
docker compose up --build
```

Expected endpoints after startup:

```text
Builder API       http://127.0.0.1:18101/health
Runtime API       http://127.0.0.1:18002/health
Capability Worker http://127.0.0.1:18003/internal/health
Prefect            http://127.0.0.1:14200
MinIO Console      http://127.0.0.1:19001
Web Console        http://127.0.0.1:15173
```

## Development commands

```bash
uv sync --all-packages --all-extras
uv run pytest
uv run ruff check .
uv run mypy packages services builtin_capabilities scripts

cd web
npm ci
npm run typecheck
npm run test
npm run build
```

The reference behavior baseline is the read-only PamiAgent tree at commit
`b765f9d9d425f7c0528d5e57b3a254bc378a1371`. This project never imports that
package at runtime.

Operational recovery, security boundaries, and repeatable acceptance evidence
are documented in [operations](docs/operations.md),
[security model](docs/security-model.md), and
[v1 acceptance evidence](docs/acceptance-evidence.md).
