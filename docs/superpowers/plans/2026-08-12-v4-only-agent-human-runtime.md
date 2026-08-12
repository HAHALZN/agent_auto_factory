# V4-only Agent/Human Runtime Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make explicit business steps the sole workflow-topology authority, remove legacy Capability Package planning/execution, and use only Agent or human providers for V4 Business Stages.

**Architecture:** `AgentCreationOrchestrator` retains the requirements ledger and confirmation state machine, but receives a Stage-first-only planner that derives previews and drafts from `goal.steps`. `StageProviderResolver` returns a tool-free constrained Agent candidate when allowed; otherwise Runtime dispatches an existing external human task. Capability catalog persistence, projections, direct invocation, and capability-worker are retired together so no old path can reappear.

**Tech Stack:** Python 3.11, FastAPI, SQLAlchemy/Alembic, Pydantic contracts, Vue 3/TypeScript, Docker Compose, pytest, Vitest.

## Global Constraints

- `goal.steps` is the only source of V4 topology; catalog data must not affect node count, order, or edges.
- Preserve `AgentSessionView.graph_candidate` and the atomic initial-confirmation transaction.
- No Capability Package, builtin capability seed, capability catalog endpoint, or capability-worker remains in the default local stack.
- A V4 Business Stage with no eligible Agent provider creates an external human task; it must not request a generated intermediate output from the user.
- Existing local data may be cleared; non-V4 legacy workflow execution must fail explicitly.
- Do not modify or revert unrelated working-tree changes.

---

## File Structure

- `algorithm/core/src/algorithm_core/v4_planning.py` (create): Stage-first preview/draft implementation and output-only clarification.
- `algorithm/core/src/algorithm_core/v2_orchestrator.py`: Depend on the new planning protocol instead of `GraphPlanner` capability planning.
- `algorithm/core/src/algorithm_core/execution.py`: Resolve only a constrained Agent candidate or an empty resolution for human fallback.
- `algorithm/services/algorithm_api/src/algorithm_api/main.py`: Remove catalog initialization/synchronization and construct the V4-only planner.
- `algorithm/services/algorithm_api/src/algorithm_api/models.py`: Remove `CapabilityProjectionRecord`.
- `algorithm/services/algorithm_api/src/algorithm_api/v2_catalog_repository.py` (delete): Retired catalog projection repository.
- `algorithm/migrations/versions/0009_retire_capability_projections.py` (create): Drop the Algorithm capability projection table.
- `backend/services/control_api/src/control_api/main.py`: Remove Capability Package routes, synchronization, package resolution, and package locks from releases/runs.
- `backend/services/runtime_api/src/runtime_api/main.py`, `sandbox.py`, `v2_runs.py`: Remove `CapabilityRuntimeClient` and direct package execution; retain Agent/human stage execution.
- `backend/services/capability_worker/` (delete): Retired direct capability runtime service.
- `backend/scripts/seed_development.py`: Seed identities only.
- `backend/packages/agent_sdk/src/agent_sdk/db/models.py`: Remove `CapabilityPackageRecord`.
- `backend/migrations/versions/0026_retire_capability_packages.py` (create): Delete/drop control capability package data and reject legacy execution.
- `contracts/python/agent_contracts/src/agent_contracts/v2.py`, contract schema/OpenAPI exports: Remove catalog/package and package-invocation models/routes; preserve V4 workflow and Agent runtime contracts.
- `docker-compose.yml`, `.env.example`, `Makefile`, `README.md`, `docs/operations.md`: Remove capability-worker configuration and diagnostics.
- Affected `algorithm/tests`, `backend/tests/unit`, `contracts/tests`, and `frontend/console/tests`: Replace legacy behavior coverage with V4-only planning and Agent/human fallback tests.

### Task 1: Establish the V4-only Planning Contract

**Files:**
- Create: `algorithm/core/src/algorithm_core/v4_planning.py`
- Modify: `algorithm/core/src/algorithm_core/v2_orchestrator.py`
- Modify: `algorithm/core/src/algorithm_core/__init__.py`
- Test: `algorithm/tests/test_v4_only_planning.py`

**Interfaces:**
- Consumes: `RequirementContextRevision`, `GoalCompiler`, `StageFirstPlanner`, `StageGraphCompiler`.
- Produces: `V4StagePlanner.preview(workspace_id, context, permissions) -> AgentPlanReview` and `V4StagePlanner.plan(session_id, workspace_id, context, permissions) -> WorkflowDraft`.

