# Business control plane and algorithm execution plane

The runtime boundary is intentionally one-way: the browser calls only Builder,
Runtime, and Business Task APIs; those business services call the internal
Algorithm API; algorithm workers never read business tables. The two planes
share only versioned models from `agent_contracts`.

```mermaid
flowchart LR
    FE["Frontend"] --> BA["Business APIs"]
    BA --> BDB[("business_db")]
    BA --> BO["Business outbox"]
    BO -->|"REST + scoped JWT"| AA["Algorithm API"]
    AA --> ADB[("algorithm_db")]
    AA --> AO["Algorithm outbox"]
    AO --> AR["Algorithm Redis Streams"]
    AR --> AW["Algorithm Worker × N"]
    AW --> CORE["Planner / Evaluation / Runtime"]
    AA -->|"idempotent callback"| BA
    BA -.->|"reconciliation GET"| AA
```

The business database contains `tasks.business_tasks`, attempts, append-only
events, the submission/cancel/signal outbox, and the callback inbox. A
BusinessTask exposes only `CREATED`, `SUBMITTING`, `PROCESSING`, `SUCCEEDED`,
`FAILED`, and `CANCELLED`; algorithm `QUEUED`, `RUNNING`, and `RETRYING` all
project to `PROCESSING`. A manual retry creates a new attempt and request ID
under the same business task, so delayed callbacks from old attempts cannot
overwrite current state.

The algorithm database has its own Alembic tree at `algorithm/migrations`. It
stores algorithm tasks, worker attempts and leases, node-level steps, events,
and its transactional outbox. Redis delivery is at least once. Database leases,
heartbeats, expired-lease recovery, consumer-group pending-message reclaim, and
request-ID idempotency make redelivery safe. Approval releases the worker lease,
persists a checkpoint, emits `approval_required`, and resumes only after the
business API sends a scoped signal.

Public task routes are under `/api/v1/business-tasks`. Algorithm routes and the
callback route are under `/internal/v1`; the Algorithm API has no host port in
Compose. JWT audiences are separated into `algorithm-api` and
`business-task-callback`, and each token is scoped to workspace, business task,
and request. Production requires asymmetric signing keys; development may use
the shared HMAC secret from `.env`.

Development uses one PostgreSQL container with two logical databases and two
owners. `alembic upgrade head` migrates the business database, while
`alembic -c algorithm/alembic.ini upgrade head` migrates only the algorithm
database. The algorithm service receives no business URL, and business services
receive no algorithm database or Redis URL.

Feature flags switch one task class at a time:
`ALGORITHM_TASK_PLAN_ENABLED`, `ALGORITHM_TASK_EVALUATION_ENABLED`, and
`ALGORITHM_TASK_RUNTIME_ENABLED`. A task is created on exactly one path. Disable
a flag to leave new tasks on the legacy facade while already-created tasks
finish on their original path.
