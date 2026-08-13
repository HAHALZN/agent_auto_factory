# V5 Action Runtime, Human Tasks, and Checkpoints Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the persisted V5 Stage/Action runtime that executes P1's static `ExecutionPlanSnapshot`, distinguishes `ACTION_WORK` from `GATE_DECISION`, validates every result, checkpoints Stage completion atomically, and resumes without consulting a mutable release or Catalog.

**Architecture:** Add an isolated `runtime_api.v5_runtime` behavior slice behind P1's schema-only `runtime_api.v5` router. A deterministic coordinator reloads the immutable `ExecutionPlanSnapshotRecord` referenced by the Run, advances persisted `ActionExecutionRecord` rows through one guarded state machine, persists each `HumanTaskSubmissionRecord` or automated `InvocationRecord` before advancing, and commits Stage checkpoint state atomically. FastAPI handlers only replace P1's frozen `501` implementations; debugger projections read persisted V5 rows rather than reconstructing authority from transient process state.

**Tech Stack:** Python 3.11, FastAPI, Pydantic 2, SQLAlchemy 2 asyncio, PostgreSQL row locks/RLS, `jsonschema` Draft 2020-12, pytest 8, pytest-asyncio, Ruff, mypy.

## Global Constraints

- Start from the exact P1 Foundation Commit recorded in `contracts/foundation/v5-foundation.json`; run `make v5-foundation-check` before Task 1 and before final acceptance.
- Consume, but never modify, `contracts/fixtures/v5/foundation/execution-plan-snapshot.v5.json`; this is the P1 static Snapshot fixture and P4 must not wait for or import P3 compiler code.
- P1 alone owns `contracts/python/agent_contracts/**`, `contracts/schemas/**`, `contracts/openapi/**`, `backend/packages/agent_sdk/src/agent_sdk/db/v5_models.py`, `backend/migrations/**`, `algorithm/migrations/**`, exported OpenAPI, JSON Schema, and generated TypeScript. P4 must not edit any of them.
- P1-frozen public event names, error categories, state enums, permissions, request/response models, ORM columns, constraints, and RLS policies are immutable in this plan.
- Do not add an ORM alias, compatibility field, local public enum, migration, generated file, or V2/V4-to-V5 adapter to compensate for a Foundation mismatch.
- If a required P1 symbol, ORM record, fixture field, unique constraint, RLS policy, event name, or transition is absent or contradictory, stop the affected task. Add a focused failing reproduction under `backend/tests/foundation_defects/`, record the manifest hash and exact command/output in the defect, notify the P1 owner, and make no production workaround. Resume only after P1 publishes a new Foundation Commit, all open tracks rebase, and the Foundation verifier passes.
- A Run stores P1's immutable `snapshot_id` and `snapshot_sha256` at creation. Every read, resume, replay, validator, Invocation, Human Task, checkpoint, and debugger projection reloads that exact `ExecutionPlanSnapshotRecord` and verifies `ExecutionPlanSnapshotRecord.content_hash == WorkflowRunV5Record.snapshot_sha256`.
- Runtime code must not call a P3 compiler, Control release repository, Capability/Provider Registry, package discovery, entry points, or an open Catalog resolver. P5/P8 integration is represented only by a frozen `InvocationDispatcher` test double in this plan.
- `ACTION_WORK` means a person supplies the Action's standard output. `GATE_DECISION` means a person chooses an explicit Snapshot-locked branch. Neither may be silently converted into the other.
- Automatic results, Human submissions, validator results, and checkpoint output references are durable before a state transition can enqueue or execute downstream work.
- `POLICY_BLOCKED`, Snapshot hash mismatch, Workflow content hash mismatch, and unknown Snapshot references fail closed; no Human or Agent fallback may bypass them.
- Duplicate Human submissions, duplicate Invocation delivery, repeated coordinator calls, and process restart must return persisted state and must not advance an Action or Stage twice.
- Keep P4's runtime fixture manifest at `backend/tests/fixtures/v5/runtime-manifest.json`; include `schema_version`, canonical content hash, Foundation Commit, and `generator_plan: P4` for every P4-owned fixture.
- Each task is independently reviewable and ends with the focused tests passing and one small commit. The implementation worker must make the listed commits; this planning task itself does not commit.

---

## Scope And Non-Goals

P4 owns persisted Run/Action orchestration, Human Task lifecycle, Action and Stage validation, Invocation result durability/idempotency, Stage checkpointing, Snapshot-only recovery, Runtime API endpoint implementations, audit projections, and debugger read models.

P4 does not compile releases, resolve Provider candidates, implement Provider executors, modify governance policy, build console UI, update Compose, remove V2/V4 routes, or run a real P3-to-P4 seam. P7 owns those integration and cutover concerns.

## Frozen Foundation Interfaces

Before implementation, verify these exact P1 exports exist in `agent_contracts` and use them directly: `ExecutionPlanSnapshot`, `ActionExecutionPlan`, `CreateWorkflowRunV5Request`, `WorkflowRunV5View`, `ActionExecution`, `ActionExecutionStatus`, `ActionExecutionStrategy`, `HumanTaskV5`, `HumanTaskKind`, `HumanTaskStatus`, `ClaimHumanTaskV5Request`, `SubmitHumanTaskV5Request`, `HumanTaskSubmissionV5`, `ResumeWorkflowRunV5Request`, `CancelWorkflowRunV5Request`, `CancelWorkflowRunV5Response`, `Invocation`, `InvocationStatus`, `StageCheckpoint`, `RuntimeEventV5`, `WorkflowRunQueueV5View`, `RuntimeDebuggerV5View`, `ResourceRefV5`, `V5ErrorCode`, `V5ErrorDetail`, `V5ErrorResponse`, `V5EventName`, and `content_sha256`. `ExecutionPlanSnapshot.workflow_topology` is the sole frozen source for Stage order, Workflow edges, and `HUMAN_GATE` route data; P4 does not add a topology or Gate contract.

Verify these exact P1 ORM classes exist in `agent_sdk.db.v5_models` and use no aliases: `ExecutionPlanSnapshotRecord`, `WorkflowRunV5Record`, `ActionExecutionRecord`, `InvocationRecord`, `HumanTaskV5Record`, `HumanTaskSubmissionRecord`, `StageCheckpointRecord`, `RuntimeEventV5Record`, and `WorkflowRunQueueV5Record`. `ActionExecutionRecord.version` is the compare-and-set column. P1 uniqueness covers Run queue ownership, `(run_id, source_event_id)` audit idempotency, and `(human_task_id, submission_id)` submission idempotency.

The P1 Runtime router freezes these P4 paths and models; P4 replaces only their `501` bodies: `POST /internal/v5/workflow-releases/{release_id}/runs`, `GET /internal/v5/runs/{run_id}/action-executions`, `GET /internal/v5/runs/{run_id}/checkpoints`, `POST /internal/v5/human-tasks/{task_id}/claim`, `POST /internal/v5/human-tasks/{task_id}/submissions`, `POST /internal/v5/runs/{run_id}/resume`, `POST /internal/v5/runs/{run_id}/cancel`, and `GET /internal/v5/runs/{run_id}/debugger`. P4 adds no public contract or route.