- [ ] **Step 1: Write failing preview tests**

```python
@pytest.mark.asyncio
async def test_preview_uses_only_explicit_steps_and_requests_output_fields() -> None:
    review = await V4StagePlanner().preview(
        workspace_id="workspace-1",
        context=context_with_steps(["论文爬取", "论文理解", "论文存储"]),
        permissions=frozenset(),
    )
    assert [item.title for item in review.items] == ["论文爬取", "论文理解", "论文存储"]
    assert review.pending_decision.fact_key == "output.fields"
    assert review.pending_decision.question.startswith("这个 Agent 最终必须交付")
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `uv run pytest algorithm/tests/test_v4_only_planning.py -v`

Expected: FAIL because `V4StagePlanner` does not exist.

- [ ] **Step 3: Implement `V4StagePlanner.preview`**

```python
class V4StagePlanner:
    async def preview(self, *, workspace_id: str, context: RequirementContextRevision,
                      permissions: frozenset[str]) -> AgentPlanReview:
        del workspace_id, permissions
        goal = GoalCompiler().compile(context)
        pending = None if goal.required_outputs else _output_fields_decision()
        return _business_stage_review(goal, context.revision, pending)
```

`_business_stage_review` must create one `AgentPlanItem` per `GoalNode`, preserve its dependencies, set only the final stage to `NEEDS_INPUT` when `output.fields` is pending, and leave every capability reference empty. `_output_fields_decision` must not derive suggestions from capabilities.

- [ ] **Step 4: Implement `V4StagePlanner.plan` and wire it into `AgentCreationOrchestrator`**

```python
async def plan(self, *, session_id: str, workspace_id: str,
               context: RequirementContextRevision,
               permissions: frozenset[str]) -> WorkflowDraft:
    del workspace_id, permissions
    proposals = StageFirstPlanner().propose(context)
    return WorkflowDraft(
        id=f"draft-{session_id}-{context.revision}",
        session_id=session_id,
        graph=StageGraphCompiler().compile(...),
        explanations=["业务步骤已按 Stage-first 规则编译"],
    )
```

Replace `GraphPlanner` constructor dependencies in `AgentCreationOrchestrator` with a narrow protocol declaring `preview` and `plan`. Preserve method signatures so control/API call sites remain stable.

- [ ] **Step 5: Run focused tests**

Run: `uv run pytest algorithm/tests/test_v4_only_planning.py algorithm/tests/test_v2_orchestrator.py -v`

Expected: PASS; the paper-analysis sentence renders three preview stages and only asks for final output fields.

- [ ] **Step 6: Review checkpoint**

Inspect: `git diff -- algorithm/core/src/algorithm_core/v4_planning.py algorithm/core/src/algorithm_core/v2_orchestrator.py algorithm/tests/test_v4_only_planning.py`

Do not commit unless explicitly authorized.

### Task 2: Remove Capability-based Planning and Projection APIs

**Files:**
- Delete: `algorithm/core/src/algorithm_core/v2_catalog.py`
- Delete: `algorithm/core/src/algorithm_core/v2_presenter.py`
- Delete: `algorithm/services/algorithm_api/src/algorithm_api/v2_catalog_repository.py`
- Modify: `algorithm/core/src/algorithm_core/v2_planning.py`
- Modify: `algorithm/core/src/algorithm_core/__init__.py`
- Modify: `algorithm/services/algorithm_api/src/algorithm_api/main.py`
- Modify: `algorithm/services/algorithm_api/src/algorithm_api/models.py`
- Create: `algorithm/migrations/versions/0009_retire_capability_projections.py`
- Test: `algorithm/tests/test_algorithm_api_v4_only.py`

**Interfaces:**
- Consumes: `V4StagePlanner` from Task 1.
- Produces: Algorithm API has no `/internal/v2/capability-catalog` route and no `CapabilityProjectionRecord` table.

- [ ] **Step 1: Write failing API and migration tests**

```python
def test_algorithm_api_has_no_capability_catalog_route() -> None:
    paths = {route.path for route in app.routes}
    assert "/internal/v2/capability-catalog" not in paths

def test_retire_capability_projection_migration_drops_projection_table() -> None:
    assert "capability_catalog_projection" in migration.upgrade_operations
