# Business Stage execution

`workflow.graph.v3` introduces a stable business-level node whose contract is
independent from the way the work is performed. The runtime may satisfy a
Business Stage with an algorithm, API, tool, Agent, or an unassigned task in the
workspace Human Task pool. Every path must pass the same output schema and
acceptance policy before the next stage can run.

```text
Business Stage
  -> Provider Resolver
     -> Automation Provider -> normalize/validate --+
     -> Human Task Provider -> claim/submit/validate +-> Standard Output
```

## Contracts and compatibility

A Business Stage defines its objective, input/output JSON Schemas, acceptance
policy, execution policy, and optional Human Task template. It never embeds a
person assignment or a fixed runtime Provider. `workflow.graph.v2` remains
executable with immutable capability/package locks. A V3 run locks its graph and
its initial package references, then stores the complete executable workspace
catalog in the run's immutable execution request. Provider discovery for every
attempt is deterministic over that per-run snapshot. Consequently, newly
published capabilities affect new runs but cannot silently change a resumed run.

The Resolver applies hard constraints before ranking:

- executable package/capability status and runtime compatibility;
- Provider kind, required input, output contract, and actor permissions;
- allowed side effects and data classes;
- external-transfer and approval policy;
- failure-impact ceiling and cost budget.

Eligible Providers are ranked by reliability, objective overlap, cost, and
latency. The selected event records capability/package ids, versions, and content
hashes, risk decision/profile, and rejected candidates so the exact runtime
dependency is auditable. New plans use `AUTO` for Providers with reliability at
least 0.9 and retain `AUTO_WITH_HUMAN_FALLBACK` below that threshold.

## Failure routing

Execution policy maps each failure category to an action:

| Category | Default action |
|---|---|
| `TRANSIENT_FAILURE` | retry the same Provider |
| `CAPABILITY_FAILURE` | try the next Provider |
| `QUALITY_FAILURE` | dispatch a Human Task |
| `NO_CAPABILITY` | dispatch a Human Task |
| `POLICY_FAILURE` | fail the stage |

The automation attempt limit, timeout, cumulative estimated cost, and Human
fallback mode are still enforced around this map. `AUTO` cannot dispatch a Human
Task even if a failure map asks for it. `HUMAN`, `ASSISTED`, and
`AUTO_WITH_HUMAN_FALLBACK` can use the task path.

Every returned Provider attempt is persisted in the run checkpoint with its
exact dependency snapshot and result before routing continues. A reclaimed run
replays that checkpoint entry instead of calling the Provider again. Invocation
ids include run, Stage node, Package identity/hash, member identity, and attempt.
All successful automation, direct-human, and resumed-Agent paths pass through
the same isolated normalization value and Stage validator before checkpointing
the Standard Output.

## Human Task pool

The runtime creates a structured task containing the objective, instructions,
stage input, partial automation output, expected output schema, acceptance
policy, optional deadline, and resume context. It intentionally contains no
assignee. All workspace members with claim/submit permission see the shared
pool and one member claims a task with an expected version. The database row
lock and version check make concurrent claims exclusive.

Task lifecycle:

```text
OPEN -> CLAIMED -> SUBMITTED -> COMPLETED
                    |              |
                    +-> NEEDS_REVISION -> CLAIMED/SUBMITTED
OPEN/CLAIMED/NEEDS_REVISION -> EXPIRED or CANCELLED
```

Only the claimant may release or submit. A valid submission is written to the
run checkpoint and queues the same run for automatic continuation. An invalid
submission stays attached to the task with validator errors. Submission ids are
idempotency keys. While waiting, the run is `WAITING_EXTERNAL` and exposes its
`waiting_task_id`; the older `WAITING_USER` resume protocol remains reserved for
inline V2 Human Task nodes.

The public Control API is:

- `GET /api/v3/human-tasks?scope=available|mine|all`
- `GET /api/v3/human-tasks/{task_id}`
- `POST /api/v3/human-tasks/{task_id}/claim`
- `POST /api/v3/human-tasks/{task_id}/release`
- `POST /api/v3/human-tasks/{task_id}/submissions`
- `GET /api/v3/runs/{run_id}/stage-executions`

The console exposes available and claimed work, renders primitive JSON Schema
fields as controls, accepts JSON for complex fields, and shows validation
feedback before a corrected resubmission.

## Agent delegation

An Agent Provider may return `DELEGATION_REQUIRED` with a `HumanTaskRequest`.
The runtime—not the Agent—creates and dispatches the unassigned task. Provider
identity, attempt, and delegation depth are stored in resume context. After a
valid Human submission, the runtime invokes the same pinned Agent Provider with
`delegation_result`; the final result must still satisfy the Business Stage
contract. Stage policy can forbid delegation or cap its depth.

## Operations and audit

Migration `0024_business_stage_human_tasks` adds the task/event tables and the
run waiting-task reference. Both task tables use workspace RLS. Human Task
events and workflow stage events form separate append-only audit projections;
the run debugger reconstructs attempts and the selected dependency snapshots
from workflow events. Event payloads redact token, secret, password,
authorization, and API-key fields before persistence.

The internal task center is the only dispatch channel in this version. External
mail/chat routing and skill-based person selection are deliberately out of
scope; adding them later should consume task events without changing the Stage
contract or runtime resume protocol.