The implementation must preserve these internal interfaces exactly:

```python
class SnapshotStore:
    async def create_run(
        self, request: CreateWorkflowRunV5Request, *, actor_id: UUID
    ) -> WorkflowRunV5Record: ...
    async def load_verified(self, run: WorkflowRunV5Record) -> ExecutionPlanSnapshot: ...

class ActionExecutionRepository:
    async def require(self, execution_id: UUID, *, for_update: bool = False) -> ActionExecutionRecord: ...
    async def transition(
        self,
        execution: ActionExecutionRecord,
        *,
        expected_state: ActionExecutionStatus,
        target: ActionExecutionStatus,
        source_event_id: str,
        payload: JsonObject | None = None,
    ) -> ActionExecutionRecord: ...

class InvocationDispatcher(Protocol):
    async def dispatch(
        self,
        *,
        invocation: Invocation,
        action_plan: ActionExecutionPlan,
        input: JsonObject,
    ) -> ProviderInvocationOutcome: ...

class V5RunCoordinator:
    async def advance(self, run_id: UUID) -> WorkflowRunV5View: ...
```

## File Structure

- Create `backend/services/runtime_api/src/runtime_api/v5_runtime/__init__.py`: V5 behavior package boundary and internal exports.
- Create `backend/services/runtime_api/src/runtime_api/v5_runtime/state_machine.py`: the single legal `ActionExecutionStatus` transition table.
- Create `backend/services/runtime_api/src/runtime_api/v5_runtime/snapshots.py`: canonical Snapshot hash verification, Run creation, and Snapshot-only loading.
- Create `backend/services/runtime_api/src/runtime_api/v5_runtime/repositories.py`: workspace-scoped row locking, transitions, audit projection writes, Invocations, and checkpoint transactions over P1 ORM.
- Create `backend/services/runtime_api/src/runtime_api/v5_runtime/validators.py`: deterministic Action/Stage JSON Schema and frozen acceptance validator execution.
- Create `backend/services/runtime_api/src/runtime_api/v5_runtime/human_tasks.py`: `ACTION_WORK` and `GATE_DECISION` creation, claim semantics, submit, revision, escalation, and cancellation.
- Create `backend/services/runtime_api/src/runtime_api/v5_runtime/coordinator.py`: deterministic Stage/Action traversal over the stored Snapshot.
- Create `backend/services/runtime_api/src/runtime_api/v5_runtime/debugger.py`: redacted V5 persisted-state projection.
- Modify `backend/services/runtime_api/src/runtime_api/v5.py`: replace only P1's frozen `501` handlers with P4 behavior and keep every frozen method/path/request/response unchanged.
- Create `backend/tests/fixtures/v5/runtime-manifest.json`: P4 fixture provenance and hashes.
- Create `backend/tests/unit/runtime_v5/fixture_loader.py`: load and validate the P1 fixture without importing P3.
- Create `backend/tests/unit/runtime_v5/test_foundation_and_snapshot.py`: freeze guard and Snapshot verification tests.
- Create `backend/tests/unit/runtime_v5/test_state_machine.py`: exhaustive `ActionExecutionStatus` transition tests.
- Create `backend/tests/unit/runtime_v5/test_validators.py`: Action/Stage validation tests.
- Create `backend/tests/unit/runtime_v5/test_human_tasks.py`: separate Human task semantics and submission idempotency tests.
- Create `backend/tests/unit/runtime_v5/test_coordinator.py`: deterministic execution, Invocation persistence, queue redelivery, and Snapshot-only resume tests.
- Create `backend/tests/unit/runtime_v5/test_debugger.py`: debugger projection and redaction tests.
- Create `backend/tests/integration/test_v5_runtime_repository.py`: PostgreSQL locking, uniqueness, atomic checkpoint, and recovery tests.
- Create `backend/tests/integration/test_v5_runtime_api.py`: authenticated V5 API lifecycle against a migrated P1 database.

### Task 1: Foundation Guard And Static Snapshot Loader

**Files:**
- Create: `backend/tests/unit/runtime_v5/fixture_loader.py`
- Create: `backend/tests/unit/runtime_v5/test_foundation_and_snapshot.py`
- Create: `backend/tests/fixtures/v5/runtime-manifest.json`
- Create: `backend/services/runtime_api/src/runtime_api/v5_runtime/__init__.py`
- Create: `backend/services/runtime_api/src/runtime_api/v5_runtime/snapshots.py`

**Interfaces:**
- Consumes: `ExecutionPlanSnapshot.model_validate_json(bytes)`, `content_sha256(snapshot)`, P1's Foundation verifier, and `contracts/fixtures/v5/foundation/execution-plan-snapshot.v5.json`.
- Produces: `load_p1_snapshot() -> ExecutionPlanSnapshot`, `SnapshotIntegrityError`, and `SnapshotStore.load_verified(run) -> ExecutionPlanSnapshot`.

- [ ] **Step 1: Run the Foundation gate before writing code**

Run:

```bash
make v5-foundation-check
```

Expected: exit 0 and output ending in `V5 foundation check passed`. A missing command, fixture, symbol, hash mismatch, migration head mismatch, or generated artifact mismatch is a Foundation defect and invokes the stop path; do not continue by creating local replacements.

- [ ] **Step 2: Verify all P4 frozen prerequisites**

```python
def test_p4_foundation_has_durable_runtime_seams() -> None:
    assert "workflow_topology" in ExecutionPlanSnapshot.model_fields
    snapshot = ExecutionPlanSnapshot.model_validate_json(SNAPSHOT.read_text())
    assert any(node.kind == "HUMAN_GATE" for node in snapshot.workflow_topology.nodes)
    assert hasattr(v5_models, "RuntimeEventV5Record")
    assert hasattr(v5_models, "WorkflowRunQueueV5Record")
    assert hasattr(v5_models, "HumanTaskSubmissionRecord")
    assert "version" in v5_models.ActionExecutionRecord.__table__.c
    paths = runtime_app.openapi()["paths"]
    assert REQUIRED_P4_PATHS <= paths.keys()
```

Place this test in `backend/tests/unit/runtime_v5/test_foundation_and_snapshot.py`.

Run: `uv run pytest backend/tests/unit/runtime_v5/test_foundation_and_snapshot.py::test_p4_foundation_has_durable_runtime_seams -v`

Expected: PASS. Any failure invokes the standard Foundation defect stop path in Global Constraints; do not add a P4 contract, ORM class, route, or migration.

- [ ] **Step 3: Write the failing Snapshot tests**

