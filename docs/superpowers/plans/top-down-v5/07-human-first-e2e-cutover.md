# Human-First E2E Cutover Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Integrate P2-P6 in the fixed order, replace mocks with real V5 APIs, prove the complete Human-only product journey, and cut the repository over from V2/V4 routes and operations to V5.

**Architecture:** P7 is a serial integration branch created from P1's Foundation Commit. It merges P2, P3, P4, P5, and P6 one at a time, adds contract/fixture/event seam tests after each merge, then connects the console to Control API, Control API to Algorithm/Runtime APIs, and P3 compiler output to P4 runtime input. The final cutover updates Compose, seed, readiness, reset, contract export, CI, and operations before deleting legacy public routes and scripts; no automatic Provider enters the production execution path.

**Tech Stack:** Python 3.11/3.12, FastAPI, Pydantic v2, SQLAlchemy 2 async, Alembic, PostgreSQL 16/pgvector, Redis 7.4, MinIO, pytest 8/Testcontainers, Docker Compose, Vue 3/TypeScript/Vitest/Playwright, Ruff, mypy, GitLab CI.

## Global Constraints

- P7 starts only when P2-P6 are individually mergeable and all descend from the accepted P1 Foundation Commit.
- Merge exactly `P2 -> P3 -> P4 -> P5 -> P6 -> P7`; do not squash away the plan boundary evidence before seam tests are recorded.
- Canonical Foundation inputs are only `contracts/foundation/v5-foundation.json` and `contracts/fixtures/v5/foundation-manifest.json`; no alternate Foundation/freeze manifest path is valid.
- Before and after every merge, verify `foundation_commit`, `contract_schema_hash`, `control_database_migration_head`, `algorithm_database_migration_head`, `openapi_schema_hash`, `typescript_generated_types_hash`, and `foundation_fixture_manifest_hash`.
- P7 is the only downstream plan allowed to repair cross-plan seams and regenerate final OpenAPI/JSON Schema/TypeScript outputs, but it still may not redefine P1 public contracts, shared ORM skeleton, or migration schema.
- No public Pydantic contract, shared ORM model, Control/Algorithm migration, public error, event name, status enum, or generated-type semantic change may originate in P7. Regeneration is allowed only from unchanged P1 sources after integration.
- Both Alembic trees must retain exactly one head. Never create merge revisions or feature migrations in P7.
- The production V5 E2E is Human-only: every ordinary Action uses `HUMAN_PRIMARY`; the one explicit `HUMAN_GATE` is a business decision, not an Action work fallback.
- P7 must not enable Resolver-selected automatic, Model, Function, HTTP, or Agent Providers in production. P8 owns that path.
- V2/V4 Run APIs must return the frozen unsupported-version error before their route removal; after cutover their public routes return 404 and no internal service may call them.
- Run `v5-data-reset` only with `APP_ENV` non-production and `MAINTENANCE_WINDOW=approved`; production or missing-window execution must fail before any data/object deletion.
- Preserve immutable Snapshot recovery, canonical content hashes, idempotency keys, workspace/RLS isolation, and event sequence ordering across all seams.
- If a merge exposes a Foundation contract/database defect, stop the affected merge. Save the failing seam command and the two fixture/hash inputs, report to P1, and do not add compatibility fields, duplicate public types, migrations, or handwritten generated output. P1 must publish a new Foundation Commit; reset the P7 branch to the last accepted integration point, rebase every unmerged plan onto the new Foundation, then restart that merge. This is the only stop path for Foundation defects.

---

## Objectives And Non-Goals

P7 owns sequential merge integration, seam repairs, real API wiring, Human-only E2E, operational cutover, final generated exports, and legacy removal. It does not add automatic resolution/governance (P8), Process Capture/progressive automation (P9), or alter business contracts/database design (P1).

## Public Inputs And Outputs

- Consumes P2 immutable Workflow Revision and candidate Patch APIs/fixtures.
- Consumes P3 confirmed Build Candidate, Human-only Release, and Snapshot compiler output/fixtures.
- Consumes P4 Action Runtime, Human Task, Gate, validator, checkpoint, debugger APIs/fixtures.
- Consumes P5 registries/SDK only for readiness and to prove they are not consulted by Human-only execution.
- Consumes P6 `V5ConsoleApi`, generated types, stable browser selectors, and fixture-backed UI tests.
- Produces a cutover commit, real-API seam suite, Human-only E2E evidence, Compose/seed/reset/readiness state, final generated contracts, and absence checks for all legacy paths/scripts.

## File Structure