```

- [ ] **Step 2: Run tests to verify failure**

Run: `uv run pytest algorithm/tests/test_algorithm_api_v4_only.py -v`

Expected: FAIL because the route and projection implementation still exist.

- [ ] **Step 3: Delete legacy planning implementation and projection code**

Remove `CandidateRetriever`, `BeamSearchPlanner`, catalog imports, capability-template fallback code, semantic catalog construction, and `sync_capability_catalog`. Construct `AgentCreationOrchestrator(V4StagePlanner(), ...)` and `AgentDesignOrchestrator(V4StagePlanner())`. Remove `CapabilityProjectionRecord` from ORM metadata and delete its repository.

- [ ] **Step 4: Add the Algorithm migration**

Create a linear Alembic migration with `down_revision = "0008_workflow_graph_v4"`. In `upgrade()`, drop `capability_catalog_projection`; in `downgrade()`, recreate its former schema/indexes exactly from the preceding migration/model definition. Update reset-head constants and reset tests if the Algorithm head changes.

- [ ] **Step 5: Run focused tests and Alembic head checks**

Run: `uv run pytest algorithm/tests/test_algorithm_api_v4_only.py algorithm/tests/test_v4_only_planning.py -v && uv run alembic -c algorithm/alembic.ini heads`

Expected: PASS; exactly one Algorithm head is the new retirement migration.

- [ ] **Step 6: Review checkpoint**

Inspect: `git diff -- algorithm/core algorithm/services/algorithm_api algorithm/migrations`

Do not commit unless explicitly authorized.

### Task 3: Make Provider Resolution Agent-or-Human Only

**Files:**
- Modify: `algorithm/core/src/algorithm_core/execution.py`
- Modify: `backend/services/runtime_api/src/runtime_api/v2_runs.py`
- Modify: `backend/services/runtime_api/src/runtime_api/sandbox.py`
- Modify: `backend/services/runtime_api/src/runtime_api/main.py`
- Test: `algorithm/tests/test_stage_provider_resolver.py`
- Test: `backend/tests/unit/test_business_stage_runtime.py`

**Interfaces:**
- Consumes: `BusinessStageSpec`, `AgentRuntimeClient`, existing external human-task dispatcher.
- Produces: `StageProviderResolver.resolve(stage, state, actor_permissions, attempted_refs) -> ProviderResolution` with either one tool-free Agent candidate or no candidates; runtime uses no `CapabilityPackageSpec` or `CapabilityRuntimeClient`.

- [ ] **Step 1: Write failing resolver tests**

```python
def test_resolver_creates_tool_free_agent_when_policy_allows_agent() -> None:
    resolution = StageProviderResolver().resolve(
        stage=agent_allowed_stage(), state={}, actor_permissions=frozenset()
    )
    assert resolution.candidates[0].provider_type == "agent"
    assert resolution.candidates[0].agent_spec["tool_allowlist"] == []

def test_resolver_returns_no_candidates_when_agent_is_disallowed() -> None:
    assert not StageProviderResolver().resolve(
        stage=human_only_stage(), state={}, actor_permissions=frozenset()
    ).candidates
```

- [ ] **Step 2: Run tests to verify failure**

Run: `uv run pytest algorithm/tests/test_stage_provider_resolver.py -v`

Expected: FAIL because the resolver requires packages and requires at least one safe tool for Agent delegation.

- [ ] **Step 3: Simplify `StageProviderResolver`**

Remove all package/capability scoring and direct-provider rejection loops. Remove `packages` from `resolve`; if the stage policy allows Agent delegation and `agent` provider type, return one `ProviderResolutionCandidate` built from a `ConstrainedAgentSpec` with `tool_allowlist=[]`. Otherwise return no candidates and an empty rejection list.

- [ ] **Step 4: Remove direct-provider execution paths**

Delete `CapabilityRuntimeClient`, package lookup, referenced-capability branches, and `WorkflowNode.ref` execution from runtime/sandbox. Construct `WorkflowProductionExecutor(AgentRuntimeClient(settings))` and `WorkflowSandboxExecutor()` with only V4 stage behavior. If sandbox has no Agent runtime mock, return deterministic contract-shaped mock output; production invokes Agent then uses the existing `DISPATCH_HUMAN_TASK` policy path.

- [ ] **Step 5: Add runtime fallback test and run it**

```python
@pytest.mark.asyncio
async def test_no_agent_provider_dispatches_external_human_task() -> None:
    result = await executor.execute(request_for_human_only_stage())
    assert result.status is WorkflowRunStatus.WAITING_EXTERNAL
    assert human_task_repository.created[0].stage_id == "stage_1_business_step_1"