```python
def test_p1_snapshot_fixture_is_canonical_and_has_both_human_semantics() -> None:
    snapshot = load_p1_snapshot()
    assert snapshot.action_plans[0].strategy is ActionExecutionStrategy.HUMAN_PRIMARY
    assert snapshot.action_plans[0].human_template_ref is not None
    assert "catalog" not in ExecutionPlanSnapshot.model_fields
    assert content_sha256(snapshot) == snapshot.content_sha256


@pytest.mark.asyncio
async def test_stored_snapshot_hash_mismatch_is_rejected() -> None:
    run = SimpleNamespace(snapshot_id=UUID(int=1), snapshot_sha256="0" * 64)
    with pytest.raises(SnapshotIntegrityError, match="snapshot content hash"):
        await SnapshotStore(cast(AsyncSession, object())).load_verified(run)
```

- [ ] **Step 4: Run the tests and confirm the missing module failure**

Run: `uv run pytest backend/tests/unit/runtime_v5/test_foundation_and_snapshot.py -v`

Expected: FAIL during collection with `ModuleNotFoundError: No module named 'runtime_api.v5_runtime'`.

- [ ] **Step 5: Implement only canonical loading and hash verification**

```python
class SnapshotIntegrityError(RuntimeError):
    pass


class SnapshotStore:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def load_verified(self, run: WorkflowRunV5Record) -> ExecutionPlanSnapshot:
        record = await self.session.scalar(
            select(ExecutionPlanSnapshotRecord).where(
                ExecutionPlanSnapshotRecord.id == run.snapshot_id,
                ExecutionPlanSnapshotRecord.workspace_id == run.workspace_id,
            )
        )
        if record is None:
            raise SnapshotIntegrityError("Run Snapshot record is unavailable")
        snapshot = ExecutionPlanSnapshot.model_validate(record.content)
        actual = content_sha256(snapshot)
        if actual != run.snapshot_sha256 or actual != record.content_hash:
            raise SnapshotIntegrityError("snapshot content hash does not match persisted Run")
        return snapshot
```

`fixture_loader.py` must resolve the repository root from `Path(__file__).parents[4]`, read exactly `contracts/fixtures/v5/foundation/execution-plan-snapshot.v5.json`, call `ExecutionPlanSnapshot.model_validate_json`, and compare the canonical hash to `contracts/fixtures/v5/foundation-manifest.json`. `runtime-manifest.json` must use P1's frozen downstream manifest format and contain the P1 fixture path, its canonical hash, the exact Foundation Commit from `contracts/foundation/v5-foundation.json`, and `generator_plan: P4`; do not copy the Snapshot.

- [ ] **Step 6: Run focused tests**

Run: `uv run pytest backend/tests/unit/runtime_v5/test_foundation_and_snapshot.py -v`

Expected: PASS; output reports `3 passed` and no P3 module is imported.

- [ ] **Step 7: Commit the independently reviewable Snapshot seam**

```bash
git add backend/services/runtime_api/src/runtime_api/v5_runtime/__init__.py backend/services/runtime_api/src/runtime_api/v5_runtime/snapshots.py backend/tests/unit/runtime_v5/fixture_loader.py backend/tests/unit/runtime_v5/test_foundation_and_snapshot.py backend/tests/fixtures/v5/runtime-manifest.json
git commit -m "feat(runtime): verify V5 execution snapshots"
```

### Task 2: Persisted ActionExecution State Machine

**Files:**
- Create: `backend/services/runtime_api/src/runtime_api/v5_runtime/state_machine.py`
- Create: `backend/services/runtime_api/src/runtime_api/v5_runtime/repositories.py`
- Create: `backend/tests/unit/runtime_v5/test_state_machine.py`
- Create: `backend/tests/integration/test_v5_runtime_repository.py`

**Interfaces:**
- Consumes: P1 `ActionExecutionStatus`, `ActionExecutionRecord.status/version/attempt`, `RuntimeEventV5Record`, and frozen `V5EventName` values.
- Produces: `assert_transition(source, target) -> None`, `ActionTransitionError`, and `ActionExecutionRepository.transition(...) -> ActionExecutionRecord`.

- [ ] **Step 1: Write an exhaustive failing transition-table test**

```python
LEGAL = {
    ActionExecutionStatus.PENDING: {ActionExecutionStatus.RESOLVING, ActionExecutionStatus.CANCELLED},
    ActionExecutionStatus.RESOLVING: {
        ActionExecutionStatus.RUNNING,
        ActionExecutionStatus.WAITING_FOR_HUMAN,
        ActionExecutionStatus.FAILED,
        ActionExecutionStatus.CANCELLED,
    },
    ActionExecutionStatus.RUNNING: {
        ActionExecutionStatus.WAITING_FOR_HUMAN,
        ActionExecutionStatus.VALIDATING,
        ActionExecutionStatus.FAILED,
        ActionExecutionStatus.CANCELLED,
    },
    ActionExecutionStatus.WAITING_FOR_HUMAN: {
        ActionExecutionStatus.VALIDATING,
        ActionExecutionStatus.ESCALATED,
        ActionExecutionStatus.CANCELLED,
    },
    ActionExecutionStatus.VALIDATING: {
        ActionExecutionStatus.COMPLETED,
        ActionExecutionStatus.NEEDS_REVISION,
        ActionExecutionStatus.FAILED,
    },
    ActionExecutionStatus.NEEDS_REVISION: {
        ActionExecutionStatus.WAITING_FOR_HUMAN,
        ActionExecutionStatus.ESCALATED,
        ActionExecutionStatus.CANCELLED,
    },
    ActionExecutionStatus.COMPLETED: set(),
    ActionExecutionStatus.FAILED: set(),
    ActionExecutionStatus.ESCALATED: set(),
    ActionExecutionStatus.CANCELLED: set(),
}


def test_transition_table_is_exhaustive_and_rejects_every_other_edge() -> None:
    assert set(LEGAL) == set(ActionExecutionStatus)
    for source in ActionExecutionStatus:
        for target in ActionExecutionStatus:
            if target in LEGAL[source]:
                assert_transition(source, target)
            else:
                with pytest.raises(ActionTransitionError):
                    assert_transition(source, target)
```

- [ ] **Step 2: Run the state test to verify failure**

Run: `uv run pytest backend/tests/unit/runtime_v5/test_state_machine.py -v`

Expected: FAIL with `ModuleNotFoundError` for `runtime_api.v5_runtime.state_machine`.

- [ ] **Step 3: Implement the exact transition table and repository compare-and-set**

```python
def assert_transition(source: ActionExecutionStatus, target: ActionExecutionStatus) -> None:
    if target not in LEGAL_TRANSITIONS[source]:
        raise ActionTransitionError(f"illegal ActionExecution transition: {source} -> {target}")


async def transition(
    self,
    execution: ActionExecutionRecord,
    *,
    expected_state: ActionExecutionStatus,
    target: ActionExecutionStatus,
    source_event_id: str,
    payload: JsonObject | None = None,
) -> ActionExecutionRecord:
    if ActionExecutionStatus(execution.status) is not expected_state:
        raise ActionTransitionError("persisted ActionExecution state is stale")
    assert_transition(expected_state, target)
    execution.status = target.value
    execution.version += 1
    event_name = _event_for_transition(target)
    if event_name is not None:
        await self.events.append(
            aggregate_type="ACTION_EXECUTION",
            aggregate_id=execution.id,
            run_id=execution.run_id,
            event_name=event_name,
            source_event_id=source_event_id,
            payload={"from_status": expected_state, "to_status": target, **(payload or {})},
        )
    await self.session.flush()
    return execution
```