- `backend/tests/seams/test_v5_authoring_foundation_seam.py`: P2 internal authoring operation plus public-OpenAPI omission gate.
- `backend/tests/seams/test_v5_compile_runtime_seam.py`: P3 real compiler output parsed and run by P4 without fixture translation.
- `backend/tests/seams/test_v5_events_console_seam.py`: frozen event names/statuses and debugger payload shape.
- `backend/tests/e2e/test_v5_human_first.py`: API-level Human-only journey with real PostgreSQL/Redis/MinIO.
- `frontend/console/tests/e2e/v5-human-first-real.spec.ts`: browser journey against Compose, with no request interception.
- `frontend/console/src/v5/api.ts`: production endpoint implementation finalized against Control API.
- `frontend/console/src/main.ts`: production API injection; fixture adapter remains test-only.
- `backend/services/control_api/src/control_api/main.py`: final `/api/v5` gateway and legacy public route removal.
- `algorithm/services/algorithm_api/src/algorithm_api/main.py`: final `/internal/v5` authoring routes and legacy internal route removal.
- `backend/services/runtime_api/src/runtime_api/main.py`: final `/internal/v5` run/task/debug routes and legacy internal route removal.
- `backend/services/capability_worker/src/capability_worker/main.py`: V5 readiness and no Human-only invocation assertion; no auto path enabled.
- `backend/scripts/seed_development.py`: deterministic V5 identities and Human-only demo workflow data.
- `backend/scripts/v5_smoke.py`: repeatable API smoke that prints IDs/hashes and verifies final output.
- `backend/scripts/export_contracts.py`: final export registry from unchanged P1 models/apps.
- `backend/scripts/v5_data_reset.py`: P1 reset implementation exercised and final dependency order corrected if needed.
- `docker-compose.yml`: V5 reset profile, readiness dependencies, health checks, seed, and removal of V4 maintenance jobs.
- `Makefile`: V5 contracts/reset/smoke/E2E targets and removal of obsolete targets.
- `.gitlab-ci.yml`: final generation drift, migration heads, full test/build, and Human-only E2E jobs.
- `docs/operations.md`: V5 startup, reset guard, seed, readiness, smoke, rollback boundary, and unsupported legacy behavior.
- `tests/fixtures/v5/p7/gate-report.json`: immutable cutover commit, Foundation hashes, merge-order evidence, and full verification commands consumed by P9B.
- Delete: `backend/scripts/reset_hybrid_v4_data.py`
- Delete: `backend/scripts/upgrade_provider_execution.py`
- Delete: V2/V4-only test files after equivalent V5 coverage exists.

### Task 1: Establish The Serial Integration Gate

**Files:**
- Create: `backend/tests/seams/test_v5_foundation_integrity.py`
- Create: `backend/tests/seams/conftest.py`

**Interfaces:**
- Consumes: `contracts/foundation/v5-foundation.json`, `contracts/fixtures/v5/foundation-manifest.json`, `tests/fixtures/top_down_v5/p2/manifest.json`, `tests/fixtures/top_down_v5/p3/manifest.json`, `backend/tests/fixtures/v5/runtime-manifest.json`, `algorithm/capabilities/tests/fixtures/v5/registry-manifest.json`, and `frontend/console/tests/fixtures/v5/manifest.json`.
- Produces: `assert_foundation_integrity(repo_root: Path) -> None` and parametrized fixture-manifest validation used after every merge.

- [ ] **Step 1: Write the integrity test before merging P2**

```python
def test_all_plan_fixtures_target_the_same_foundation(foundation_manifest, plan_manifests):
    assert {item["foundation_commit"] for item in plan_manifests} == {
        foundation_manifest["foundation_commit"]
    }
    assert all(item["schema_version"].endswith("fixture-manifest.v5") for item in plan_manifests)
```

- [ ] **Step 2: Run and verify missing plan manifests fail clearly**

Run: `uv run pytest backend/tests/seams/test_v5_foundation_integrity.py -q`

Expected: FAIL listing the exact missing P2-P6 manifest paths before branches are merged.

- [ ] **Step 3: Implement manifest/hash/head verification**

Load both canonical Foundation files and assert their `foundation_commit` values match. Check canonical SHA-256 for every fixture, compare all seven Foundation values, run `git merge-base --is-ancestor "$(jq -r .foundation_commit contracts/foundation/v5-foundation.json)" HEAD`, and query `uv run alembic heads` plus `uv run alembic -c algorithm/alembic.ini heads`; require one line from each.

- [ ] **Step 4: Run the gate on available branch artifacts**

Run: `uv run pytest backend/tests/seams/test_v5_foundation_integrity.py -q && test "$(uv run alembic heads | wc -l)" -eq 1 && test "$(uv run alembic -c algorithm/alembic.ini heads | wc -l)" -eq 1`

Expected: PASS after all manifests are staged in their source branches; both head counts equal 1.

- [ ] **Step 5: Commit the integration gate**

```bash
git add backend/tests/seams
git commit -m "test: add V5 foundation integration gate"
```

### Task 2: Merge P2 And Lock The Authoring/Foundation Seam

**Files:**
- Create: `backend/tests/seams/test_v5_authoring_foundation_seam.py`
- Modify only if required for seam: `algorithm/services/algorithm_api/src/algorithm_api/main.py`

**Interfaces:**
- Consumes: P2's exact `/internal/v5/workflows/{workflow_id}/...` router in `algorithm/services/algorithm_api/src/algorithm_api/v5_authoring.py` and P1 `WorkflowRevision`, `WorkflowCandidateView`, `StageFlowCandidateView`, `WorkflowPatch`, `StageFlowPatch`, and `ConfirmWorkflowCandidateRequest`.
- Produces: proof that P2's internal operation preserves `base_revision`, `base_content_sha256`, `patch_content_sha256`, validation issues, principal workspace, actor, request ID, and idempotency key unchanged, plus an explicit gate requiring public authoring operations before P6 can receive a production HTTP adapter.

