# V5 operations

The repository runs the Top-down Human-first V5 product surface. Product APIs
exist only under `/api/v5` and `/internal/v5`; the two `/api/v2/auth/*` paths are
temporary platform-authentication exceptions. V2/V4 workflow data is never
interpreted as V5 data.

## Build, migrate, seed, and start

Copy `.env.example` to `.env`. Keep the default loopback bindings for local
token authentication.

```bash
BUILD_REVISION=$(git rev-parse --short=12 HEAD) docker compose build
docker compose run --rm migrate
docker compose run --rm algorithm-migrate
docker compose run --rm seed
docker compose run --rm seed
docker compose up -d --wait
```

Both seed runs must print the same Workflow Revision, Build Candidate, Release,
Snapshot IDs and hashes, plus the same workspace and Registry Bundle identity.
The seeded Release contains two Stages, three Human Actions, and one Human gate.
The Control database head must be `0027_v5_foundation`; the Algorithm database
head must be `0009_v5_foundation`. Readiness exposes each service, the accepted
Foundation commit, and its migration head:

```bash
curl --fail http://127.0.0.1:18106/ready
curl --fail http://127.0.0.1:18002/ready
curl --fail http://127.0.0.1:18003/internal/ready
make compose-diagnose
```

Normal restarts preserve PostgreSQL, Redis, and MinIO. `make compose-down`
stops services without deleting volumes. `make compose-destroy-volumes` is the
separate destructive empty-volume path.

## Smoke and Human-first seam

```bash
make v5-smoke
make v5-e2e
```

`make v5-smoke` runs inside the Control container and prints
`status=COMPLETED`, `revision_loops=1`, `gate_decisions=1`, `checkpoints=2`,
`worker_invocations=0`, and the final output hash.
The CI Compose gate runs the same smoke in two phases, restarts `runtime-api`
after the first Stage checkpoint, and then completes the gate and final Action
from PostgreSQL state. Operators can reproduce that boundary with
`python -m backend.scripts.v5_smoke --start-only` followed by
`--resume-run-id <run_id>` inside the Control container.
LangGraph remains the single top-level coordinator adapter; Action, Human Task,
validation, governance, and checkpoint state machines remain in the V5 domain
runtime and PostgreSQL is their recovery authority.

The publishable seam is Goal → confirmed two-Stage/three-Action Revision →
confirmed Human-only Build Candidate → immutable Release/Snapshot → Action A →
Action B revision/pass → Stage checkpoint → Human gate → Action C → completed
Run. It must use no automatic Provider and no legacy URL.

## Guarded data reset

The reset is irreversible and is never part of normal startup. It refuses
production, refuses a missing maintenance approval, refuses unsupported or
multiple migration heads, and refuses active Runs before opening the object
store. It deletes exact recorded object keys before child-first database rows.
Platform organizations, workspaces, users, and memberships are preserved unless
`--include-identities` is explicitly supplied.

```bash
docker compose stop web control-api runtime-api capability-worker algorithm-api
APP_ENV=development MAINTENANCE_WINDOW=1 \
  docker compose --profile maintenance run --rm v5-data-reset
docker compose run --rm migrate
docker compose run --rm algorithm-migrate
docker compose run --rm seed
docker compose up -d --wait
```

`APP_ENV=production MAINTENANCE_WINDOW=1 ... v5-data-reset` must fail
before a database engine or object-store client is created. The command prints
the reset action, exact object count, and before/after row counts.

## Contract and quality gates

```bash
uv run ruff check .
uv run mypy
uv run python -m backend.scripts.export_contracts --check
uv run python -m backend.scripts.freeze_v5_foundation --check
uv run pytest -m "not e2e"
uv run pytest backend/tests/seams -q
npm run typecheck --prefix frontend/console
npm run test --prefix frontend/console
npm run build --prefix frontend/console
```

Contract generation is deterministic: `make contracts` rewrites JSON Schema,
the four V5 OpenAPI documents, and the frontend TypeScript declarations. The
Foundation and seam gates reject generated drift, placeholder `501` operations,
or a reintroduced V2/V4 product route. CI runs the same checks.

## Backup and rollback boundary

Back up PostgreSQL and MinIO as one consistency set before reset or deployment.
A rollback deploys the prior application release together with its matching
database and object-store snapshot. Never point a prior V2/V4 binary at V5
tables, and never synthesize compatibility Provider fields for an old release.