`require(execution_id, for_update=True)` must include both `id` and repository `workspace_id` and use `SELECT ... FOR UPDATE`. State and any frozen event remain in the caller's transaction. `_event_for_transition` returns only P1 `V5EventName` members: started, waiting-for-human, validating, completed, needs-revision, and failed; statuses without a frozen public event update the versioned row without inventing an event name. Never store audit data in `ActionExecutionRecord.error`, and never catch an `IntegrityError` and continue a partially advanced transition.

- [ ] **Step 4: Add the PostgreSQL serialization test**

Create two concurrent sessions that lock the same P1-seeded `ActionExecutionRecord` in `PENDING`, both request `PENDING -> RESOLVING` with distinct source event IDs, and assert exactly one transition commits while the second raises `ActionTransitionError("persisted ... stale")`; assert one transition event and `version == 2`.

- [ ] **Step 5: Run unit and integration tests**

Run unit: `uv run pytest backend/tests/unit/runtime_v5/test_state_machine.py -v`

Expected: PASS.

Run integration:

```bash
TEST_RUNTIME_DATABASE_URL="$RUNTIME_TEST_DATABASE_URL" uv run pytest backend/tests/integration/test_v5_runtime_repository.py::test_action_transition_is_serialized -v -m integration
```

Expected: PASS against a database migrated by P1. If the P1 row/version/event constraints cannot express this test, stop as a Foundation defect.

- [ ] **Step 6: Commit the state machine**

```bash
git add backend/services/runtime_api/src/runtime_api/v5_runtime/state_machine.py backend/services/runtime_api/src/runtime_api/v5_runtime/repositories.py backend/tests/unit/runtime_v5/test_state_machine.py backend/tests/integration/test_v5_runtime_repository.py
git commit -m "feat(runtime): persist V5 action transitions"
```

### Task 3: Frozen Action And Stage Validators

**Files:**
- Create: `backend/services/runtime_api/src/runtime_api/v5_runtime/validators.py`
- Create: `backend/tests/unit/runtime_v5/test_validators.py`

**Interfaces:**
- Consumes: validator references and hashes embedded in `ExecutionPlanSnapshot`, the frozen Action Contract/Stage schemas reachable from the Snapshot, and P1 `V5ErrorDetail` categories.
- Produces: internal `ValidationOutcome(accepted: bool, standard_output: JsonObject, output_refs: list[ResourceRefV5], errors: tuple[ValidationIssue, ...])`, `validate_action(action_plan, value) -> ValidationOutcome`, and `validate_stage(stage_plan, action_outputs) -> ValidationOutcome`. These internal dataclasses never cross the API boundary.

- [ ] **Step 1: Write failures for schema, acceptance, and hash lock**

```python
def test_action_validator_returns_stable_json_paths() -> None:
    action = fixture_action("collect_evidence")
    result = validate_action(action, {"evidence": []})
    assert result.accepted is False
    assert [error.path for error in result.errors] == ["$.evidence"]


def test_stage_validator_rejects_missing_required_action_output() -> None:
    stage = fixture_stage("research")
    result = validate_stage(stage, {"collect_evidence": {"evidence": ["source-1"]}})
    assert result.accepted is False
    assert result.errors[0].code == "STAGE_OUTPUT_UNSATISFIED"


def test_validator_hash_mismatch_fails_closed() -> None:
    action = fixture_action("collect_evidence").model_copy(
        update={"validator_ref": {**fixture_action("collect_evidence").validator_ref, "content_sha256": "0" * 64}}
    )
    with pytest.raises(ValidatorIntegrityError, match="validator hash"):
        validate_action(action, valid_action_output())
```

- [ ] **Step 2: Confirm tests fail before implementation**

Run: `uv run pytest backend/tests/unit/runtime_v5/test_validators.py -v`

Expected: FAIL with `ModuleNotFoundError: runtime_api.v5_runtime.validators`.

- [ ] **Step 3: Implement deterministic validators only**

```python
def _schema_errors(schema: JsonObject, value: JsonObject) -> list[ValidationErrorDetail]:
    return [
        ValidationErrorDetail(
            code="SCHEMA_VALIDATION_FAILED",
            path="$" + "".join(f"[{part}]" if isinstance(part, int) else f".{part}" for part in error.absolute_path),
            message=error.message,
        )
        for error in sorted(
            Draft202012Validator(schema).iter_errors(value),
            key=lambda item: tuple(str(part) for part in item.absolute_path),
        )
    ]
```

Resolve only validator implementations named and hash-locked in the Snapshot's P1 allowlist. Implement P1's schema validator and declarative acceptance operators in this module; reject an unknown kind. Do not import callables from arbitrary module strings and do not query a validator Registry at runtime.

- [ ] **Step 4: Run validator tests**

Run: `uv run pytest backend/tests/unit/runtime_v5/test_validators.py -v`

Expected: PASS with schema paths in deterministic order.

- [ ] **Step 5: Commit validators**

```bash
git add backend/services/runtime_api/src/runtime_api/v5_runtime/validators.py backend/tests/unit/runtime_v5/test_validators.py
git commit -m "feat(runtime): validate V5 action and stage outputs"
```

### Task 4: ACTION_WORK And GATE_DECISION Human Tasks

**Files:**
- Create: `backend/services/runtime_api/src/runtime_api/v5_runtime/human_tasks.py`
- Create: `backend/tests/unit/runtime_v5/test_human_tasks.py`
- Modify: `backend/services/runtime_api/src/runtime_api/v5_runtime/repositories.py`
- Extend: `backend/tests/integration/test_v5_runtime_repository.py`

**Interfaces:**
- Consumes: P1 `HumanTaskV5`, `HumanTaskKind`, `HumanTaskStatus`, Snapshot Human template refs, Snapshot workflow topology/Gate branches, and P1 Human Task/submission ORM uniqueness/version columns.
- Produces: `HumanTaskService.create_action_work`, `create_gate_decision`, `claim`, `submit`, `cancel_for_run`, persisted `HumanTaskSubmissionRecord`, and API `HumanTaskSubmissionV5` results.

- [ ] **Step 1: Write tests that prove the two semantics cannot cross**