- [ ] **Step 1: Merge P2 without reordering**

Run: `git merge --no-ff p2-stageflow-conversation-authoring -m "merge: integrate P2 V5 authoring"`

Expected: merge succeeds; if conflicts touch P1-owned contracts/models/migrations/generated files, abort this merge and follow the stop path rather than resolving them locally.

- [ ] **Step 2: Write a failing proxy seam test**

```python
async def test_algorithm_preserves_patch_revision_hash_and_validation(algorithm_client):
    response = await algorithm_client.post(
        "/internal/v5/workflows/literature_review/patches/00000000-0000-0000-0000-000000000001/confirm",
        json={
            "base_revision": 1,
            "base_content_sha256": "b" * 64,
            "patch_content_sha256": "a" * 64,
        },
        headers={"Idempotency-Key": "confirm-1"},
    )
    assert response.status_code == 201
    sent = algorithm_mock.calls[0]
    assert sent.json == {
        "base_revision": 1,
        "base_content_sha256": "b" * 64,
        "patch_content_sha256": "a" * 64,
    }
```

- [ ] **Step 3: Run and observe the unconnected seam**

Run: `uv run pytest backend/tests/seams/test_v5_authoring_control_seam.py -q`

Expected: FAIL on the internal P2 seam until merged. A separate assertion must fail if the generated Control OpenAPI lacks the P6 authoring methods; that failure is a Foundation omission and follows the stop/re-attest/rebase path rather than adding a P7 route.

- [ ] **Step 4: Validate the internal seam and public Foundation surface**

Do not transform domain payloads or add a Control authoring route. Run P2 focused tests plus Foundation integrity. If the re-attested Foundation contains public authoring operations, verify their generated signatures here; otherwise stop P7 before P6 real-API wiring.

Run: `uv run pytest algorithm/tests/test_v5_stage_first_authoring.py algorithm/tests/test_v5_patch_validation.py algorithm/tests/test_v5_patch_candidates.py algorithm/tests/test_v5_authoring_repository.py algorithm/tests/test_v5_authoring_api.py algorithm/tests/test_v5_p2_fixtures.py backend/tests/seams/test_v5_authoring_foundation_seam.py backend/tests/seams/test_v5_foundation_integrity.py -q`

Expected: PASS; contract and migration hashes remain unchanged.

- [ ] **Step 5: Commit the P2 seam**

```bash
git add algorithm/services/algorithm_api/src/algorithm_api/main.py backend/tests/seams/test_v5_authoring_foundation_seam.py
git commit -m "fix: integrate V5 authoring API seam"
```

### Task 3: Merge P3 And Prove Real Compiler Output

**Files:**
- Create: `backend/tests/seams/test_v5_compile_runtime_seam.py`
- Modify only if required for transport: `backend/services/control_api/src/control_api/main.py`
- Modify only if required for package handoff: `backend/services/control_api/src/control_api/release.py`

**Interfaces:**
- Consumes: confirmed P2 Workflow Revision ID/content hash and confirmed P3 Build Candidate ID/content hash.
- Produces: real `ExecutionPlanSnapshot` bytes and manifest that P4's frozen parser can validate without field renaming or fixture adapters.

- [ ] **Step 1: Merge P3**

Run: `git merge --no-ff p3-human-first-release-compiler -m "merge: integrate P3 human-first compiler"`

Expected: clean merge outside P3 ownership; any public contract/ORM/migration conflict takes the Foundation stop path.

- [ ] **Step 2: Write a failing real-output seam test**

```python
def test_real_human_only_snapshot_matches_p4_contract(confirmed_revision, confirmed_build):
    package = compile_release(confirmed_revision, confirmed_build)
    snapshot = ExecutionPlanSnapshot.model_validate_json(package.snapshot_json)
    assert [item.strategy for item in snapshot.action_plans] == [
        "HUMAN_PRIMARY", "HUMAN_PRIMARY", "HUMAN_PRIMARY"
    ]
    assert all(
        item.candidates[0].provider_ref.id.startswith("human-")
        for item in snapshot.action_plans
    )
```

- [ ] **Step 3: Run the seam test and capture the first mismatch**

Run: `uv run pytest backend/tests/seams/test_v5_compile_runtime_seam.py -q`

Expected: FAIL at the first concrete compile/package/parser seam, not by skipping validation.

- [ ] **Step 4: Repair transport/package seams only**

Align archive member names, MIME/object metadata, and invocation path to the already-frozen contracts. Modify P3-owned `backend/services/control_api/src/control_api/v5_release_compiler.py` or `v5_releases.py`, not legacy `release.py`; do not add aliases or optional fields to public models.

Run: `uv run pytest backend/tests/unit/test_v5_release_compiler.py backend/tests/unit/test_v5_release_api.py backend/tests/seams/test_v5_compile_runtime_seam.py backend/tests/seams/test_v5_authoring_foundation_seam.py -q`

