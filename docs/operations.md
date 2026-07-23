# Operations runbook

## Supported deployment

Version 1 supports one internal Docker Compose host. PostgreSQL is the source of
truth for builds, releases, runs, steps, approvals, audit records, and events.
MinIO is the source of truth for uploaded and released artifacts. Redis carries
rebuildable queues, wake-ups, locks, heartbeats, and short-lived idempotency
responses. Prefect orchestrates Builder planning and evaluation work; LangGraph
and its PostgreSQL checkpointer execute published runtime graphs.

The Compose deployment is not a high-availability topology. Kubernetes, online
horizontal scaling, disaster-recovery automation, network egress enforcement,
virus scanning, and production alert routing remain outside the v1 boundary.

## Start and verify

Copy `.env.example` to `.env`, replace every `change-me` value, then start the
stack:

```bash
docker compose up -d --build
docker compose ps
curl --fail http://127.0.0.1:18101/ready
curl --fail http://127.0.0.1:18002/ready
curl --fail http://127.0.0.1:18003/internal/ready
curl --fail http://127.0.0.1:14200/api/health
```

`migrate`, `seed`, and `prefect-init` are successful one-shot containers and
normally appear as `Exited (0)`. Builder API, Runtime API, Capability Worker,
Runtime Runner, Prefect Worker, PostgreSQL, Redis, MinIO, and Web must remain
running. The `agent-factory` Prefect work pool must report `READY`.
`prefect-init` also registers the `agent-factory-build-plan/default` and
`agent-factory-build-evaluation/default` Deployments.

## Identity and secrets

Local JWT login is development-only. Production must set `APP_ENV=production`,
`AUTH_MODE=oidc`, the OIDC issuer/client/redirect settings, and TLS termination
that preserves Secure cookies. OIDC uses Authorization Code, PKCE, state, nonce,
discovery, and JWKS verification. Users and Workspace memberships must be
provisioned before login.

Solution records contain only `SecretRef` values. The Worker resolves a declared
reference at execution time through the configured provider; values must never
be added to manifests, invocation envelopes, events, or logs. Rotate the JWT
signing key, MinIO credentials, and all database role passwords before any
shared deployment.

The versioned MRONJ Model Profile contains only deployment-setting references.
To enable model generation, configure `LLM_BASE_URL`, `LLM_MODEL`, and
`LLM_API_KEY`; all three are required. Missing configuration, timeout,
transport failure, or invalid structured output activates the reviewed rules
fallback and does not alter deterministic scoring.

## Migration and release procedure

Run migrations before application replacement. The migration role is the only
role allowed to own or alter platform objects.

```bash
docker compose run --rm migrate
docker compose run --rm seed
docker compose up -d --build builder-api runtime-api capability-worker runtime-runner
```

Capability code changes require a new semantic Capability version and a new
reviewed Worker image. Existing executor references remain available for
historical Locks. Published Solution rows and release artifacts are immutable;
re-running the development seed does not overwrite an existing release.
Production Registry records must contain the immutable Worker image digest for
every locked Capability. Production publication rejects missing image digests;
local source-built Compose images intentionally do not claim a registry digest.

## Recovery behavior

Runtime Runner scans PostgreSQL on startup for queued, running, and cancelling
runs. A Redis restart can interrupt a queue acknowledgement, but database facts
and idempotent steps allow replay. Event notification and Worker result streams
are best-effort; when Redis is unavailable the Runner polls the persisted Worker
result and SSE polls `runtime.run_events`.

After a failure, inspect facts before retrying services:

```bash
docker compose logs --since=15m runtime-runner capability-worker
docker compose restart redis
docker compose restart capability-worker runtime-runner
```

A transport or Worker failure with no safe retry path ends as a structured
`FAILED`, `TIMED_OUT`, or `CANCELLED` Run. Never edit a Run to `SUCCEEDED` or
delete its events. Submit a new Run with a new idempotency key after correcting
the dependency.

## Backup boundary

A consistent backup requires PostgreSQL and MinIO together. Redis and Prefect
queue state are rebuildable but may be retained to shorten recovery. Stop new
Builder/Runtime mutations, wait for active runs to reach a checkpoint or
terminal state, snapshot PostgreSQL, then snapshot the MinIO bucket. Record the
database migration head and object-bucket version with the backup set.

Restore into an isolated host, restore PostgreSQL and MinIO from the same set,
run migrations, start Redis, Prefect, Worker, APIs, and finally Runtime Runner.
Verify release artifact SHA-256 values and replay a pinned historical Run before
opening traffic. Automated backup/restore drills are a v1.2 deliverable, so v1
operators must treat this procedure as a controlled manual operation.

## Data handling

Raw medical input may exist only in the protected Run input row or Artifact.
Run events, audit detail, logs, metrics, and Prefect parameters must contain IDs,
counts, hashes, versions, statuses, and redacted error classes—not medical text,
full prompts, bearer tokens, or secret values. Presigned Artifact URLs expire in
five minutes and still require an authorized metadata lookup before issuance.