```python
@pytest.mark.asyncio
async def test_action_work_accepts_only_standard_action_output(service: HumanTaskService) -> None:
    task = await service.create_action_work(action_execution("draft_report"), fixture_action("draft_report"))
    assert task.kind == HumanTaskKind.ACTION_WORK.value
    with pytest.raises(HumanSubmissionError, match="standard Action output"):
        await service.submit(task.id, actor_id=OPERATOR, submission=gate_submission("approve"))


@pytest.mark.asyncio
async def test_gate_decision_accepts_only_snapshot_locked_edge(service: HumanTaskService) -> None:
    task = await service.create_gate_decision(run("run-1"), fixture_gate("approval"))
    assert task.kind == HumanTaskKind.GATE_DECISION.value
    with pytest.raises(HumanSubmissionError, match="Snapshot-locked branch"):
        await service.submit(task.id, actor_id=REVIEWER, submission=gate_submission("invented_edge"))
```

- [ ] **Step 2: Write the duplicate submission test**

```python
first = await service.submit(task.id, actor_id=OPERATOR, submission=work_submission("submit-1"))
replayed = await service.submit(task.id, actor_id=OPERATOR, submission=work_submission("submit-1"))
assert replayed.submission_id == first.submission_id
assert await count_submissions(task.id) == 1
assert await count_events(task.execution_id, "action_execution.validating") == 1
```

- [ ] **Step 3: Run tests and verify the service is absent**

Run: `uv run pytest backend/tests/unit/runtime_v5/test_human_tasks.py -v`

Expected: FAIL with an import error for `HumanTaskService`.

- [ ] **Step 4: Implement creation, claim, submission, revision, and escalation**

`create_action_work` locks the ActionExecution, derives instructions/eligible roles/assignment/SLA/revision policy only from the Action plan's frozen Human template, inserts at most one task for that Action attempt, and transitions `RESOLVING -> WAITING_FOR_HUMAN` in the same transaction. `create_gate_decision` locks the Run, derives its options only from the Snapshot's visible `HUMAN_GATE` topology, inserts a task with `action_execution_id=None`, `action_id=None`, and the exact `gate_id`, and moves the Run to `WAITING_FOR_HUMAN`; it never creates an ActionExecution or HumanProvider candidate.

Submission order is exact:

```python
existing = await submissions.by_id(submission.submission_id)
if existing is not None:
    return existing
task = await tasks.require(task_id, for_update=True)
tasks.require_claimant(task, actor_id)
persisted = await submissions.insert(task, submission)
await actions.transition(
    execution,
    expected_state=ActionExecutionStatus.WAITING_FOR_HUMAN,
    target=ActionExecutionStatus.VALIDATING,
    source_event_id=f"human-submission:{submission.submission_id}",
)
result = _validate_by_kind(task, snapshot_action, submission)
await submissions.persist_validation(persisted, result)
await _complete_or_revise(task, execution, result)
```

For invalid `ACTION_WORK`, preserve output and validation errors, increment the task/version revision count, and transition `VALIDATING -> NEEDS_REVISION -> WAITING_FOR_HUMAN` while the frozen revision policy permits. At its limit or SLA/risk threshold, transition to `ESCALATED`. For `GATE_DECISION`, persist `{submission_id, selected_edge_id}` in the P1 submission row and mark the task complete; rejection is a valid branch decision, not invalid Action output. Optimistic task `version` and `FOR UPDATE` make claim exclusive.

- [ ] **Step 5: Add the concurrent/duplicate PostgreSQL test**

Two sessions submit the same `submission_id`; assert one `HumanTaskSubmissionRecord`, one validation result, one state advancement, and identical returned result. Two different IDs after completion must produce a frozen P1 conflict error and no second event.

- [ ] **Step 6: Run focused tests**

Run unit: `uv run pytest backend/tests/unit/runtime_v5/test_human_tasks.py -v`

Expected: PASS.

Run integration:

```bash
TEST_RUNTIME_DATABASE_URL="$RUNTIME_TEST_DATABASE_URL" uv run pytest backend/tests/integration/test_v5_runtime_repository.py -k "human_submission" -v -m integration
```

Expected: PASS with one durable submission under concurrent delivery.

- [ ] **Step 7: Commit Human Task lifecycle**

```bash
git add backend/services/runtime_api/src/runtime_api/v5_runtime/human_tasks.py backend/services/runtime_api/src/runtime_api/v5_runtime/repositories.py backend/tests/unit/runtime_v5/test_human_tasks.py backend/tests/integration/test_v5_runtime_repository.py
git commit -m "feat(runtime): separate V5 work and gate tasks"
```

### Task 5: Invocation Reservation And Durable Idempotency

**Files:**
- Modify: `backend/services/runtime_api/src/runtime_api/v5_runtime/repositories.py`
- Create: `backend/tests/unit/runtime_v5/test_coordinator.py`
- Extend: `backend/tests/integration/test_v5_runtime_repository.py`

**Interfaces:**
- Consumes: P1 `Invocation`, `InvocationStatus`, Snapshot candidate ordinal/provider/executor refs, pre-recorded frozen Governance Decision ID, and `InvocationRecord` uniqueness/result fields.
- Produces: `InvocationRepository.reserve(invocation, input) -> tuple[InvocationRecord, bool]`, `persist_outcome(record, outcome)`, and `outcome(record) -> ProviderInvocationOutcome | None`.

- [ ] **Step 1: Write the failing reservation/replay test**

```python
@pytest.mark.asyncio
async def test_invocation_result_is_persisted_before_action_advances(invocations, actions) -> None:
    invocation, input = locked_invocation(idempotency_key="run-1:stage-1:action-1:0:1")
    record, created = await invocations.reserve(invocation, input)
    assert created is True
    await invocations.persist_outcome(record, ProviderInvocationOutcome(status="SUCCEEDED", output={"result": "ok"}))
    replay, created = await invocations.reserve(invocation, input)
    assert created is False
    assert await invocations.outcome(replay) == ProviderInvocationOutcome(status="SUCCEEDED", output={"result": "ok"})
    assert actions.transition_count == 0
```

- [ ] **Step 2: Confirm the repository method is missing**

Run: `uv run pytest backend/tests/unit/runtime_v5/test_coordinator.py::test_invocation_result_is_persisted_before_action_advances -v`

Expected: FAIL with `AttributeError: 'InvocationRepository' object has no attribute 'reserve'`.

- [ ] **Step 3: Implement exact-lock reservation and result persistence**

Validate that ActionExecution Snapshot ID, Action ID, candidate ordinal, Provider ref, Executor ref, attempt, Governance Decision ID, and idempotency key exactly match the stored Run Snapshot and pre-recorded Governance Decision before insertion. On unique conflict, roll back only to a nested savepoint, re-read the existing row, compare its input hash and refs, and reject key reuse with different content. Return the persisted terminal outcome without dispatching again.

```python
async with self.session.begin_nested():
    self.session.add(record)
    try:
        await self.session.flush()
        return record, True
    except IntegrityError:
        pass
existing = await self.require_by_key(invocation.idempotency_key, for_update=True)
if existing.input_sha256 != content_sha256(input):
    raise InvocationConflict("Invocation idempotency key was reused with different content")
return existing, False
```