Expected: PASS; the real compiler output equals the canonical P3 fixture hash when inputs match.

- [ ] **Step 5: Commit the compiler seam**

```bash
git add backend/services/control_api/src/control_api/main.py backend/services/control_api/src/control_api/v5_release_compiler.py backend/services/control_api/src/control_api/v5_releases.py backend/tests/seams/test_v5_compile_runtime_seam.py
git commit -m "fix: connect V5 compiler snapshot handoff"
```

### Task 4: Merge P4 And Run The Human Runtime Seam

**Files:**
- Modify: `backend/tests/seams/test_v5_compile_runtime_seam.py`
- Create: `backend/tests/seams/test_v5_events_console_seam.py`
- Modify only if required for forwarding: `backend/services/control_api/src/control_api/main.py`
- Modify only if required for internal handoff: `backend/services/runtime_api/src/runtime_api/main.py`

**Interfaces:**
- Consumes: real P3 Snapshot and P4 run/task/debug APIs.
- Produces: run creation, three `ACTION_WORK` tasks, one `GATE_DECISION`, Action B revision loop, Stage checkpoint, and ordered debugger events.

- [ ] **Step 1: Merge P4**

Run: `git merge --no-ff p4-action-runtime-human-tasks -m "merge: integrate P4 action runtime"`

Expected: merge succeeds with one Control and one Algorithm migration head unchanged.

- [ ] **Step 2: Extend the failing seam through task completion**

```python
async def test_compiled_snapshot_runs_human_only(runtime, compiled_release):
    run = await runtime.start(compiled_release, {"request": "case-17"})
    task_a = await runtime.next_task(run.id)
    assert task_a.kind == "ACTION_WORK"
    await runtime.submit(task_a, {"submission_id": "a-1", "output": {"intake": "ok"}})
    assert (await runtime.next_task(run.id)).action_id == "assess"
```

- [ ] **Step 3: Run and verify the real compiler/runtime seam fails before repair**

Run: `uv run pytest backend/tests/seams/test_v5_compile_runtime_seam.py backend/tests/seams/test_v5_events_console_seam.py -q`

Expected: FAIL on the first path/event/task mismatch.

- [ ] **Step 4: Fix only gateway/event transport seams and run P3+P4 tests**

Ensure event names and statuses are consumed exactly as frozen, Action output persists before advancement, gate submission routes explicitly, and recovery reloads the original Snapshot hash.

Run: `uv run pytest backend/tests/unit/test_v5_human_build.py backend/tests/unit/test_v5_release_compiler.py backend/tests/unit/test_v5_release_api.py backend/tests/unit/test_v5_compiler_worker.py backend/tests/unit/runtime_v5 backend/tests/integration/test_v5_release_repository.py backend/tests/integration/test_v5_runtime_repository.py backend/tests/integration/test_v5_runtime_api.py backend/tests/seams -q`

Expected: PASS, including duplicate submission and worker restart cases.

- [ ] **Step 5: Commit the runtime seam**

```bash
git add backend/services/control_api/src/control_api/main.py backend/services/runtime_api/src/runtime_api/main.py backend/tests/seams
git commit -m "fix: integrate V5 human runtime seam"
```

### Task 5: Merge P5 Without Opening The Catalog At Runtime

**Files:**
- Create: `backend/tests/seams/test_v5_registry_isolation.py`
- Modify only if required for health: `backend/services/capability_worker/src/capability_worker/main.py`

**Interfaces:**
- Consumes: P5 registry/SDK services and P3 Human-only Snapshot.
- Produces: proof that Human-only start/resume succeeds when registry reads and capability-worker invocation are configured to fail.

- [ ] **Step 1: Merge P5**

Run: `git merge --no-ff p5-capability-provider-registry-sdk -m "merge: integrate P5 registries and SDK"`

Expected: clean merge; generated/public-contract conflicts use the Foundation stop path.

- [ ] **Step 2: Write registry-isolation tests**

```python
async def test_human_only_run_never_reads_catalog_or_invokes_worker(human_release, runtime, registry):
    registry.fail_on_read = True
    runtime.capability_worker.fail_on_invoke = True
    run = await runtime.complete_human_only(human_release)
    assert run.status == "COMPLETED"
    assert registry.read_count == 0
    assert runtime.capability_worker.invoke_count == 0
```

- [ ] **Step 3: Run and observe any accidental registry coupling**

Run: `uv run pytest backend/tests/seams/test_v5_registry_isolation.py -q`

Expected: FAIL if release/run paths still discover Provider candidates dynamically.

- [ ] **Step 4: Remove dynamic reads from Human-only runtime handoff**

The runtime receives only Snapshot contents. Registry readiness remains independent service health, not a prerequisite for Human-only Action execution.

Run: `uv run pytest backend/tests/seams backend/tests/unit/test_v5_registry_repositories.py backend/tests/unit/test_import_v5_registry_bundles.py backend/tests/unit/test_v5_locked_worker.py backend/tests/integration/test_v5_registry_api.py backend/tests/integration/test_v5_invocation_delivery.py algorithm/capabilities/tests/test_v5_registry_sdk.py -q`