```

Run: `uv run pytest algorithm/tests/test_stage_provider_resolver.py backend/tests/unit/test_business_stage_runtime.py -v`

Expected: PASS; no code reaches a package invocation URL.

- [ ] **Step 6: Review checkpoint**

Inspect: `git diff -- algorithm/core/src/algorithm_core/execution.py backend/services/runtime_api`

Do not commit unless explicitly authorized.

### Task 4: Retire Capability Package Persistence, APIs, and Seed Data

**Files:**
- Modify: `backend/packages/agent_sdk/src/agent_sdk/db/models.py`
- Modify: `backend/scripts/seed_development.py`
- Modify: `backend/services/control_api/src/control_api/main.py`
- Modify: `contracts/python/agent_contracts/src/agent_contracts/v2.py`
- Modify: `contracts/python/agent_contracts/src/agent_contracts/__init__.py`
- Create: `backend/migrations/versions/0026_retire_capability_packages.py`
- Test: `backend/tests/unit/test_v4_only_control_api.py`
- Test: `contracts/tests/test_v4_contracts.py`

**Interfaces:**
- Consumes: V4-only runtime from Task 3.
- Produces: Control API does not expose `/api/v2/capability-catalog` or `/api/v2/capability-packages`; releases/runs carry no package locks or packages.

- [ ] **Step 1: Write failing route and seed tests**

```python
def test_control_api_does_not_expose_capability_package_routes() -> None:
    paths = {route.path for route in app.routes}
    assert "/api/v2/capability-catalog" not in paths
    assert "/api/v2/capability-packages" not in paths

@pytest.mark.asyncio
async def test_development_seed_creates_identity_without_capability_packages() -> None:
    await seed()
    assert await capability_package_count() == 0
```

- [ ] **Step 2: Run tests to verify failure**

Run: `uv run pytest backend/tests/unit/test_v4_only_control_api.py contracts/tests/test_v4_contracts.py -v`

Expected: FAIL because routes, models, and seed package creation remain.

- [ ] **Step 3: Remove package surfaces and release dependencies**

Remove package models/imports/routes from Control API and contracts. Remove `_sync_capability_catalog`, `_executable_catalog_packages`, package resolution in release/run requests, and `CapabilityPackageLock` construction. V4 releases must reject a graph with non-empty `capability_refs`; V4 drafts produced by Task 1 already have none.

- [ ] **Step 4: Remove package persistence and seed behavior**

Remove `CapabilityPackageRecord` from ORM metadata and remove `_package_capability`, `builtin_definitions`, and package upsert code from the seed script. Keep organization, workspace, membership, and local-user seed behavior unchanged.

- [ ] **Step 5: Add the Control migration**

Create a linear migration with `down_revision = "0025_hybrid_stage_v4"`. Delete `control.capability_packages` rows before dropping the table and its indexes. In `downgrade()`, recreate the exact table/indexes from the prior model. Add a migration test that starts with a package row, upgrades, and confirms the table is absent.

- [ ] **Step 6: Run focused tests and contract export**

Run: `uv run pytest backend/tests/unit/test_v4_only_control_api.py contracts/tests/test_v4_contracts.py -v && uv run python -m backend.scripts.export_contracts --check`

Expected: PASS; generated contracts contain no package/catalog operation or schema.

- [ ] **Step 7: Review checkpoint**

Inspect: `git diff -- backend/packages/agent_sdk backend/services/control_api backend/scripts contracts backend/migrations`

Do not commit unless explicitly authorized.

### Task 5: Remove Capability Worker From the Local Stack and Documentation

**Files:**
- Delete: `backend/services/capability_worker/`
- Modify: `pyproject.toml`
- Modify: `uv.lock`
- Modify: `docker-compose.yml`
- Modify: `.env.example`
- Modify: `Makefile`
- Modify: `README.md`
- Modify: `docs/operations.md`
- Test: `backend/tests/unit/test_compose_v4_only.py`

**Interfaces:**
- Consumes: Runtime no longer imports `capability_worker` or capability client.
- Produces: Default and all-profile Compose configurations contain no `capability-worker`; no capability-worker package is installed in the runtime image.

- [ ] **Step 1: Write failing Compose assertions**

```python
def test_compose_has_no_capability_worker() -> None:
    compose = yaml.safe_load(Path("docker-compose.yml").read_text())
    assert "capability-worker" not in compose["services"]
    assert "CAPABILITY_WORKER_BASE_URL" not in str(compose)