- [ ] **Step 4: Add a crash-boundary integration test**

Persist a successful result, commit, simulate process loss before Action transition, re-open a session, reserve the same request, and assert the persisted result is replayed and the fake dispatcher call count remains zero. Then advance the Action once.

- [ ] **Step 5: Run tests**

Run unit: `uv run pytest backend/tests/unit/runtime_v5/test_coordinator.py -k invocation -v`

Expected: PASS.

Run integration:

```bash
TEST_RUNTIME_DATABASE_URL="$RUNTIME_TEST_DATABASE_URL" uv run pytest backend/tests/integration/test_v5_runtime_repository.py -k invocation -v -m integration
```

Expected: PASS and one Invocation row.

- [ ] **Step 6: Commit Invocation durability**

```bash
git add backend/services/runtime_api/src/runtime_api/v5_runtime/repositories.py backend/tests/unit/runtime_v5/test_coordinator.py backend/tests/integration/test_v5_runtime_repository.py
git commit -m "feat(runtime): persist idempotent V5 invocations"
```

### Task 6: Snapshot-Only Coordinator And Durable Redelivery

**Files:**
- Create: `backend/services/runtime_api/src/runtime_api/v5_runtime/coordinator.py`
- Modify: `backend/services/runtime_api/src/runtime_api/v5_runtime/snapshots.py`
- Modify: `backend/services/runtime_api/src/runtime_api/v5_runtime/repositories.py`
- Extend: `backend/tests/unit/runtime_v5/test_coordinator.py`

**Interfaces:**
- Consumes: `SnapshotStore`, repositories from Tasks 2/5, validators, Human Task service, and injected `InvocationDispatcher`.
- Produces: `V5RunCoordinator.advance(run_id) -> WorkflowRunV5View` and `RunQueueRepository.enqueue_once(run_id)` over the P1-frozen queue row.

- [ ] **Step 1: Write a Human-first traversal test using only the P1 fixture**

```python
@pytest.mark.asyncio
async def test_coordinator_stops_at_action_work_without_catalog_access(harness) -> None:
    run = await harness.create_from_p1_snapshot()
    view = await harness.coordinator.advance(run.id)
    assert view.status == "WAITING_FOR_HUMAN"
    assert harness.waiting_task(view).action_id == "review_submission"
    assert harness.dispatcher.requests == []
    assert harness.release_repository_calls == 0
    assert harness.catalog_calls == 0
```

- [ ] **Step 2: Write the Snapshot-only resume test**

```python
@pytest.mark.asyncio
async def test_resume_reloads_stored_snapshot_and_replays_completed_actions(harness) -> None:
    run = await harness.completed_first_action_run()
    harness.block_all_external_reads()
    first = await harness.coordinator.advance(run.id)
    replay = await harness.coordinator.advance(run.id)
    assert replay.current_action_id == first.current_action_id
    assert harness.count_action_executions("review_submission") == 1
    assert harness.count_human_tasks("review_submission") == 1
```

- [ ] **Step 3: Run tests to verify the coordinator is absent**

Run: `uv run pytest backend/tests/unit/runtime_v5/test_coordinator.py -k "coordinator or resume" -v`

Expected: FAIL importing `runtime_api.v5_runtime.coordinator`.

- [ ] **Step 4: Implement deterministic advance order**

Within one coordinator lease: lock the Run, verify its stored Snapshot, derive current Stage/Action/Gate only from Snapshot topology plus completed persisted records, create each ActionExecution attempt once, and call exactly one of these branches:

```python
if node.kind == "HUMAN_GATE":
    await human_tasks.create_gate_decision(run, snapshot_gate)
elif action_plan.strategy is ActionExecutionStrategy.HUMAN_PRIMARY:
    await human_tasks.create_action_work(execution, action_plan)
else:
    await _dispatch_locked_candidate(execution, action_plan)
```

The `AUTOMATED` branch uses only the candidate already embedded in the Snapshot and the injected dispatcher. It first reserves Invocation, persists/replays its result, then transitions to validation. It does not choose among open Registry entries; P8 later adds governance among Snapshot-locked candidates.

Queue handling must use the P1 unique `run_id` constraint. A duplicate enqueue returns the existing row. A reclaimed lease calls `advance` again and relies on persisted Action/Human/Invocation/checkpoint state, never in-memory continuation. If P1 did not freeze the queue row/lease fields, Task 1 remains blocked under the Foundation defect stop path.

- [ ] **Step 5: Add cancellation and policy-block tests**

Assert cancellation locks Run, transitions non-terminal ActionExecutions and Human Tasks to `CANCELLED`, removes queue work, and emits one frozen cancellation event. Assert a Snapshot Action marked `POLICY_BLOCKED` fails without creating a Human Task or dispatch request.

- [ ] **Step 6: Run coordinator tests**

Run: `uv run pytest backend/tests/unit/runtime_v5/test_coordinator.py -v`

Expected: PASS; a test that makes Catalog/release access raise `AssertionError` still passes.

- [ ] **Step 7: Commit coordinator**

```bash
git add backend/services/runtime_api/src/runtime_api/v5_runtime/coordinator.py backend/services/runtime_api/src/runtime_api/v5_runtime/snapshots.py backend/services/runtime_api/src/runtime_api/v5_runtime/repositories.py backend/tests/unit/runtime_v5/test_coordinator.py
git commit -m "feat(runtime): coordinate V5 runs from snapshots"
```

### Task 7: Atomic Stage Checkpoint

**Files:**
- Modify: `backend/services/runtime_api/src/runtime_api/v5_runtime/repositories.py`
- Modify: `backend/services/runtime_api/src/runtime_api/v5_runtime/coordinator.py`
- Extend: `backend/tests/integration/test_v5_runtime_repository.py`
- Extend: `backend/tests/unit/runtime_v5/test_coordinator.py`

**Interfaces:**
- Consumes: completed ActionExecution outputs, `validate_stage`, P1 Stage checkpoint/audit records, and Snapshot Stage output mappings.
- Produces: `StageCheckpointRepository.commit_validated(run, stage, validation) -> StageCheckpointRecord`.

- [ ] **Step 1: Write the rollback test before implementation**

```python
@pytest.mark.integration
@pytest.mark.asyncio
async def test_checkpoint_output_event_and_stage_completion_are_atomic(database, seeded_stage) -> None:
    repository = StageCheckpointRepository(seeded_stage.session, seeded_stage.workspace_id)
    with pytest.raises(RuntimeError, match="injected event failure"):
        await StageCheckpointRepository(
            seeded_stage.session,
            seeded_stage.workspace_id,
            audit=FailingAuditWriter(RuntimeError("injected event failure")),
        ).commit_validated(seeded_stage.run, seeded_stage.snapshot_stage)
    assert await seeded_stage.count_checkpoints() == 0
    assert await seeded_stage.run_status() != "COMPLETED"
    assert await seeded_stage.count_events(V5EventName("v5.stage_checkpoint.created")) == 0
```