Expected: PASS with zero registry reads and zero worker invocations in the Human-only seam.

- [ ] **Step 5: Commit registry isolation**

```bash
git add backend/services/capability_worker/src/capability_worker/main.py backend/tests/seams/test_v5_registry_isolation.py
git commit -m "fix: isolate human runtime from provider catalog"
```

### Task 6: Merge P6 And Replace Mock APIs With Real V5 APIs

**Files:**
- Modify: `frontend/console/src/v5/api.ts`
- Modify: `frontend/console/src/main.ts`
- Modify: `frontend/console/tests/v5-api.test.ts`
- Create: `backend/tests/seams/test_v5_console_openapi.py`

**Interfaces:**
- Consumes: P6 `V5ConsoleApi` and final Control OpenAPI.
- Produces: production `HttpV5ConsoleApi`; fixture adapter is imported only by tests and cannot be selected by a production URL/query flag.

- [ ] **Step 1: Merge P6**

Run: `git merge --no-ff p6-v5-console -m "merge: integrate P6 V5 console"`

Expected: merge succeeds and `git diff --name-only "$(jq -r .foundation_commit contracts/foundation/v5-foundation.json)"...HEAD -- frontend/console/src/generated` has no output.

- [ ] **Step 2: Write failing real-path and no-mock tests**

```ts
it('uses only operations present in final Control OpenAPI', async () => {
  const client = new HttpV5ConsoleApi()
  await client.getBuildCandidate('candidate-1')
  expect(fetchMock).toHaveBeenCalledWith(
    '/control/api/v5/workflow-build-candidates/candidate-1',
    expect.anything(),
  )
})
```

- [ ] **Step 3: Run frontend and OpenAPI seam tests**

Run: `(cd frontend/console && npm run test -- --run tests/v5-api.test.ts) && uv run pytest backend/tests/seams/test_v5_console_openapi.py -q`

Expected: FAIL if any `V5ConsoleApi` method lacks a generated public Control operation. Missing public authoring list/read/confirm/reject, Human Task list/claim, or debugger operations are Foundation omissions: stop, report the exact missing operation to P1, re-attest, and rebase before wiring.

- [ ] **Step 4: Wire all P6 methods to real Control APIs**

Map every `HttpV5ConsoleApi` method to a generated P1/P7 Control operation; Control may proxy existing P2/P4 internal routes only when the public route signature already exists in the re-attested P1 OpenAPI. Inject `HttpV5ConsoleApi` in `main.ts`; test factories inject the fixture API directly. Add a bundle assertion that production output does not contain `v5-human-only` fixture payload text.

Run: `(cd frontend/console && npm run typecheck && npm run test && npm run build) && uv run pytest backend/tests/seams -q`

Expected: PASS; production bundle contains no frozen fixture body.

- [ ] **Step 5: Commit real API wiring**

```bash
git add frontend/console/src/v5/api.ts frontend/console/src/main.ts frontend/console/tests/v5-api.test.ts backend/tests/seams/test_v5_console_openapi.py
git commit -m "feat: connect V5 console to real APIs"
```

### Task 7: Deterministic V5 Seed, Readiness, And Compose Smoke

**Files:**
- Modify: `backend/scripts/seed_development.py`
- Create: `backend/scripts/v5_smoke.py`
- Modify: `docker-compose.yml`
- Modify: `Makefile`
- Create: `backend/tests/unit/test_v5_seed.py`
- Create: `backend/tests/unit/test_v5_readiness.py`

**Interfaces:**
- Consumes: P1 V5 records, P2/P3 repositories, P4 APIs, local identities.
- Produces: idempotent Human-only demo seed and readiness payload `{ status, service, foundation_commit, migration_head }`; `make v5-smoke` completes the Human-only API path.

- [ ] **Step 1: Write seed idempotency and readiness tests**

```python
async def test_seed_twice_preserves_ids_and_hashes(seed, repositories):
    first = await seed()
    second = await seed()
    assert second.workflow_revision_id == first.workflow_revision_id
    assert second.snapshot_hash == first.snapshot_hash
```

- [ ] **Step 2: Run and verify missing V5 seed behavior**

Run: `uv run pytest backend/tests/unit/test_v5_seed.py backend/tests/unit/test_v5_readiness.py -q`

Expected: FAIL because seed/readiness do not expose V5 Foundation evidence.

- [ ] **Step 3: Implement deterministic seed and dependency-aware readiness**

Seed workspace/users plus a confirmed two-Stage, three-Action Workflow, Human templates, confirmed Build Candidate, and release. Readiness checks its own database, Redis/MinIO only where used, expected migration head, and Foundation Commit; it must not require an automatic Provider to run the demo.

- [ ] **Step 4: Build and run Compose smoke**

Run: `docker compose build && docker compose run --rm seed && docker compose run --rm seed && docker compose up -d --wait && docker compose exec control-api python -m backend.scripts.v5_smoke`

Expected: all services healthy; both seed runs print identical IDs/hashes; smoke prints `status=COMPLETED`, one revision loop, one gate decision, and final output hash.

- [ ] **Step 5: Commit operations wiring**

