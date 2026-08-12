# V2 operations

This Compose file is for local development. The `web` service is a Vite
development server with source mounts and hot reload. Production static assets,
OIDC/TLS termination, and a reverse proxy are outside its scope.

Copy `.env.example` to `.env` once. Published ports bind to `127.0.0.1`; the
local-token console must not be exposed on a public interface. The first startup
builds the shared Python runtime image, runs both migrations and the development
seed explicitly, then waits for the default stack:

```bash
make compose-up
docker compose ps
curl --fail http://127.0.0.1:18106/ready
curl --fail http://127.0.0.1:18002/ready
curl --fail http://127.0.0.1:18003/internal/ready
curl --fail http://127.0.0.1:17700/control/ready
```

Use `docker compose up -d --wait` for normal restarts. It preserves named
volumes and does not run `seed` or `v4-data-reset`. Run seeding only when wanted:

```bash
docker compose run --rm seed
```

Stop the stack while retaining PostgreSQL, Redis, and MinIO volumes:

```bash
make compose-down
```

To clear all local Compose data, use the explicitly destructive target, then
initialize the stack again:

```bash
make compose-destroy-volumes
make compose-up
```

The frontend source is bind-mounted into the Vite server. Python source is not
mounted and requires rebuilding the shared image after every backend or
algorithm code change. Use `make compose-up`, or run `docker compose build`
before the normal restart command.

The default stack does not require an LLM and remains useful for UI, API,
deterministic planning, and non-Agent development. For complete Agent Stage
execution, set non-empty `LLM_BASE_URL`, `LLM_API_KEY`, and `LLM_MODEL`, then run:

```bash
docker compose --profile llm up -d --wait
curl --fail http://127.0.0.1:18106/health
```

`agent-runtime` exposes a liveness endpoint at `/health`, but its Compose
healthcheck uses `/ready`, which returns 503 if any required LLM setting is
missing. Runtime API deliberately does not depend on this profiled service;
Agent provider calls report the unavailable upstream while the base stack stays
usable.

If the account was just added to the `docker` group, start a new login session
before running Compose (`newgrp docker` is a temporary shell-only alternative).
The Python base image is configurable through `PYTHON_BASE_IMAGE`; this allows
an organization-managed registry mirror without changing the Dockerfile.

`database-init`, `migrate`, and `algorithm-migrate` are default one-shot
containers. `seed` is in the `tools` profile and runs explicitly. Inspect their
exit status and troubleshoot logs with:

```bash
docker compose ps -a
docker compose logs database-init migrate algorithm-migrate seed
docker compose logs --since=10m control-api runtime-api capability-worker algorithm-api web
make compose-diagnose
```

They should exit with code 0. PostgreSQL stores control assets and
runtime checkpoints; the separate Algorithm database stores requirement
revisions, planning projections, drafts, and feedback. MinIO stores immutable
release archives. Redis stores only rebuildable idempotency/cache data.
`make compose-diagnose` prints the running image revision, checks that
`AgentSessionView.graph_candidate` and `_attach_initial_graph_candidate` exist,
and prints both Alembic revisions. They must be `0025_hybrid_stage_v4` and
`0008_workflow_graph_v4`.

The V2 database migration retires V1 Builder/Task tables and moves Capability
Packages and Workflow Releases to the `control` schema. Back up an existing V1
database before applying it; V1 design state is intentionally not migrated.

Production must use TLS/OIDC, rotated database/JWT/object-store credentials,
private Runtime and Capability Runtime endpoints, version-locked Capability
Packages, and a PostgreSQL/MinIO backup taken as one consistency set.

Runtime jobs use a PostgreSQL lease queue. A process restart reclaims an expired
lease, reloads the immutable execution request and checkpoint, and does not
repeat a completed capability node. A legacy inline human node enters
`WAITING_USER`; resume must identify the same node and creates a new queued
attempt. A Business Stage Human Task enters `WAITING_EXTERNAL`; a validated task
submission updates the checkpoint and automatically queues the run. Apply
migration `0024_business_stage_human_tasks` before enabling Graph V3 runs.

See [Business Stage execution](business-stage-execution.md) for task lifecycle,
permissions, Provider snapshots, and Agent delegation.

## Hybrid BusinessStage V4 maintenance reset

The default startup never runs `backend.scripts.reset_hybrid_v4_data`. The
existing `0022 + 0007` local data cannot be reset directly: the reset accepts
only `0024_business_stage_human_tasks + 0007_asset_governance_projections`.
For local data that does not need to be retained, use an isolated Compose
project and explicitly destroy its volumes before recreating the stack:

```bash
docker compose -p agent-auto-factory-local down -v
docker compose -p agent-auto-factory-local up -d --wait
```

To retain and migrate old V3 data, stop application services first and take a
PostgreSQL and MinIO backup before reset. Verify the revisions are exactly
`0024_business_stage_human_tasks` plus `0007_asset_governance_projections`
before explicitly opening the maintenance window and running reset:

```bash
mkdir -p backups
docker compose --profile llm stop web control-api runtime-api capability-worker agent-compiler algorithm-api agent-runtime
docker compose exec -T postgres pg_dumpall -U agent_factory_migrator > backups/postgres.sql
docker compose cp minio:/data backups/minio-data
MAINTENANCE_WINDOW=1 docker compose --profile maintenance run --rm v4-data-reset
docker compose run --rm migrate
docker compose run --rm algorithm-migrate
docker compose run --rm seed
docker compose up -d --wait
```

This one-time irreversible operation reads exact object keys from database
records, deletes those MinIO objects first, and starts row cleanup only after
every object deletion succeeds. Prefix deletion is never used. New databases
and databases already at both current heads are no-ops. Mixed, unknown, future,
or multiple revisions fail before object-store access or row deletion.

`APP_ENV=production` aborts the reset before opening a database or object-store
connection. Downgrade restores schema shape only and cannot recover deleted
design or run data.

## Capability Provider execution upgrade

The Provider execution upgrade is a separate, breaking maintenance operation.
It rewrites persisted Capability Packages to the Provider contract and marks
every existing `PUBLISHED` Workflow Release `INCOMPATIBLE`. An incompatible
release returns `410 Gone`: recompile its V4 draft and publish a new release
after the upgrade. New Workers never execute an old release.

In development or test, wait for active Runs to finish, stop application
services, run the upgrade, apply migrations, seed/register the new Bundle, then
compile and publish replacements:

```bash
docker compose --profile llm stop web control-api runtime-api capability-worker agent-compiler algorithm-api agent-runtime
MAINTENANCE_WINDOW=1 docker compose --profile maintenance run --rm provider-execution-upgrade
docker compose run --rm migrate
docker compose run --rm algorithm-migrate
docker compose run --rm seed
# Recompile and publish every Workflow Draft through Control API/Compiler.
docker compose up -d --wait
```

The job refuses a missing maintenance window, an active queued/running/external
Run, and `APP_ENV=production` before opening its database connection. Production
execution requires the separately approved operations runbook and backups.