Use an injected `RuntimeEventRepository` fake rather than a production-only test flag; the snippet names the observable behavior, not a field to ship.

- [ ] **Step 2: Run the test and verify the method is missing**

Run:

```bash
TEST_RUNTIME_DATABASE_URL="$RUNTIME_TEST_DATABASE_URL" uv run pytest backend/tests/integration/test_v5_runtime_repository.py::test_checkpoint_output_event_and_stage_completion_are_atomic -v -m integration
```

Expected: FAIL with `AttributeError` for `commit_validated`.

- [ ] **Step 3: Implement one-transaction checkpointing**

The method must lock the Run, require every Stage ActionExecution to be `COMPLETED`, derive Stage output via Snapshot mappings, run the frozen Stage validator, then in the same transaction insert immutable state/output refs/validator result, append the frozen checkpoint audit, and enqueue continuation once. P1 has no StageExecution row or `latest_checkpoint_id`; checkpoint existence plus Snapshot topology is the Stage completion authority.

```python
validation = validate_stage(snapshot_stage, completed_outputs)
if not validation.accepted:
    raise StageValidationError(validation)
checkpoint = StageCheckpointRecord(
    workspace_id=self.workspace_id,
    run_id=run.id,
    stage_id=snapshot_stage.id,
    sequence=next_sequence,
    snapshot_id=run.snapshot_id,
    snapshot_sha256=run.snapshot_sha256,
    state=stage_state,
    output_refs=validation.output_refs,
    validator_result=validation.model_dump(mode="json"),
    content_sha256=content_sha256(checkpoint_payload),
)
self.session.add(checkpoint)
await self.events.append_stage_checkpoint(run, checkpoint)
await self.queue.enqueue_once(run.id)
await self.session.flush()
```

If the checkpoint already exists, verify its Snapshot/output hashes and return it; any mismatch is corruption, not a retry.

- [ ] **Step 4: Test Stage rejection and replay**

Assert Stage validation failure creates no checkpoint/downstream Action and preserves Action outputs for correction. Assert redelivery after a committed checkpoint returns the existing checkpoint and does not emit or enqueue twice.

- [ ] **Step 5: Run focused tests**

Run unit: `uv run pytest backend/tests/unit/runtime_v5/test_coordinator.py -k checkpoint -v`

Expected: PASS.

Run integration:

```bash
TEST_RUNTIME_DATABASE_URL="$RUNTIME_TEST_DATABASE_URL" uv run pytest backend/tests/integration/test_v5_runtime_repository.py -k checkpoint -v -m integration
```

Expected: PASS with rollback, commit, and replay cases.

- [ ] **Step 6: Commit checkpoint transaction**

```bash
git add backend/services/runtime_api/src/runtime_api/v5_runtime/repositories.py backend/services/runtime_api/src/runtime_api/v5_runtime/coordinator.py backend/tests/unit/runtime_v5/test_coordinator.py backend/tests/integration/test_v5_runtime_repository.py
git commit -m "feat(runtime): checkpoint V5 stages atomically"
```

### Task 8: V5 Runtime API And Human Task Endpoints

**Files:**
- Modify: `backend/services/runtime_api/src/runtime_api/v5.py`
- Create: `backend/tests/integration/test_v5_runtime_api.py`

**Interfaces:**
- Consumes: P1 request/response/error contracts, current `_require_scope` service-token behavior, `V5RunCoordinator`, and `HumanTaskService`. The route set is read from the accepted Foundation OpenAPI and must equal the frozen P4 route inventory in `Frozen Foundation Interfaces` before behavior tests run.
- Produces: authenticated internal routes under `/internal/v5` and no public contract changes.

- [ ] **Step 1: Write failing route tests for the exact API surface**

```python
ROUTES = {
    ("POST", "/internal/v5/workflow-releases/{release_id}/runs"),
    ("GET", "/internal/v5/runs/{run_id}/action-executions"),
    ("GET", "/internal/v5/runs/{run_id}/checkpoints"),
    ("POST", "/internal/v5/human-tasks/{task_id}/claim"),
    ("POST", "/internal/v5/human-tasks/{task_id}/submissions"),
    ("POST", "/internal/v5/runs/{run_id}/resume"),
    ("POST", "/internal/v5/runs/{run_id}/cancel"),
    ("GET", "/internal/v5/runs/{run_id}/debugger"),
}


def test_v5_route_surface_is_complete() -> None:
    actual = {(next(iter(route.methods)), route.path) for route in v5_router.routes if len(route.methods) == 1}
    assert actual == ROUTES
```

Add API cases for workspace isolation, stale claim version, duplicate submission replay, Release/Snapshot ID/hash mismatch, resume checkpoint mismatch, terminal cancel conflict, debugger redaction, and V2/V3/V4 payload rejection with P1's frozen `UNSUPPORTED_WORKFLOW_VERSION` error. Implement every P1-frozen path without path/model changes.

- [ ] **Step 2: Run route tests and confirm 404/missing router**

Run: `uv run pytest backend/tests/integration/test_v5_runtime_api.py -v`

Expected: FAIL because P1's `/internal/v5` handlers still return `501 FOUNDATION_BEHAVIOR_NOT_IMPLEMENTED`.

- [ ] **Step 3: Implement a thin APIRouter**

```python
@router.post(
    "/workflow-releases/{release_id}/runs",
    response_model=WorkflowRunV5View,
    status_code=status.HTTP_202_ACCEPTED,
)
async def start_run(
    release_id: UUID,
    request: CreateWorkflowRunV5Request,
    scope: RuntimeScope,
) -> WorkflowRunV5View:
    if request.release_ref.id != str(release_id):
        raise V5HTTPError.conflict(V5ErrorCode.SNAPSHOT_MISMATCH)
    run = await scope.snapshots.create_run(request, actor_id=scope.actor_id)
    await scope.queue.enqueue_once(run.id)
    return await scope.runs.view(run)
```

Every route checks service token workspace/business-task scope and P1 permission values. Map only `V5ErrorCode` values inside `V5ErrorResponse`; module-internal exceptions must be translated at the router boundary. Replace `foundation_only` bodies in P1's `runtime_api.v5` router; do not add another router or change V2/V3/V4 rejection behavior.

- [ ] **Step 4: Run API tests**

Run:

```bash
TEST_RUNTIME_DATABASE_URL="$RUNTIME_TEST_DATABASE_URL" uv run pytest backend/tests/integration/test_v5_runtime_api.py -v -m integration
```

Expected: PASS for every P1-frozen P4 route and isolation/idempotency errors.

- [ ] **Step 5: Commit API surface**

```bash
git add backend/services/runtime_api/src/runtime_api/v5.py backend/tests/integration/test_v5_runtime_api.py
git commit -m "feat(runtime): expose V5 action runtime API"
```

### Task 9: Persisted Runtime Debugger