```bash
git add backend/scripts/seed_development.py backend/scripts/v5_smoke.py docker-compose.yml Makefile backend/tests/unit/test_v5_seed.py backend/tests/unit/test_v5_readiness.py
git commit -m "ops: add V5 seed readiness and smoke"
```

### Task 8: Reset Safety And Empty-Database Rebuild

**Files:**
- Modify: `backend/scripts/v5_data_reset.py`
- Modify: `docker-compose.yml`
- Create: `backend/tests/unit/test_reset_v5_data.py`
- Create: `backend/tests/integration/test_v5_empty_database.py`

**Interfaces:**
- Consumes: P1 reset plan and V5 ORM dependency graph.
- Produces: `python -m backend.scripts.v5_data_reset --execute` guarded by `APP_ENV` and `MAINTENANCE_WINDOW`; deterministic object-store prefix cleanup and row-count report.

- [ ] **Step 1: Write guard and dependency-order tests**

```python
@pytest.mark.parametrize("app_env,window", [("production", "approved"), ("development", "")])
def test_reset_refuses_unsafe_environment(app_env, window):
    with pytest.raises(RuntimeError, match="non-production maintenance window"):
        v5_data_reset.validate_environment(app_env, window)
```

- [ ] **Step 2: Run tests and verify unsafe/missing behavior**

Run: `uv run pytest backend/tests/unit/test_reset_v5_data.py backend/tests/integration/test_v5_empty_database.py -q`

Expected: FAIL until the integrated dependency order and empty-db assertions are complete.

- [ ] **Step 3: Finalize reset order without schema changes**

Delete runtime children before releases/revisions/registries, clear only V5 object prefixes, retain platform identity unless `--include-identities`, and print before/after counts. The Compose service is named `v5-data-reset`, uses profile `maintenance`, and has no default maintenance window.

- [ ] **Step 4: Exercise rejection, reset, migration, and reseed**

Run: `APP_ENV=production MAINTENANCE_WINDOW=approved docker compose --profile maintenance run --rm v5-data-reset`

Expected: non-zero with `v5-data-reset is disabled in production`, with no count changes.

Run: `APP_ENV=development MAINTENANCE_WINDOW=approved docker compose --profile maintenance run --rm v5-data-reset && docker compose run --rm migrate && docker compose run --rm algorithm-migrate && docker compose run --rm seed`

Expected: PASS; both databases reach one head and the deterministic V5 demo is recreated.

- [ ] **Step 5: Commit reset verification**

```bash
git add backend/scripts/v5_data_reset.py docker-compose.yml backend/tests/unit/test_reset_v5_data.py backend/tests/integration/test_v5_empty_database.py
git commit -m "test: verify V5 reset and rebuild"
```

### Task 9: Real Human-Only API And Browser E2E

**Files:**
- Create: `backend/tests/e2e/test_v5_human_first.py`
- Create: `frontend/console/tests/e2e/v5-human-first-real.spec.ts`
- Create: `frontend/console/playwright.real.config.ts`

**Interfaces:**
- Consumes: live Compose APIs and deterministic seed identities only; no route interception, direct repository mutation, fixture API, automatic Provider, or manual checkpoint edits.
- Produces: E2E covering Goal -> two Stages -> three Actions -> candidate confirm -> Human-only Build -> release -> A submit -> B reject/revise/pass -> Stage checkpoint -> gate -> C submit -> final output.

- [ ] **Step 1: Write the API E2E as one named business scenario**

```python
@pytest.mark.e2e
async def test_human_first_v5_cutover_journey(v5_client, designer, operator):
    session = await v5_client.define_goal("Review case")
    revision = await v5_client.confirm_two_stage_three_action_candidate(session)
    release = await v5_client.publish_human_only(revision)
    run = await v5_client.start(release, {"case_id": "case-17"})
    await v5_client.complete_action_a(run)
    await v5_client.reject_then_complete_action_b(run)
    await v5_client.choose_gate(run, "continue")
    result = await v5_client.complete_action_c(run)
    assert result.output == {"decision": "approved", "case_id": "case-17"}
```

- [ ] **Step 2: Run against Compose and verify the first real seam failure**

Run: `uv run pytest backend/tests/e2e/test_v5_human_first.py -m e2e -vv`

Expected: FAIL on the first incomplete real API seam; no test skips are acceptable.

- [ ] **Step 3: Complete only integration defects, then add the browser journey**

The browser test logs in through the real local-token route, performs the same journey through P6 selectors, checks debugger checkpoint/task events, and asserts no request URL contains `/api/v2/` or `/api/v4/`.

- [ ] **Step 4: Run both E2E suites**

Run: `uv run pytest backend/tests/e2e/test_v5_human_first.py -m e2e -vv && cd frontend/console && npm run test:e2e -- --config playwright.real.config.ts tests/e2e/v5-human-first-real.spec.ts`

Expected: PASS; trace shows three work tasks, one gate decision, one `NEEDS_REVISION`, two Stage checkpoints, and zero capability-worker invocations.

- [ ] **Step 5: Commit E2E evidence**