```

- [ ] **Step 2: Run test to verify failure**

Run: `uv run pytest backend/tests/unit/test_compose_v4_only.py -v`

Expected: FAIL because Compose still declares the service and dependent URLs.

- [ ] **Step 3: Delete service/package configuration**

Delete the service package. Remove its workspace member/dependencies from `pyproject.toml`, regenerate `uv.lock`, remove `CAPABILITY_WORKER_BASE_URL`, host port `18003`, service health checks, and `runtime-api` dependency from Compose. Remove capability-worker logs/endpoints from Makefile and documentation.

- [ ] **Step 4: Document runtime behavior**

Update README and operations instructions to state that V4 topology is business-stage-only, direct builtin capability execution is retired, and an unconfigured/unavailable Agent provider creates an external human task. Retain the base versus `--profile llm` startup paths.

- [ ] **Step 5: Run static Compose and package validation**

Run: `docker compose config --quiet && docker compose --profile tools --profile maintenance --profile llm config --services && uv lock --check && uv run pytest backend/tests/unit/test_compose_v4_only.py -v`

Expected: PASS; no rendered service list contains `capability-worker`.

- [ ] **Step 6: Review checkpoint**

Inspect: `git diff -- docker-compose.yml .env.example pyproject.toml uv.lock Makefile README.md docs/operations.md`

Do not commit unless explicitly authorized.

### Task 6: Regenerate Contracts and Execute End-to-End Verification

**Files:**
- Modify: `contracts/openapi/*.json`
- Modify: `contracts/schemas/*.json`
- Modify: `frontend/console/src/types.ts`
- Modify: `frontend/console/tests/agent-creation-page.test.ts`
- Modify: `frontend/console/tests/agent-creation-store.test.ts`
- Test: `backend/tests/integration/test_v4_only_human_fallback.py`

**Interfaces:**
- Consumes: Tasks 1-5.
- Produces: Generated contracts and frontend types contain only live V4 Agent/Human workflow surfaces.

- [ ] **Step 1: Write failing end-to-end tests**

```python
async def test_paper_analysis_creates_v4_graph_then_human_task_without_agent_runtime():
    session = await create_session("包括论文爬取，论文理解，论文存储")
    assert [item.title for item in session.solution.plan_review.items] == ["论文爬取", "论文理解", "论文存储"]
    confirmed = await confirm_with_output_fields(session, ["paper_analysis_report"])
    assert confirmed.draft.graph.version == "v4"
    run = await start_release_without_agent_runtime(confirmed)
    assert run.status == "WAITING_EXTERNAL"
```

- [ ] **Step 2: Run tests to verify failure**

Run: `uv run pytest backend/tests/integration/test_v4_only_human_fallback.py frontend/console/tests/agent-creation-page.test.ts -v`

Expected: FAIL until package paths and V4-only fallback are fully removed.

- [ ] **Step 3: Export contracts and regenerate frontend types**

Run: `uv run python -m backend.scripts.export_contracts && cd frontend/console && npm run generate:api`

Remove obsolete capability catalog frontend types, mocks, navigation, and test fixtures. Keep `AgentSessionView.graph_candidate`, V4 graph types, and human task types.

- [ ] **Step 4: Implement/revise integration fixtures**

Use a V4 draft/release with no package lock and an execution policy that allows Agent delegation then human dispatch. Stub Agent runtime as unavailable and assert the durable human task contains stage input/output contracts and the run status is `WAITING_EXTERNAL`.

- [ ] **Step 5: Run the complete verification suite**

Run: `docker compose config --quiet && uv lock --check && uv run ruff check contracts backend algorithm tests && uv run mypy && uv run pytest -m "not integration and not e2e" && cd frontend/console && npm run typecheck && npm run test -- --run && npm run build`

Expected: all commands pass. If unrelated pre-existing lint failures remain, record their exact paths separately and do not modify unrelated code.

- [ ] **Step 6: Perform isolated Compose smoke test**

Run: `COMPOSE_PROJECT_NAME=agent_factory_v4only docker compose up -d --wait`

Verify with: `COMPOSE_PROJECT_NAME=agent_factory_v4only docker compose ps`, `curl --fail http://127.0.0.1:18106/ready`, `curl --fail http://127.0.0.1:18002/ready`, and `curl --fail http://127.0.0.1:17700/control/ready`.

Expected: all default services are healthy; no capability-worker container exists; do not run against existing local volumes.

- [ ] **Step 7: Review checkpoint**

Inspect: `git diff --check && git status --short`

Do not commit unless explicitly authorized.