**Files:**
- Create: `backend/services/runtime_api/src/runtime_api/v5_runtime/debugger.py`
- Create: `backend/tests/unit/runtime_v5/test_debugger.py`
- Modify: `backend/services/runtime_api/src/runtime_api/v5.py`

**Interfaces:**
- Consumes: V5 Run, ActionExecution, Invocation, Human Task, checkpoint, audit rows, and P1 `RuntimeDebuggerV5View`.
- Produces: `build_debugger_view(session, workspace_id, run_id) -> RuntimeDebuggerV5View`.

- [ ] **Step 1: Write the failing debugger projection test**

```python
@pytest.mark.asyncio
async def test_debugger_projects_persisted_execution_and_redacts_payloads(session) -> None:
    view = await build_debugger_view(session, WORKSPACE_ID, SEEDED_RUN_ID)
    assert [(item.action_id, item.status) for item in view.action_executions] == [
        ("collect_evidence", ActionExecutionStatus.COMPLETED),
        ("draft_report", ActionExecutionStatus.WAITING_FOR_HUMAN),
    ]
    assert view.invocations[0].executor_ref.content_sha256 == "a" * 64
    assert view.human_tasks[-1].kind is HumanTaskKind.GATE_DECISION
    assert view.checkpoints[0].snapshot_ref == view.snapshot_ref
    assert view.events[0].payload["api_token"] == "[REDACTED]"
```

- [ ] **Step 2: Run the test to verify failure**

Run: `uv run pytest backend/tests/unit/runtime_v5/test_debugger.py -v`

Expected: FAIL importing `runtime_api.v5_runtime.debugger`.

- [ ] **Step 3: Implement a read-only projection**

Query every table by both `workspace_id` and `run_id`, order Stage/Action according to the stored Snapshot and events/attempts by persisted sequence, and redact keys containing `secret`, `token`, `password`, `authorization`, `api_key`, or `apikey`. Truncate strings after 4096 characters and collections at P1's frozen debugger limits. Include hashes and references, never secret/config values. Do not infer a transition that has no persisted row/event.

- [ ] **Step 4: Run debugger and API tests**

Run: `uv run pytest backend/tests/unit/runtime_v5/test_debugger.py backend/tests/integration/test_v5_runtime_api.py -k debugger -v`

Expected: PASS; cross-workspace `run_id` returns P1's 404 category.

- [ ] **Step 5: Commit debugger**

```bash
git add backend/services/runtime_api/src/runtime_api/v5_runtime/debugger.py backend/services/runtime_api/src/runtime_api/v5.py backend/tests/unit/runtime_v5/test_debugger.py
git commit -m "feat(runtime): project persisted V5 runtime state"
```

### Task 10: Static-Snapshot End-to-End Acceptance And Handoff

**Files:**
- Extend: `backend/tests/integration/test_v5_runtime_api.py`
- Modify: `backend/tests/fixtures/v5/runtime-manifest.json`

**Interfaces:**
- Consumes: all P4 interfaces and the unchanged P1 static Snapshot fixture.
- Produces: P4's stable runtime fixture manifest and an integration seam P6/P7 can exercise without P3 code.

- [ ] **Step 1: Add the full static-fixture lifecycle test**

The test must execute this exact path through the API and persisted coordinator:

```text
start Run from P1 static Snapshot
-> ACTION_WORK task created
-> claim
-> invalid submission
-> NEEDS_REVISION
-> valid resubmission
-> Action COMPLETED
-> Stage validator accepted
-> atomic Stage checkpoint
-> duplicate submission replayed without progress
-> GATE_DECISION task created
-> claim and choose Snapshot-locked approve edge
-> duplicate queue delivery
-> final Action/Stage complete
-> Run complete
-> process restart
-> debugger and checkpoint still reproduce the same result from stored Snapshot
```

Assert one row/event per idempotency key, no Catalog/release/compiler requests, Snapshot hash equality at every record, and no V2/V4 payload is interpreted as V5.

- [ ] **Step 2: Run the E2E test and fix only P4-owned defects**

Run:

```bash
TEST_RUNTIME_DATABASE_URL="$RUNTIME_TEST_DATABASE_URL" uv run pytest backend/tests/integration/test_v5_runtime_api.py::test_static_snapshot_human_action_gate_lifecycle -v -m integration
```

Expected: PASS. A contract/ORM/fixture deficiency follows the Foundation stop path rather than a P4 workaround.

- [ ] **Step 3: Refresh P4 manifest hashes only**

Run:

```bash
uv run python -m backend.scripts.freeze_v5_foundation --check
git diff --exit-code contracts backend/packages/agent_sdk/src/agent_sdk/db/v5_models.py backend/migrations algorithm/migrations frontend/console/src/generated
```

Expected: the Foundation checker exits 0 with `V5 foundation check passed`; the ownership diff exits 0 with no output. Update `runtime-manifest.json` only through P1's frozen downstream manifest model/helper.

- [ ] **Step 4: Run P4 focused quality gates**

```bash
uv run ruff check backend/services/runtime_api/src/runtime_api/v5.py backend/services/runtime_api/src/runtime_api/v5_runtime backend/tests/unit/runtime_v5 backend/tests/integration/test_v5_runtime_repository.py backend/tests/integration/test_v5_runtime_api.py
uv run mypy -p runtime_api
uv run pytest backend/tests/unit/runtime_v5 -v
TEST_RUNTIME_DATABASE_URL="$RUNTIME_TEST_DATABASE_URL" uv run pytest backend/tests/integration/test_v5_runtime_repository.py backend/tests/integration/test_v5_runtime_api.py -v -m integration
make v5-foundation-check
```

Expected: Ruff exits 0, mypy exits 0, all P4 unit/integration tests pass, and Foundation verification prints `PASS`.

- [ ] **Step 5: Commit P4 acceptance evidence**

```bash
git add backend/tests/integration/test_v5_runtime_api.py backend/tests/fixtures/v5/runtime-manifest.json
git commit -m "test(runtime): cover V5 snapshot recovery lifecycle"
```

## Completion Criteria

- The P1 static Snapshot completes the Human `ACTION_WORK`/Stage checkpoint/`GATE_DECISION` path without P3 or an open Catalog.
- Every ActionExecution transition is persisted and compare-and-set versioned; transitions with a frozen `V5EventName` append exactly that `RuntimeEventV5Record` without inventing event names.
- Human work and gate decisions have distinct contracts, permissions, validation, and routing behavior.
- Invocation and Human submission idempotency survive transaction commit, duplicate delivery, and process restart.
- Stage output, validator result, checkpoint, completion state, audit event, and continuation enqueue are atomic.
- Resume and debugger use the Run's stored, hash-verified Snapshot only.
- No contract, ORM, migration, exported schema, generated TypeScript, or non-P4 fixture was edited.
- P4 publishes `backend/tests/fixtures/v5/runtime-manifest.json`, focused commands, and the stable `/internal/v5` runtime seam for P6/P7.