```bash
git add backend/tests/e2e/test_v5_human_first.py frontend/console/tests/e2e/v5-human-first-real.spec.ts frontend/console/playwright.real.config.ts
git commit -m "test: cover V5 human-first end to end"
```

### Task 10: Final Contract Export And Drift Gate

**Files:**
- Modify: `backend/scripts/export_contracts.py`
- Regenerate: every V5 JSON Schema path registered by P1 in `backend/scripts/export_contracts.py` under `contracts/schemas/`
- Regenerate: `contracts/openapi/algorithm-api.json`
- Regenerate: `contracts/openapi/control-api.json`
- Regenerate: `contracts/openapi/runtime-api.json`
- Regenerate: `contracts/openapi/capability-worker.json`
- Regenerate: `frontend/console/src/generated/*.ts`
- Modify: `frontend/console/package.json`
- Modify: `.gitlab-ci.yml`

**Interfaces:**
- Consumes: unchanged P1 V5 models and final integrated FastAPI route sets.
- Produces: reproducible schema/OpenAPI/generated TypeScript artifacts and CI drift checks.

- [ ] **Step 1: Run check mode before regeneration**

Run: `uv run python -m backend.scripts.export_contracts --check`

Expected: FAIL listing integrated OpenAPI drift.

- [ ] **Step 2: Add/verify the deterministic generation command**

Set `generate:api` to invoke `openapi-typescript` against final exported V5 OpenAPI files with fixed output paths. Export sorts keys and removes stale generated artifacts.

- [ ] **Step 3: Regenerate once**

Run: `uv run python -m backend.scripts.export_contracts && (cd frontend/console && npm run generate:api)`

Expected: V5 schemas/OpenAPI/generated declarations update; no P1 model source changes occur.

- [ ] **Step 4: Prove a second generation is clean**

Run: `uv run python -m backend.scripts.export_contracts --check && (cd frontend/console && npm run generate:api) && git diff --exit-code -- contracts frontend/console/src/generated`

Expected: PASS with zero second-run diff.

- [ ] **Step 5: Commit generated outputs together**

```bash
git add backend/scripts/export_contracts.py contracts frontend/console/src/generated frontend/console/package.json frontend/console/package-lock.json .gitlab-ci.yml
git commit -m "chore: export final V5 contracts"
```

### Task 11: Remove Legacy Routes, Scripts, And Tests

**Files:**
- Modify: `backend/services/control_api/src/control_api/main.py`
- Modify: `algorithm/services/algorithm_api/src/algorithm_api/main.py`
- Modify: `backend/services/runtime_api/src/runtime_api/main.py`
- Modify: `frontend/console/src/App.vue`
- Modify: `frontend/console/src/stores/agent-creation.ts`
- Modify: `docker-compose.yml`
- Modify: `Makefile`
- Delete: `backend/scripts/reset_hybrid_v4_data.py`
- Delete: `backend/scripts/upgrade_provider_execution.py`
- Delete: `backend/tests/unit/test_reset_hybrid_v4_data.py`
- Delete: `backend/tests/unit/test_upgrade_provider_execution.py`
- Delete: V2/V4-only route/runtime tests after V5 equivalents pass.
- Create: `backend/tests/seams/test_v5_legacy_absence.py`

**Interfaces:**
- Consumes: passing V5 API/browser E2E.
- Produces: no public or internal V2/V4 authoring/build/run/task/debug route, no legacy maintenance service/script, and no frontend call to `/api/v2` or `/api/v4`.

- [ ] **Step 1: Write executable absence assertions**

```python
def test_public_openapi_contains_only_v5_product_routes(control_openapi):
    exempt_platform_paths = {"/api/v2/auth/local-token", "/api/v2/auth/logout"}
    product_paths = [
        path for path in control_openapi["paths"]
        if path.startswith("/api/") and path not in exempt_platform_paths
    ]
    assert product_paths
    assert all(path.startswith("/api/v5/") for path in product_paths)
```

- [ ] **Step 2: Run and verify legacy paths are detected**

Run: `uv run pytest backend/tests/seams/test_v5_legacy_absence.py -q`

Expected: FAIL listing every remaining V2/V4 route/script/service reference.

- [ ] **Step 3: Delete legacy routes and scripts after V5 E2E exists**

Remove old decorators and forwarding helpers, retired frontend stores/components only used by legacy product routes, Compose `v4-data-reset` and `provider-execution-upgrade`, obsolete Make targets, and tests whose behavior is fully represented in V5. Preserve unrelated historical docs unless this task names them.

- [ ] **Step 4: Run absence and V5 regressions**

Run: `uv run pytest backend/tests/seams/test_v5_legacy_absence.py backend/tests/e2e/test_v5_human_first.py -q && ! rg -n '/(api|internal)/v(2|4)/(agent|workflow|run|human-task|capabilit|provider|graph|decision|project|compile|evolution)' backend/services algorithm/services frontend/console/src docker-compose.yml Makefile && test ! -e backend/scripts/reset_hybrid_v4_data.py && test ! -e backend/scripts/upgrade_provider_execution.py`

Expected: PASS; `rg` returns no matches and both script absence checks succeed.

- [ ] **Step 5: Commit cutover deletion**

```bash
git add -A backend/services algorithm/services frontend/console/src docker-compose.yml Makefile backend/scripts backend/tests
git commit -m "refactor: remove legacy V2 and V4 product paths"
```

### Task 12: Operations Documentation And Full Cutover Verification

**Files:**
- Modify: `docs/operations.md`
- Modify: `.gitlab-ci.yml`
- Create: `tests/fixtures/v5/p7/gate-report.json`

**Interfaces:**
- Consumes: all P7 commands and observed outputs.
- Produces: operator sequence for build, migrate, seed, readiness, reset, smoke, E2E, cutover, and rollback to the pre-cutover release; CI runs the same checks. Produces `tests/fixtures/v5/p7/gate-report.json` with `p7_status`, Task 11's `cutover_commit`, exact merge commits in `P2,P3,P4,P5,P6` order, Foundation values from both canonical files, and commands/results consumed by P9B.

- [ ] **Step 1: Add a documentation/CI assertion test**

```python
def test_operations_names_only_v5_maintenance_commands():
    text = Path("docs/operations.md").read_text()
    assert "v5-data-reset" in text
    assert "v4-data-reset" not in text
    assert "provider-execution-upgrade" not in text
```

- [ ] **Step 2: Run the assertion and verify old instructions fail**

Run: `uv run pytest backend/tests/seams/test_v5_legacy_absence.py -q`

Expected: FAIL until operations and CI use V5 commands only.

- [ ] **Step 3: Document and configure the exact cutover runbook**

Document maintenance guard, empty-volume migration, deterministic seed, `/ready` expected fields, `make v5-smoke`, Human-only E2E, legacy 404 behavior, and rollback by deploying the prior release plus restoring its database snapshot; never reinterpret V5 data as V2/V4.

- [ ] **Step 4: Run the complete verification matrix**

Run: `uv run ruff check contracts backend algorithm tests && uv run mypy && uv run python -m backend.scripts.export_contracts --check && uv run pytest -m "not e2e" && cd frontend/console && npm run typecheck && npm run test && npm run build`

Expected: PASS.

Run: `test "$(uv run alembic heads | wc -l)" -eq 1 && test "$(uv run alembic -c algorithm/alembic.ini heads | wc -l)" -eq 1 && docker compose down -v && docker compose build && docker compose run --rm migrate && docker compose run --rm algorithm-migrate && docker compose run --rm seed && docker compose up -d --wait && docker compose exec control-api python -m backend.scripts.v5_smoke && uv run pytest backend/tests/e2e/test_v5_human_first.py -m e2e -q && cd frontend/console && npm run test:e2e -- --config playwright.real.config.ts tests/e2e/v5-human-first-real.spec.ts`

Expected: PASS from empty volumes through final browser output; both migration head counts are 1; all services become ready.

- [ ] **Step 5: Write the gate report and commit operations/CI cutover**

Write `p7_status: PASSED` only after Step 4 passes, record the already-created Task 11 legacy-removal commit as `cutover_commit`, and validate that every recorded merge commit and the cutover commit are ancestors in exact `P2,P3,P4,P5,P6,cutover` order. P9B rejects a missing, uncommitted, or hash-mismatched report.

```bash
git add docs/operations.md .gitlab-ci.yml backend/tests/seams/test_v5_legacy_absence.py tests/fixtures/v5/p7/gate-report.json
git commit -m "docs: finalize V5 cutover runbook"
```

## Focused Verification

The fixed merge log must read P2, P3, P4, P5, P6 in that order. Then run:

```bash
uv run pytest backend/tests/seams -q
uv run pytest backend/tests/e2e/test_v5_human_first.py -m e2e -q
uv run python -m backend.scripts.export_contracts --check
test "$(uv run alembic heads | wc -l)" -eq 1
test "$(uv run alembic -c algorithm/alembic.ini heads | wc -l)" -eq 1
cd frontend/console
npm run typecheck
npm run test
npm run build
npm run test:e2e -- --config playwright.real.config.ts tests/e2e/v5-human-first-real.spec.ts
```

Expected: all commands pass; no mock routing is used; no automatic Provider is invoked; no V2/V4 path or script remains.

## Completion Criteria

- P2-P6 were merged in the exact fixed sequence with Foundation integrity and cumulative seam regressions after each merge.
- P3 real compiler output runs unchanged through P4, and P6 uses real Control APIs.
- Compose starts from empty volumes, both databases reach one head, deterministic seed is idempotent, and readiness reports Foundation/head evidence.
- Unsafe `v5-data-reset` fails before mutation; approved non-production reset, migrate, and reseed pass.
- The Human-only API and browser journey covers Goal, two Stages, three Actions, candidate confirmation, build/release, A, B revision/pass, checkpoint, gate, C, and final output.
- Final OpenAPI/JSON Schema/generated TypeScript exports are reproducible.
- Legacy V2/V4 routes, frontend calls, maintenance services, scripts, and superseded tests are removed.
- No public contract, ORM, or migration semantic change occurred outside P1; any such defect followed the explicit stop/rebase path.
- P8 may now add automatic Provider resolution/governance; P9B remains blocked until P8 and P9A also pass.
