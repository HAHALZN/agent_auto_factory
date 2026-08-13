# V5 Capability, Provider, Binding Registry, and SDK Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build separately versioned Capability, Provider, Capability-Provider Binding, and Provider Executor registries, an authoring SDK and immutable Bundle import path, migrate all built-ins, and execute only Snapshot-locked `executor_ref` requests with durable duplicate-delivery protection.

**Architecture:** Put internal registry authoring primitives in `agent_sdk.registry` so bundles declare four independent P1 resources rather than embedding Provider implementation in Capability semantics. Control API repositories persist immutable versions and enforce separate transition maps over P1's shared `RegistryStatus`; a development importer discovers immutable bundle entry points and inserts exact versions. The capability worker loads only deployment-approved Executor entry points and dispatches a request's Snapshot-locked Capability/Binding/Provider/Executor references; it has no runtime Catalog resolver.

**Tech Stack:** Python 3.11, Pydantic 2, FastAPI, SQLAlchemy 2 asyncio, PostgreSQL/RLS, `importlib.metadata` entry points, pytest 8, pytest-asyncio, Ruff, mypy.

## Global Constraints

- Start from the exact P1 Foundation Commit recorded in `contracts/foundation/v5-foundation.json`; run `make v5-foundation-check` before Task 1 and final acceptance.
- Verify every consumed Foundation fixture against `contracts/fixtures/v5/foundation-manifest.json`; do not use another freeze/fixture manifest path.
- P1 alone owns `contracts/python/agent_contracts/**`, `contracts/schemas/**`, `contracts/openapi/**`, `backend/packages/agent_sdk/src/agent_sdk/db/v5_models.py`, `backend/migrations/**`, `algorithm/migrations/**`, exported OpenAPI, JSON Schema, and generated TypeScript. P5 must not edit any of them.
- Consume P1's separate Capability, Provider, CapabilityProviderBinding, ProviderExecutor, HumanProviderTemplate contracts and ORM records exactly; `CapabilityDefinition` must not gain a `provider`, implementation module, Executor, Prompt, Secret, or deployment field.
- Do not add an ORM alias, compatibility field, local public enum, migration, generated file, or V2/V4 adapter to compensate for a Foundation mismatch.
- If a required P1 contract, state, ORM record, unique constraint, RLS policy, permission, error category, Fixture field, or migration grant is missing or contradictory, stop the affected task. Add a focused failing reproduction under `backend/tests/foundation_defects/`, record Foundation Commit/manifest hash and exact command/output, notify P1, and make no production workaround. Resume only after P1 publishes a new Foundation Commit, all tracks rebase, and the verifier passes.
- Registry lifecycles are independent transition maps over P1's frozen `RegistryStatus`: Capability `DRAFT -> REVIEWED -> VERIFIED -> DEPRECATED -> RETIRED`; Provider `DRAFT -> TESTED -> APPROVED -> ACTIVE`, with `ACTIVE -> DEGRADED|SUSPENDED|RETIRED`, `DEGRADED -> ACTIVE|SUSPENDED|RETIRED`, and `SUSPENDED -> ACTIVE|RETIRED`; Binding `DRAFT -> REVIEWED -> VERIFIED -> DEPRECATED -> RETIRED`; Executor `DRAFT -> TESTED -> APPROVED -> ACTIVE`, with the same ACTIVE/DEGRADED/SUSPENDED/RETIRED operational edges as Provider. A repository rejects statuses outside its map even though P1 uses one enum.
- Registry version rows are immutable. Lifecycle changes update only P1's `status` projection under a row lock and append P1-frozen audit records; semantic JSON and `content_sha256` never change in place.
- Capability semantics, Provider implementation, CapabilityProviderBinding adaptation, and ProviderExecutor deployment adapter are separate resources with separate content hashes and CRUD endpoints.
- Human Provider templates are not Capability definitions, and `HUMAN_GATE` is not a Provider. P5 does not create fake Human capabilities or register people.
- Bundle discovery uses `agent_factory.registry_bundles`; deployment Executor discovery uses `agent_factory.provider_executors`. A Bundle cannot register or ship a deployment Executor allowlist.
- The worker must execute only a P1-frozen Invocation plus its Snapshot candidate's exact `provider_ref`, `capability_binding_ref`, and `executor_ref` (`id`, integer `version`, `content_sha256`), and the referenced Executor's `artifact_sha256`/`config_sha256`. It must not query Control API, Algorithm API, Capability Registry, Provider Registry, Binding Registry, package Catalog, or entry-point bundles per Invocation.
- There is no runtime open Catalog resolver in P5. Provider matching/ranking and Build-time resolver work belong to P8; P5's worker rejects requests without complete Snapshot locks.
- Redis is not authoritative duplicate protection. Persist the terminal worker result on P1-owned Invocation delivery storage before acknowledging; Redis may not be added as a correctness dependency.
- Every built-in Capability/Provider/Binding is authored through the new decorators; delete transitional synthesis from `definitions.py`, `provider_specs.py`, and `bindings.py` only after parity tests prove IDs, versions, schemas, implementation refs, and hashes.
- Keep P5's fixture manifest at `algorithm/capabilities/tests/fixtures/v5/registry-manifest.json`; include `schema_version`, canonical content hash, Foundation Commit, and `generator_plan: P5`.
- Each task is independently reviewable and ends with focused tests passing and one small commit. The implementation worker must make the listed commits; this planning task itself does not commit.

---

## Scope And Non-Goals

P5 owns package-scoped decorators, immutable Registry bundles, separate Registry repositories and CRUD/lifecycle APIs, deployment Executor allowlisting, migration of built-in declarations, development seed/import, and capability-worker execution of Snapshot-locked requests with duplicate-delivery replay.

P5 does not derive `CapabilityRequirement`, rank or resolve Providers, create `CapabilityGap`, compile a Release/Snapshot, implement runtime governance, execute Human Tasks, update console UI, change Compose, or cut over production. P8 owns resolver/governance; P7 owns integration/cutover.

## Frozen Foundation Interfaces

Before implementation, verify these exact P1 exports exist in `agent_contracts` and use them directly: `CapabilityDefinition`, `CapabilityDefinitionView`, `ProviderDefinition`, `ProviderDefinitionView`, `CapabilityProviderBinding`, `CapabilityProviderBindingView`, `ProviderExecutor`, `ProviderExecutorView`, `HumanProviderTemplate`, `HumanProviderTemplateView`, `RegistryStatus`, `RegistryStatusTransitionRequest`, `ProviderKind`, `ResourceRefV5`, `LockedProviderCandidate`, `Invocation`, `InvocationStatus`, `LockedProviderExecutionRequest`, `LockedProviderExecutionResult`, `V5ErrorCode`, `V5ErrorDetail`, `V5ErrorResponse`, and `content_sha256`. `RegistryBundle` and decorator metadata are P5-internal types; P5 does not add or export a public contract.

Verify these exact P1 ORM classes exist in `agent_sdk.db.v5_models` and use no aliases: `CapabilityDefinitionRecord`, `ProviderDefinitionRecord`, `CapabilityProviderBindingRecord`, `ProviderExecutorRecord`, `RegistryLifecycleEventRecord`, `RegistryImportRecord`, and `InvocationRecord`. `InvocationRecord.request_sha256`, `result`, `lease_expires_at`, and `claimed_by` are the durable duplicate-delivery fields.

The P1 routers freeze the complete P5 API surface. P5 replaces only their `501` bodies: collection `GET/POST` for `/api/v5/capabilities`, `/api/v5/providers`, `/api/v5/capability-provider-bindings`, and `/api/v5/provider-executors`; `POST /api/v5/capabilities/{resource_id}/status-transitions`; `POST /api/v5/providers/{resource_id}/status-transitions`; and `POST /internal/v5/invocations`. Binding and Executor lifecycle transitions remain repository/import operations because P1 freezes no public transition route for them. P5 adds no public contract or route. Version selection uses the P1-frozen query/body fields rather than a new item/version path.

The implementation must preserve these SDK and worker interfaces exactly:

```python
class RegistryBundleBuilder:
    def capability(self, **metadata: object) -> Callable[[type[BaseModel]], type[BaseModel]]: ...
    def provider(self, **metadata: object) -> Callable[[Callable[..., Awaitable[BaseModel]]], Callable[..., Awaitable[BaseModel]]]: ...
    def binding(self, **metadata: object) -> Callable[[object], object]: ...
    def bundle(self) -> RegistryBundle: ...

class DeployedProviderExecutor(Protocol):
    @property
    def ref(self) -> ResourceRefV5: ...
    @property
    def provider_kinds(self) -> frozenset[ProviderKind]: ...
    async def execute(self, request: LockedProviderExecutionRequest) -> LockedProviderExecutionResult: ...

class LockedExecutionService:
    async def execute(self, request: LockedProviderExecutionRequest) -> LockedProviderExecutionResult: ...
```

## File Structure

- Create `backend/packages/agent_sdk/src/agent_sdk/registry/__init__.py`: stable SDK exports.
- Create `backend/packages/agent_sdk/src/agent_sdk/registry/decorators.py`: Capability, Provider, and Binding decorators with schema/signature validation.
- Create `backend/packages/agent_sdk/src/agent_sdk/registry/bundles.py`: immutable bundle builder, canonical hash, and `agent_factory.registry_bundles` discovery.
- Create `backend/packages/agent_sdk/src/agent_sdk/registry/executors.py`: deployment-only exact-reference Executor registry and entry-point loader.
- Create `backend/services/control_api/src/control_api/v5_registry/__init__.py`: Registry behavior package boundary.
- Create `backend/services/control_api/src/control_api/v5_registry/repositories.py`: four workspace-scoped immutable version repositories and lifecycle event appenders.
- Modify `backend/services/control_api/src/control_api/v5.py`: replace only P1's frozen Registry collection and status-transition `501` handlers.
- Create `backend/scripts/import_v5_registry_bundles.py`: non-production immutable entry-point import and audit.
- Modify `backend/scripts/seed_development.py`: invoke the importer after identity seeding and remove V2 package synthesis after the Task 5 parity gate passes.
- Create `algorithm/capabilities/src/builtin_capabilities/v5_bundle.py`: one immutable built-in V5 Registry Bundle entry point.
- Modify `algorithm/capabilities/src/builtin_capabilities/files.py`: decorate built-in implementations with separate definitions.
- Modify `algorithm/capabilities/src/builtin_capabilities/literature.py`: decorate built-in implementations.
- Modify `algorithm/capabilities/src/builtin_capabilities/literature_acquisition.py`: decorate built-in implementations.
- Modify `algorithm/capabilities/src/builtin_capabilities/paper.py`: decorate built-in implementations.
- Modify `algorithm/capabilities/src/builtin_capabilities/runtime_adapters.py`: decorate built-in implementation Providers without owning deployment Executors.
- Modify `algorithm/capabilities/src/builtin_capabilities/bundle.py`: delegate to the V5 bundle and remove transitional `CapabilitySpec.provider` synthesis.
- Delete `algorithm/capabilities/src/builtin_capabilities/provider_specs.py`: remove built-in Capability-to-Provider synthesis after parity.
- Delete `algorithm/capabilities/src/builtin_capabilities/bindings.py`: remove process-global binding map after all decorators are local to the Bundle builder.
- Modify `algorithm/capabilities/src/builtin_capabilities/definitions.py`: retain presentation/schema helper data only; remove `BuiltinCapabilityDefinition.executor_ref`-driven V5 construction.
- Modify `algorithm/capabilities/pyproject.toml`: replace the bundle entry-point group with `agent_factory.registry_bundles`.
- Create `algorithm/capabilities/tests/fixtures/v5/registry-manifest.json`: P5 built-in bundle provenance/hashes.
- Create `algorithm/capabilities/tests/test_v5_registry_sdk.py`: decorator, bundle, duplicate, and parity tests.
- Create `backend/tests/unit/test_v5_registry_repositories.py`: independent lifecycle and immutability tests.
- Create `backend/tests/integration/test_v5_registry_api.py`: CRUD/auth/workspace/API tests on P1 schema.
- Create `backend/tests/unit/test_import_v5_registry_bundles.py`: importer idempotency/conflict/production guard tests.
- Create `backend/services/capability_worker/src/capability_worker/v5_worker/__init__.py`: worker V5 behavior package boundary.
- Create `backend/services/capability_worker/src/capability_worker/v5_worker/executor_registry.py`: startup deployment allowlist.
- Create `backend/services/capability_worker/src/capability_worker/v5_worker/persistence.py`: P1 Invocation delivery reserve/replay/finalize repository.
- Create `backend/services/capability_worker/src/capability_worker/v5_worker/service.py`: exact locked request validation and execution.
- Modify `backend/services/capability_worker/src/capability_worker/v5.py`: replace only P1's frozen `/internal/v5/invocations` `501` handler.
- Modify `backend/services/capability_worker/src/capability_worker/main.py`: initialize/dispose the worker database used by the mounted P1 V5 router; preserve V2 until P7.
- Modify `backend/services/capability_worker/src/capability_worker/entrypoints.py`: return only deployment-approved V5 Executors.
- Modify `backend/services/capability_worker/src/capability_worker/executor_factory.py`: construct exact V5 Executor definitions/allowlist.
- Create `backend/tests/unit/test_v5_locked_worker.py`: lock validation, no-Catalog, hash, and replay tests.
- Create `backend/tests/integration/test_v5_invocation_delivery.py`: duplicate concurrency/crash/restart tests.

### Task 1: Foundation Gate And Separate SDK Declarations

**Files:**
- Create: `backend/packages/agent_sdk/src/agent_sdk/registry/__init__.py`
- Create: `backend/packages/agent_sdk/src/agent_sdk/registry/decorators.py`
- Create: `algorithm/capabilities/tests/test_v5_registry_sdk.py`

**Interfaces:**
- Consumes: P1 `CapabilityDefinition`, `ProviderDefinition`, `CapabilityProviderBinding`, `ResourceRefV5`, `RegistryStatus`, `content_sha256`, Pydantic model schemas, and async callable annotations.
- Produces: `RegistryBundleBuilder.capability`, `.provider`, `.binding`, plus immutable declaration collection with no process-global registry.

- [ ] **Step 1: Run the Foundation verifier**

Run:

```bash
make v5-foundation-check
```

Expected: exit 0 and `V5 foundation check passed`. Any missing P1 type/table/constraint is a Foundation defect and stops implementation.

- [ ] **Step 2: Verify all P5 frozen prerequisites**

```python
def test_p5_foundation_has_registry_and_worker_seams() -> None:
    assert hasattr(v5_models, "RegistryLifecycleEventRecord")
    assert hasattr(v5_models, "RegistryImportRecord")
    invocation = v5_models.InvocationRecord.__table__.c
    assert {"request_sha256", "result", "lease_expires_at", "claimed_by"} <= invocation.keys()
    paths = control_app.openapi()["paths"]
    assert REQUIRED_REGISTRY_COLLECTION_AND_TRANSITION_PATHS <= paths.keys()
    assert "/internal/v5/invocations" in worker_app.openapi()["paths"]
```

Place this test in `algorithm/capabilities/tests/test_v5_registry_sdk.py`.

Run: `uv run pytest algorithm/capabilities/tests/test_v5_registry_sdk.py::test_p5_foundation_has_registry_and_worker_seams -v`

Expected: PASS. Any failure invokes the standard Foundation defect stop path in Global Constraints; do not add a P5 contract, ORM class, route, or migration.

- [ ] **Step 3: Write failing separation and schema derivation tests**

```python
class EchoInput(BaseModel):
    value: str


class EchoOutput(BaseModel):
    result: str


builder = RegistryBundleBuilder(bundle_id="test.echo", bundle_version=1)


@builder.capability(id="text.echo", version=1, name="Echo text", description="Return the input text")
class EchoCapability(BaseModel):
    Input = EchoInput
    Output = EchoOutput


@builder.provider(
    id="text.echo.python",
    version=1,
    kind=ProviderKind.FUNCTION,
    implementation_ref="builtin_capabilities.echo:execute",
)
async def execute(context: ProviderContext, input: EchoInput) -> EchoOutput:
    return EchoOutput(result=input.value)


@builder.binding(
    id="text.echo.python-binding",
    version=1,
    capability_ref=ResourceRefV5(id="text.echo", version=1, content_sha256=CAPABILITY_HASH),
    provider_ref=ResourceRefV5(id="text.echo.python", version=1, content_sha256=PROVIDER_HASH),
    input_adapter_ref=None,
    output_adapter_ref=None,
)
class EchoBinding:
    pass


def test_capability_provider_and_binding_are_separate_hashed_resources() -> None:
    bundle = builder.bundle()
    assert bundle.capabilities[0].model_dump().keys().isdisjoint({"provider", "executor_ref", "implementation_ref"})
    assert bundle.providers[0].implementation_ref.endswith(":execute")
    assert bundle.bindings[0].capability_ref.id == "text.echo"
    assert len({bundle.capabilities[0].content_sha256, bundle.providers[0].content_sha256, bundle.bindings[0].content_sha256}) == 3
```

- [ ] **Step 4: Run the SDK test to verify failure**

Run: `uv run pytest algorithm/capabilities/tests/test_v5_registry_sdk.py -v`

Expected: FAIL with `ModuleNotFoundError: No module named 'agent_sdk.registry'`.

- [ ] **Step 5: Implement package-scoped decorators**

The builder stores declarations on its instance, derives JSON Schema from `Input`/`Output`, requires Provider functions to be async with `(ProviderContext, InputModel) -> OutputModel`, validates Binding references against declarations in the same bundle, computes P1 canonical hashes, and returns original class/function objects unchanged.

```python
def provider(self, **metadata: object) -> Callable[[ProviderCallable], ProviderCallable]:
    def decorate(function: ProviderCallable) -> ProviderCallable:
        if not inspect.iscoroutinefunction(function):
            raise TypeError("Provider implementation must be async")
        input_type, output_type = _provider_types(function)
        definition = ProviderDefinition(
            **metadata,
            input_schema=TypeAdapter(input_type).json_schema(),
            output_schema=TypeAdapter(output_type).json_schema(),
        )
        self._add_provider(definition.model_copy(update={"content_sha256": content_sha256(definition)}))
        self._implementations[definition.ref] = function
        return function
    return decorate
```

Duplicate `(id, version)` within each resource type is rejected. Use globally distinct IDs across resource types (`artifact.bind`, `artifact.bind.python`, `artifact.bind.python-binding`) so references and audit output remain unambiguous. No module-level `_BINDINGS` or singleton builder is created.

- [ ] **Step 6: Add negative tests and run**

Add tests for sync Provider functions, non-Pydantic input/output, duplicate versions, Capability metadata containing Provider fields, unknown Binding refs, and direct Executor declaration in a Bundle.

Run: `uv run pytest algorithm/capabilities/tests/test_v5_registry_sdk.py -v`

Expected: PASS with each invalid declaration raising its exact `TypeError`/`ValueError`.

- [ ] **Step 7: Commit SDK declarations**

```bash
git add backend/packages/agent_sdk/src/agent_sdk/registry/__init__.py backend/packages/agent_sdk/src/agent_sdk/registry/decorators.py algorithm/capabilities/tests/test_v5_registry_sdk.py
git commit -m "feat(sdk): separate V5 registry declarations"
```

### Task 2: Immutable Registry Bundles And Entry-Point Discovery

**Files:**
- Create: `backend/packages/agent_sdk/src/agent_sdk/registry/bundles.py`
- Modify: `backend/packages/agent_sdk/src/agent_sdk/registry/__init__.py`
- Extend: `algorithm/capabilities/tests/test_v5_registry_sdk.py`

**Interfaces:**
- Consumes: P5-internal `RegistryBundle`, declaration builder from Task 1, and `importlib.metadata.entry_points`.
- Produces: `RegistryBundleBuilder.bundle() -> RegistryBundle` and `load_registry_bundles() -> tuple[RegistryBundle, ...]`.

- [ ] **Step 1: Write failing canonical/duplicate discovery tests**

```python
def test_bundle_hash_covers_all_resource_hashes_and_not_implementations() -> None:
    bundle = complete_builder().bundle()
    expected = content_sha256({
        "bundle_id": bundle.id,
        "bundle_version": bundle.version,
        "capabilities": [item.model_dump(mode="json") for item in bundle.capabilities],
        "providers": [item.model_dump(mode="json") for item in bundle.providers],
        "bindings": [item.model_dump(mode="json") for item in bundle.bindings],
        "human_provider_templates": [item.model_dump(mode="json") for item in bundle.human_provider_templates],
    })
    assert bundle.content_sha256 == expected


def test_discovery_rejects_duplicate_resource_version_across_bundles(monkeypatch) -> None:
    monkeypatch.setattr(bundles, "entry_points", duplicate_bundle_points)
    with pytest.raises(ValueError, match="duplicate CapabilityDefinition text.echo@1"):
        load_registry_bundles()
```

- [ ] **Step 2: Run tests and verify discovery is absent**

Run: `uv run pytest algorithm/capabilities/tests/test_v5_registry_sdk.py -k bundle -v`

Expected: FAIL importing `load_registry_bundles`.

- [ ] **Step 3: Implement immutable discovery**

Load only `entry_points(group="agent_factory.registry_bundles")`; each point must return `RegistryBundle`. Recompute bundle/resource hashes, reject duplicate bundle identity and duplicate resource `(type, id, version)`, sort by `(bundle.id, bundle.version)`, and return a tuple. The Bundle contains serializable definitions and implementation references, not Python callable objects, secrets, `DeployedProviderExecutor` instances, or deployment allowlists.

- [ ] **Step 4: Run bundle tests**

Run: `uv run pytest algorithm/capabilities/tests/test_v5_registry_sdk.py -k "bundle or discovery" -v`

Expected: PASS.

- [ ] **Step 5: Commit immutable bundles**

```bash
git add backend/packages/agent_sdk/src/agent_sdk/registry/bundles.py backend/packages/agent_sdk/src/agent_sdk/registry/__init__.py algorithm/capabilities/tests/test_v5_registry_sdk.py
git commit -m "feat(sdk): discover immutable V5 registry bundles"
```

### Task 3: Independent Registry Repositories And Lifecycles

**Files:**
- Create: `backend/services/control_api/src/control_api/v5_registry/__init__.py`
- Create: `backend/services/control_api/src/control_api/v5_registry/repositories.py`
- Create: `backend/tests/unit/test_v5_registry_repositories.py`
- Create: `backend/tests/integration/test_v5_registry_api.py`

**Interfaces:**
- Consumes: P1 ORM records, shared `RegistryStatus`, Foundation-frozen transition request/audit types, and workspace RLS.
- Produces: `CapabilityRepository`, `ProviderRepository`, `BindingRepository`, and `ExecutorRepository`, each with `create`, `get`, `list`, and `transition` methods.

- [ ] **Step 1: Write exhaustive independent lifecycle tests**

```python
CAPABILITY_EDGES = {
    DRAFT: {REVIEWED}, REVIEWED: {DRAFT, VERIFIED}, VERIFIED: {DEPRECATED},
    DEPRECATED: {RETIRED}, RETIRED: set(),
}
PROVIDER_EDGES = {
    DRAFT: {TESTED}, TESTED: {DRAFT, APPROVED}, APPROVED: {ACTIVE},
    ACTIVE: {DEGRADED, SUSPENDED, RETIRED},
    DEGRADED: {ACTIVE, SUSPENDED, RETIRED},
    SUSPENDED: {ACTIVE, RETIRED}, RETIRED: set(),
}


def test_capability_and_provider_lifecycles_are_not_interchangeable() -> None:
    assert CapabilityRepository.LEGAL_TRANSITIONS == CAPABILITY_EDGES
    assert ProviderRepository.LEGAL_TRANSITIONS == PROVIDER_EDGES
    with pytest.raises(RegistryTransitionError):
        CapabilityRepository.assert_transition(RegistryStatus.DRAFT, RegistryStatus.ACTIVE)
```

Use the Binding and Executor maps frozen in Global Constraints in the same exhaustive form. Capability/Provider public transition handlers accept P1 `RegistryStatusTransitionRequest`; Binding/Executor lifecycle calls remain internal repository/import operations. Every repository constrains legal edges by resource type.

- [ ] **Step 2: Write immutable version and workspace tests**

```python
@pytest.mark.asyncio
async def test_same_version_is_immutable_even_when_hash_differs(repository) -> None:
    await repository.create(WORKSPACE_A, capability("text.echo", 1, description="first"), ACTOR)
    with pytest.raises(RegistryVersionConflict, match="immutable"):
        await repository.create(WORKSPACE_A, capability("text.echo", 1, description="changed"), ACTOR)


@pytest.mark.asyncio
async def test_workspace_scope_is_applied_to_get_and_list(repository) -> None:
    await repository.create(WORKSPACE_A, capability("text.echo", 1), ACTOR)
    assert await repository.get(WORKSPACE_B, "text.echo", 1) is None
    assert await repository.list(WORKSPACE_B) == []
```

- [ ] **Step 3: Run tests and verify repository modules are missing**

Run: `uv run pytest backend/tests/unit/test_v5_registry_repositories.py -v`

Expected: FAIL importing `control_api.v5_registry.repositories`.

- [ ] **Step 4: Implement four typed repositories without a generic status union**

Share only private SQL mechanics. Keep typed public methods and legal tables distinct:

```python
class ProviderRepository:
    LEGAL_TRANSITIONS = PROVIDER_TRANSITIONS

    async def transition(
        self,
        resource_id: str,
        version: int,
        *,
        expected_state: RegistryStatus,
        target_state: RegistryStatus,
        actor_id: UUID,
        reason: str,
    ) -> ProviderDefinitionRecord:
        record = await self.require(resource_id, version, for_update=True)
        _assert_current_and_legal(record.status, expected_state, target_state, self.LEGAL_TRANSITIONS)
        record.status = target_state.value
        await self._append_event(record, target_state, actor_id, reason)
        return record
```

Creation recomputes `content_sha256`, inserts immutable content, initializes `RegistryStatus.DRAFT`, and appends the Foundation-frozen creation audit in one transaction. Transition locks by workspace/id/version, checks `RegistryStatusTransitionRequest.expected_status`, mutates only `status`, and appends a lifecycle audit. The row lock plus expected status is the compare-and-set boundary; do not add a lifecycle-version column.

- [ ] **Step 5: Run unit and P1-schema integration tests**

Run unit: `uv run pytest backend/tests/unit/test_v5_registry_repositories.py -v`

Expected: PASS.

Run integration:

```bash
TEST_CONTROL_DATABASE_URL="$CONTROL_TEST_DATABASE_URL" uv run pytest backend/tests/integration/test_v5_registry_api.py -k repository -v -m integration
```

Expected: PASS with workspace isolation and one lifecycle event per transition. Missing RLS/grants/constraints invoke the Foundation stop path.

- [ ] **Step 6: Commit repositories**

```bash
git add backend/services/control_api/src/control_api/v5_registry/__init__.py backend/services/control_api/src/control_api/v5_registry/repositories.py backend/tests/unit/test_v5_registry_repositories.py backend/tests/integration/test_v5_registry_api.py
git commit -m "feat(control): persist separate V5 registries"
```

### Task 4: Separate Registry CRUD And Transition APIs

**Files:**
- Modify: `backend/services/control_api/src/control_api/v5.py`
- Extend: `backend/tests/integration/test_v5_registry_api.py`

**Interfaces:**
- Consumes: P1 resource/view contracts, `RegistryStatusTransitionRequest`, repositories, authenticated `Principal`, and `Role.CAPABILITY_MAINTAINER`/`Role.PLATFORM_ADMIN`.
- Produces: behavior behind P1's frozen `/api/v5/capabilities`, `/providers`, `/capability-provider-bindings`, and `/provider-executors` APIs without adding a method, path, request, or response model.

- [ ] **Step 1: Write route-surface and authorization tests**

Require exactly the P1-frozen collection routes for all four resources and the two P1-frozen public status-transition routes:

```text
POST   /api/v5/{resource}
GET    /api/v5/{resource}
POST   /api/v5/capabilities/{resource_id}/status-transitions
POST   /api/v5/providers/{resource_id}/status-transitions
```

```python
@pytest.mark.parametrize("resource", [
    "capabilities", "providers", "capability-provider-bindings", "provider-executors"
])
def test_registry_resource_has_separate_collection_routes(resource: str) -> None:
    assert collection_routes(resource) <= app_routes(v5_router)


def test_only_foundation_frozen_public_transition_routes_exist() -> None:
    routes = app_routes(v5_router)
    assert ("POST", "/api/v5/capabilities/{resource_id}/status-transitions") in routes
    assert ("POST", "/api/v5/providers/{resource_id}/status-transitions") in routes
    assert ("POST", "/api/v5/capability-provider-bindings/{resource_id}/status-transitions") not in routes
    assert ("POST", "/api/v5/provider-executors/{resource_id}/status-transitions") not in routes
```

Add exact cases: Viewer may list but not mutate; Maintainer may create all Registry resources and publicly transition Capability/Provider; only Platform Admin may create deployment Executors; wrong workspace is 403; duplicate immutable version is P1 conflict; illegal Capability/Provider transition is P1 lifecycle error. Binding/Executor transition coverage remains at the repository/import layer because P1 exposes no public transition route for them.

- [ ] **Step 2: Run tests and verify the API is absent**

Run: `uv run pytest backend/tests/integration/test_v5_registry_api.py -k "route or authorization" -v`

Expected: FAIL because P1's frozen collection/transition handlers still return typed `501 FOUNDATION_BEHAVIOR_NOT_IMPLEMENTED`.

- [ ] **Step 3: Implement explicit endpoints**

Do not expose one polymorphic `/registry/resources` endpoint. Each handler validates the corresponding P1 resource or transition model, calls its typed repository, and maps module exceptions to `V5ErrorResponse`. List endpoints support only Foundation-frozen `id`, `status`, `version`, `limit`, and cursor filters; P5 does not add semantic matching or search ranking.

```python
@router.post("/providers", response_model=ProviderDefinitionView, status_code=201)
async def create_provider(
    request: ProviderDefinition,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> ProviderDefinitionView:
    _require_role(principal, Role.CAPABILITY_MAINTAINER, Role.PLATFORM_ADMIN)
    async with database.session(workspace_id=principal.workspace_id) as session:
        record = await ProviderRepository(session, principal.workspace_id).create(
            request, actor_id=principal.user_id
        )
        return provider_view(record)
```

Replace only Registry `foundation_only` handlers in P1's mounted `control_api.v5` router; do not alter V2 Catalog routes, route signatures, or generated OpenAPI. P7 removes old routes later.

- [ ] **Step 4: Run API tests**

Run:

```bash
TEST_CONTROL_DATABASE_URL="$CONTROL_TEST_DATABASE_URL" uv run pytest backend/tests/integration/test_v5_registry_api.py -v -m integration
```

Expected: PASS for all four collection resources, the two frozen public transition paths, roles, state conflicts, and workspace isolation.

- [ ] **Step 5: Commit CRUD APIs**

```bash
git add backend/services/control_api/src/control_api/v5.py backend/tests/integration/test_v5_registry_api.py
git commit -m "feat(control): expose V5 registry APIs"
```

### Task 5: Built-In Decorator Migration And Parity

**Files:**
- Create: `algorithm/capabilities/src/builtin_capabilities/v5_bundle.py`
- Modify: `algorithm/capabilities/src/builtin_capabilities/files.py`
- Modify: `algorithm/capabilities/src/builtin_capabilities/literature.py`
- Modify: `algorithm/capabilities/src/builtin_capabilities/literature_acquisition.py`
- Modify: `algorithm/capabilities/src/builtin_capabilities/paper.py`
- Modify: `algorithm/capabilities/src/builtin_capabilities/runtime_adapters.py`
- Modify: `algorithm/capabilities/src/builtin_capabilities/bundle.py`
- Modify: `algorithm/capabilities/src/builtin_capabilities/definitions.py`
- Delete: `algorithm/capabilities/src/builtin_capabilities/provider_specs.py`
- Delete: `algorithm/capabilities/src/builtin_capabilities/bindings.py`
- Modify: `algorithm/capabilities/pyproject.toml`
- Extend: `algorithm/capabilities/tests/test_v5_registry_sdk.py`
- Create: `algorithm/capabilities/tests/fixtures/v5/registry-manifest.json`

**Interfaces:**
- Consumes: SDK builder/bundles and the current 32 built-in definitions/implementations.
- Produces: `builtin_capabilities.v5_bundle:load_bundle() -> RegistryBundle` via `agent_factory.registry_bundles`.

- [ ] **Step 1: Freeze the migration inventory in a failing parity test**

```python
EXPECTED_CAPABILITY_IDS = {
    "artifact.bind", "artifact.inspect", "document.extract",
    "literature.catalog-query", "literature.fulltext-resolve", "literature.record-select",
    "literature.evidence-retrieve", "literature.keyword-plan-build",
    "literature.pubmed-plan-select", "literature.pubmed-search",
    "literature.pubmed-fetch-metadata", "literature.catalog-merge",
    "literature.oa-resolve", "literature.oa-select", "literature.oa-download",
    "literature.pdf-validate", "file.inspect", "document.text-extract",
    "llm.structured-generate", "evaluation.schema-validity", "evaluation.rule-assertion",
    "paper.normalize", "paper.structure-parse", "paper.chunk-understand",
    "paper.section-analyze", "paper.section-synthesize", "paper.relation-analyze",
    "paper.extraction-build", "paper.knowledge-build", "paper.graph-build",
    "paper.synthesize", "paper.export",
}


def test_v5_builtin_bundle_has_one_capability_provider_and_binding_per_builtin() -> None:
    bundle = load_bundle()
    assert {item.id for item in bundle.capabilities} == EXPECTED_CAPABILITY_IDS
    assert len(bundle.capabilities) == len(bundle.providers) == len(bundle.bindings) == 32
    assert all("provider" not in item.model_dump() for item in bundle.capabilities)
```

Also compare each V5 Capability input/output schema, version, display metadata, and risk semantics to `builtin_definitions()` before deletion; compare each Provider implementation ref/kind and Binding pair to the current `provider_for()`/`bindings()` outputs.

- [ ] **Step 2: Run parity test to prove migration is incomplete**

Run: `uv run pytest algorithm/capabilities/tests/test_v5_registry_sdk.py -k builtin -v`

Expected: FAIL because `builtin_capabilities.v5_bundle` does not exist.

- [ ] **Step 3: Introduce one package builder and decorate implementations incrementally**

`v5_bundle.py` owns one `RegistryBundleBuilder(bundle_id="builtin.capabilities", bundle_version=5)`. Implementation modules import that builder, declare Capability metadata separately, decorate the existing async function as Provider, and declare the direct Binding. Example shape:

```python
@registry.capability(
    id="artifact.bind",
    version=1,
    name="Bind artifact",
    description="Create a stable execution-scoped artifact reference",
    input_model=ArtifactBindInput,
    output_model=ArtifactBindOutput,
    risk=artifact_bind_risk(),
)
class ArtifactBindCapability:
    pass


@registry.provider(
    id="artifact.bind.python",
    version=1,
    kind=ProviderKind.FUNCTION,
    implementation_ref="builtin_capabilities.files:bind_artifact",
)
async def bind_artifact(context: ProviderContext, input: ArtifactBindInput) -> ArtifactBindOutput:
    payload = input.model_dump(mode="json")
    output = await _bind_artifact_impl(context, payload)
    return ArtifactBindOutput.model_validate(output)


registry.binding(
    id="artifact.bind.python-binding",
    version=1,
    capability_ref=ResourceRefV5(id="artifact.bind", version=1, content_sha256=ARTIFACT_BIND_HASH),
    provider_ref=ResourceRefV5(id="artifact.bind.python", version=1, content_sha256=ARTIFACT_PROVIDER_HASH),
)(ArtifactBindCapability)
```

Use P1/SDK-supported schema model declarations; do not weaken existing `JsonObject` runtime functions by fabricating permissive schemas. Where current implementations use `CapabilityExecutionContext`, adapt the Provider decorator signature to the exact existing typed context and preserve output/artifact/metric behavior.

- [ ] **Step 4: Migrate all 32 definitions and switch entry point**

Change `algorithm/capabilities/pyproject.toml` to:

```toml
[project.entry-points."agent_factory.registry_bundles"]
builtin = "builtin_capabilities.v5_bundle:load_bundle"
```

Retain `bundle.py` only as a non-authoritative import shim that delegates to `v5_bundle.load_bundle`; it must not construct `CapabilitySpec`, synthesize a Provider, or expose a V2 package. Update affected tests in the focused behavior suite to import `v5_bundle`. P7 owns removal of unrelated legacy routes, not this deleted embedded-Provider construction.

- [ ] **Step 5: Delete transitional V5 synthesis only after parity is green**

Delete `provider_specs.py` and `bindings.py`; remove all `@capability_binding` imports/decorators and global binding maps. Remove `_capability()` and direct `CapabilitySpec(provider=...)` synthesis from `bundle.py`. Reduce `definitions.py` to reusable schema/display/risk helpers used by decorators. `rg "CapabilitySpec\(|provider_for\(|capability_binding|_BINDINGS" algorithm/capabilities/src/builtin_capabilities` must show no V5 construction path; any remaining occurrence must be an explicitly V2-only file preserved for P7, named as such.

- [ ] **Step 6: Run parity and behavior tests**

```bash
uv run pytest algorithm/capabilities/tests/test_v5_registry_sdk.py -v
uv run pytest algorithm/tests backend/tests/unit -k "artifact or literature or paper or capability" -v
```

Expected: the Registry SDK/parity suite passes with exactly 32 of each resource; existing built-in execution behavior tests pass.

- [ ] **Step 7: Build P5 fixture manifest**

Run:

```bash
uv run python -m backend.scripts.freeze_v5_foundation --check
uv run pytest algorithm/capabilities/tests/test_v5_registry_sdk.py::test_registry_manifest_has_foundation_lineage_and_all_resource_hashes -v
```

Expected: Foundation check passes and the manifest test passes with the Bundle hash, all 96 resource `content_sha256` values, exact Foundation Commit, and `generator_plan: P5`. The manifest test must use P1's frozen downstream fixture-manifest model/helper; do not invent a parallel manifest schema.

- [ ] **Step 8: Commit built-in migration**

```bash
git add algorithm/capabilities/src/builtin_capabilities algorithm/capabilities/pyproject.toml algorithm/capabilities/tests/test_v5_registry_sdk.py algorithm/capabilities/tests/fixtures/v5/registry-manifest.json
git commit -m "refactor(capabilities): migrate built-ins to V5 registries"
```

### Task 6: Development Bundle Import And Seed

**Files:**
- Create: `backend/scripts/import_v5_registry_bundles.py`
- Modify: `backend/scripts/seed_development.py`
- Create: `backend/tests/unit/test_import_v5_registry_bundles.py`

**Interfaces:**
- Consumes: `load_registry_bundles`, four repositories, P1 `RegistryImportRecord`, development workspace/maintainer IDs, and `Settings.is_production`.
- Produces: `import_bundles(session, workspace_id, actor_id, bundles) -> RegistryImportSummary` and CLI `python -m backend.scripts.import_v5_registry_bundles`.

- [ ] **Step 1: Write production guard, idempotency, and hash-conflict tests**

```python
@pytest.mark.asyncio
async def test_import_refuses_production_before_database_open(monkeypatch) -> None:
    database = Mock()
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setattr(importer, "Database", database)
    with pytest.raises(RuntimeError, match="disabled in production"):
        await importer.main()
    database.assert_not_called()


@pytest.mark.asyncio
async def test_import_is_idempotent_only_for_identical_bundle_hash(session) -> None:
    first = await import_bundles(session, WORKSPACE_ID, MAINTAINER_ID, (bundle(),))
    replay = await import_bundles(session, WORKSPACE_ID, MAINTAINER_ID, (bundle(),))
    assert first.created == 96
    assert replay.created == 0
    with pytest.raises(RegistryImportConflict, match="same bundle version has another hash"):
        await import_bundles(session, WORKSPACE_ID, MAINTAINER_ID, (changed_bundle_same_version(),))
```

- [ ] **Step 2: Run importer tests to verify missing module**

Run: `uv run pytest backend/tests/unit/test_import_v5_registry_bundles.py -v`

Expected: FAIL importing `backend.scripts.import_v5_registry_bundles`.

- [ ] **Step 3: Implement one-transaction immutable import**

Check `Settings.is_production` before constructing `Database`. Discover bundles once at process start. For each bundle, recompute hashes; lock/import by workspace/bundle/version; if identical import exists, return replay; if hash differs, fail. Create Capability, Provider, Binding, and any Bundle-declared Human templates through their separate repositories in dependency order, append import audit, and commit all or none.

Provider Executors are not imported from Bundles. Seed deployment `ProviderExecutor` resources from an explicit deployment-owned tuple in the script, through `ExecutorRepository`, with exact integer versions, `content_sha256`, `config_sha256`, `artifact_sha256`, supported Provider kinds, and deployment allowlist matching worker startup.

- [ ] **Step 4: Integrate development seed**

After `_upsert_identity_records`, call `load_registry_bundles()` and `import_bundles(...)` in the same development-only seed flow. P1 explicitly removed embedded Provider compatibility, so delete `_package_capability`, `CapabilityPackageSpec`, `provider_for`, `CapabilityPackageRecord`, and all V2 package synthesis from this script. Seed only V5 Registry resources plus the existing identity records. Do not create a compatibility model or preserve a second Catalog seed path.

- [ ] **Step 5: Run importer and seed tests**

```bash
uv run pytest backend/tests/unit/test_import_v5_registry_bundles.py -v
APP_ENV=test uv run python -m backend.scripts.import_v5_registry_bundles --dry-run
```

Expected: tests pass; dry run prints `bundles=1 capabilities=32 providers=32 bindings=32` and performs no writes.

- [ ] **Step 6: Commit import/seed**

```bash
git add backend/scripts/import_v5_registry_bundles.py backend/scripts/seed_development.py backend/tests/unit/test_import_v5_registry_bundles.py
git commit -m "feat(seed): import V5 registry bundles"
```

### Task 7: Deployment-Only Provider Executor Registry

**Files:**
- Create: `backend/packages/agent_sdk/src/agent_sdk/registry/executors.py`
- Modify: `backend/packages/agent_sdk/src/agent_sdk/registry/__init__.py`
- Create: `backend/services/capability_worker/src/capability_worker/v5_worker/__init__.py`
- Create: `backend/services/capability_worker/src/capability_worker/v5_worker/executor_registry.py`
- Modify: `backend/services/capability_worker/src/capability_worker/entrypoints.py`
- Modify: `backend/services/capability_worker/src/capability_worker/executor_factory.py`
- Create: `backend/tests/unit/test_v5_locked_worker.py`

**Interfaces:**
- Consumes: P1 `ProviderExecutor`, `ResourceRefV5`, `ProviderKind`, deployment config, and `agent_factory.provider_executors`.
- Produces: `ProviderExecutorRegistry(allowed: tuple[ProviderExecutor, ...])`, `register(executor)`, and `require(ref, provider_kind)`.

- [ ] **Step 1: Write exact reference/allowlist tests**

```python
def test_executor_registration_requires_deployment_definition_and_exact_hash() -> None:
    allowed = (executor_definition("python.async", 1, "a" * 64),)
    registry = ProviderExecutorRegistry(allowed)
    registry.register(FakeExecutor(ref=allowed[0].ref, provider_kinds=frozenset({ProviderKind.FUNCTION})))
    assert registry.require(allowed[0].ref, ProviderKind.FUNCTION).ref == allowed[0].ref
    with pytest.raises(PermissionError, match="not deployment-approved"):
        registry.register(FakeExecutor(ref=ref("python.async", 1, "b" * 64)))


def test_registry_bundle_cannot_supply_an_executor() -> None:
    with pytest.raises(TypeError, match="RegistryBundle"):
        load_provider_executors(allowed_definitions(), entry_points=(bundle_entry_point(),))
```

- [ ] **Step 2: Run test to verify the new registry is absent**

Run: `uv run pytest backend/tests/unit/test_v5_locked_worker.py -k executor -v`

Expected: FAIL importing `agent_sdk.registry.executors`.

- [ ] **Step 3: Implement exact deployment registry**

Key definitions/executors by `(id, version, content_sha256)`. Verify definition `artifact_sha256`, `config_sha256`, deployment allowlist, Registry status, and Provider kind compatibility exactly. Load only `agent_factory.provider_executors` at startup; each entry point returns an Executor instance. Reject unapproved, duplicate, hash-mismatched, retired/suspended, or wrong-kind Executors. Do not accept an identifier-only fallback.

`capability_worker.entrypoints` remains deployment-owned and returns `python.async`, `http.governed`, `model.gateway`, and `agent.constrained` implementations built by `executor_factory`. Their exact refs must match the development Executor seed. No algorithm Bundle imports this module.

- [ ] **Step 4: Run Executor tests**

Run: `uv run pytest backend/tests/unit/test_v5_locked_worker.py -k executor -v`

Expected: PASS with four deployment-approved Executors and rejection for a one-character hash difference.

- [ ] **Step 5: Commit deployment registry**

```bash
git add backend/packages/agent_sdk/src/agent_sdk/registry/executors.py backend/packages/agent_sdk/src/agent_sdk/registry/__init__.py backend/services/capability_worker/src/capability_worker/v5_worker/__init__.py backend/services/capability_worker/src/capability_worker/v5_worker/executor_registry.py backend/services/capability_worker/src/capability_worker/entrypoints.py backend/services/capability_worker/src/capability_worker/executor_factory.py backend/tests/unit/test_v5_locked_worker.py
git commit -m "feat(worker): allowlist V5 provider executors"
```

### Task 8: Snapshot-Locked Worker Execution With No Catalog Resolver

**Files:**
- Create: `backend/services/capability_worker/src/capability_worker/v5_worker/service.py`
- Modify: `backend/services/capability_worker/src/capability_worker/v5.py`
- Modify: `backend/services/capability_worker/src/capability_worker/main.py`
- Extend: `backend/tests/unit/test_v5_locked_worker.py`

**Interfaces:**
- Consumes: P1 `LockedProviderExecutionRequest`/`LockedProviderExecutionResult`, exact Executor Registry, request-embedded Snapshot candidate, Capability/Provider/Binding definitions, Invocation, and `executor_ref`.
- Produces: `LockedExecutionService.execute(request)` and `POST /internal/v5/invocations`.

- [ ] **Step 1: Write a no-Catalog and exact-lock test**

```python
@pytest.mark.asyncio
async def test_worker_executes_request_locked_executor_without_catalog_calls() -> None:
    request = locked_request()
    executor = RecordingExecutor(ref=request.candidate.executor_ref)
    service = LockedExecutionService(executors=exact_registry(executor), deliveries=memory_deliveries())
    result = await service.execute(request)
    assert result.status == "SUCCEEDED"
    assert executor.requests == [request]
    assert "catalog" not in inspect.signature(LockedExecutionService).parameters
```

Add rejection cases for missing Provider/Binding/Capability hash, Executor ID/version/hash mismatch, Provider kind mismatch, request `executor_ref` differing from Provider lock, and an unlocked `implementation_ref`.

- [ ] **Step 2: Run test and verify service is absent**

Run: `uv run pytest backend/tests/unit/test_v5_locked_worker.py -k "locked or catalog" -v`

Expected: FAIL importing `LockedExecutionService`.

- [ ] **Step 3: Implement request lock validation and execution**

Validation order is fixed: P1 model validation, request canonical hash, Snapshot/release identity presence, Capability hash, Provider hash, Binding hash and pair equality, exact Provider `executor_ref`, exact deployment Executor lookup, input schema, execute, output schema, result normalization. Unknown/incomplete locks return P1's policy/integrity error and never call an Executor.

```python
executor = self.executors.require(request.candidate.executor_ref, request.provider.kind)
if request.provider.required_executor_kind != request.executor.kind:
    raise LockedReferenceError("Provider executor kind differs from Snapshot lock")
if request.candidate.provider_ref != request.provider_ref:
    raise LockedReferenceError("Provider reference differs from Snapshot candidate")
Draft202012Validator(request.capability.semantic_input_schema).validate(request.input)
result = await executor.execute(request)
Draft202012Validator(request.capability.semantic_output_schema).validate(result.output)
return result
```

Do not import `load_registry_bundles`, `CapabilityRepository`, `ProviderRepository`, Control/Algorithm clients, `builtin_definitions`, or a resolver in worker V5 code. It may resolve the already locked Provider's implementation ref only inside the exact, deployment-approved Executor adapter.

- [ ] **Step 4: Implement the frozen authenticated V5 Invocation route**

Replace the `foundation_only` body in P1's mounted `capability_worker.v5` router while preserving the V2 route for P7. Authenticate `workspace_id` and `invocation_id` against the internal token exactly as current V2 does. Remove the V5 path from Redis cache semantics; Task 9 provides PostgreSQL authority.

- [ ] **Step 5: Run worker tests**

```bash
uv run pytest backend/tests/unit/test_v5_locked_worker.py -v
uv run python -c "import inspect; from capability_worker.v5_worker.service import LockedExecutionService; assert 'catalog' not in inspect.signature(LockedExecutionService).parameters"
```

Expected: all tests pass and the inspection command exits 0.

- [ ] **Step 6: Commit locked worker service**

```bash
git add backend/services/capability_worker/src/capability_worker/v5_worker/service.py backend/services/capability_worker/src/capability_worker/v5.py backend/services/capability_worker/src/capability_worker/main.py backend/tests/unit/test_v5_locked_worker.py
git commit -m "feat(worker): execute Snapshot-locked V5 providers"
```

### Task 9: Durable Duplicate Delivery Protection

**Files:**
- Create: `backend/services/capability_worker/src/capability_worker/v5_worker/persistence.py`
- Modify: `backend/services/capability_worker/src/capability_worker/v5_worker/service.py`
- Modify: `backend/services/capability_worker/src/capability_worker/main.py`
- Create: `backend/tests/integration/test_v5_invocation_delivery.py`
- Extend: `backend/tests/unit/test_v5_locked_worker.py`

**Interfaces:**
- Consumes: P1 `InvocationRecord` delivery fields, unique `(workspace_id, idempotency_key)`, request hash, worker database settings, and locked result.
- Produces: `InvocationDeliveryRepository.reserve`, `mark_succeeded`, `mark_failed`, and replay through `LockedExecutionService`.

- [ ] **Step 1: Write the concurrent duplicate test**

```python
@pytest.mark.integration
@pytest.mark.asyncio
async def test_duplicate_delivery_executes_external_side_effect_once(database) -> None:
    executor = BlockingRecordingExecutor()
    services = [service_for(database, executor), service_for(database, executor)]
    first, duplicate = await asyncio.gather(*(service.execute(locked_request()) for service in services))
    assert first == duplicate
    assert executor.call_count == 1
    assert await delivery_count(database, locked_request().invocation_id) == 1
```

Add request-hash reuse conflict and restart replay tests. The restart test completes the Executor call/result transaction, constructs a new service/repository, resubmits, and asserts no Executor call.

- [ ] **Step 2: Run integration test and observe duplicate execution**

Run:

```bash
TEST_WORKER_DATABASE_URL="$WORKER_TEST_DATABASE_URL" uv run pytest backend/tests/integration/test_v5_invocation_delivery.py -v -m integration
```

Expected: FAIL before implementation because delivery persistence is absent or Executor call count is 2.

- [ ] **Step 3: Implement database reservation/replay**

Reserve by workspace/invocation under P1's unique constraint. Compare canonical request hash on duplicate. The winner stores `PROCESSING` and owns a lease; a duplicate terminal delivery returns its persisted result; an unexpired processing duplicate returns P1's retryable in-progress error; an expired lease may be reclaimed only according to P1's attempt/lease fields. Final result is persisted before returning the HTTP response.

```python
delivery, disposition = await self.deliveries.reserve(request)
if disposition is DeliveryDisposition.REPLAY:
    return LockedProviderExecutionResult.model_validate(delivery.result)
if disposition is DeliveryDisposition.IN_PROGRESS:
    raise InvocationInProgress(retry_after_seconds=1)
try:
    result = await self._execute_locked(request)
except Exception as exc:
    await self.deliveries.mark_failed(delivery, frozen_failure(exc))
    raise
await self.deliveries.mark_succeeded(delivery, result)
return result
```

For external side effects, the exact Invocation idempotency key is propagated to the Executor. If the P1 request or delivery schema cannot carry it, stop as a Foundation defect; do not invent an in-memory key. PostgreSQL result persistence plus downstream idempotency protects the crash window.

- [ ] **Step 4: Remove V5 reliance on Redis cache**

`/internal/v5/invocations` calls `LockedExecutionService`; it must neither `redis.get` nor `redis.set`. Keep Redis only for the existing V2 route until P7. Initialize `Database(settings.worker_database_url)` in worker lifespan and dispose it on shutdown.

- [ ] **Step 5: Run duplicate/restart tests**

```bash
uv run pytest backend/tests/unit/test_v5_locked_worker.py -k duplicate -v
TEST_WORKER_DATABASE_URL="$WORKER_TEST_DATABASE_URL" uv run pytest backend/tests/integration/test_v5_invocation_delivery.py -v -m integration
```

Expected: PASS; one Executor call, one delivery row, deterministic replay after restart, and conflict for same Invocation ID/different request hash.

- [ ] **Step 6: Commit durable delivery**

```bash
git add backend/services/capability_worker/src/capability_worker/v5_worker/persistence.py backend/services/capability_worker/src/capability_worker/v5_worker/service.py backend/services/capability_worker/src/capability_worker/main.py backend/tests/unit/test_v5_locked_worker.py backend/tests/integration/test_v5_invocation_delivery.py
git commit -m "feat(worker): persist V5 invocation delivery results"
```

### Task 10: Registry/Worker Acceptance And Ownership Audit

**Files:**
- Extend: `backend/tests/integration/test_v5_registry_api.py`
- Extend: `backend/tests/integration/test_v5_invocation_delivery.py`
- Modify: `algorithm/capabilities/tests/fixtures/v5/registry-manifest.json`

**Interfaces:**
- Consumes: all P5 SDK, Registry, importer, built-in Bundle, and locked worker interfaces.
- Produces: P5's stable Registry Bundle manifest and API/worker seams for P7/P8.

- [ ] **Step 1: Add the P5 acceptance path**

The integration test must perform this exact sequence:

```text
discover built-in Registry Bundle
-> import 32 Capability + 32 Provider + 32 Binding immutable versions
-> replay identical import without writes
-> lifecycle Capability independently to VERIFIED
-> lifecycle Provider independently to ACTIVE
-> lifecycle Binding through P1-approved states
-> register deployment Executor independently
-> GET each resource through separate API
-> construct a LockedProviderExecutionRequest from exact imported refs/hashes and a Snapshot candidate
-> execute through exact worker executor_ref
-> redeliver the identical request concurrently and after worker restart
-> receive one persisted result with one Executor side effect
```

Assert changing an imported Capability does not mutate Provider/Binding rows, changing Provider health does not alter Capability lifecycle, an unregistered Executor hash is rejected, and no worker Catalog/Registry query occurs.

- [ ] **Step 2: Run acceptance tests and fix only P5-owned defects**

```bash
TEST_CONTROL_DATABASE_URL="$CONTROL_TEST_DATABASE_URL" TEST_WORKER_DATABASE_URL="$WORKER_TEST_DATABASE_URL" uv run pytest backend/tests/integration/test_v5_registry_api.py backend/tests/integration/test_v5_invocation_delivery.py -v -m integration
```

Expected: PASS. Any required public contract/ORM/migration/generated change invokes the Foundation stop path.

- [ ] **Step 3: Refresh P5 manifest and verify forbidden paths are unchanged**

```bash
uv run python -m backend.scripts.freeze_v5_foundation --check
git diff --exit-code contracts backend/packages/agent_sdk/src/agent_sdk/db/v5_models.py backend/migrations algorithm/migrations frontend/console/src/generated
```

Expected: Foundation check exits 0; the P5 manifest parity test from Task 5 passes; ownership diff exits 0 with no output.

- [ ] **Step 4: Prove there is no runtime open Catalog resolver**

Run:

```bash
rg -n "load_registry_bundles|CapabilityRepository|ProviderRepository|capability.catalog|provider.catalog|resolver|control_api|algorithm_api" backend/services/capability_worker/src/capability_worker/v5_worker
```

Expected: no matches. `executor_registry.py` is allowed to contain the class word `registry`, but not any Bundle/Control Registry lookup; if the broad command reports that filename, run `rg -n "load_registry_bundles|CapabilityRepository|ProviderRepository|catalog|resolver|control_api|algorithm_api" ...` and expect no matches.

- [ ] **Step 5: Run P5 focused quality gates**

```bash
uv run ruff check backend/packages/agent_sdk/src/agent_sdk/registry backend/services/control_api/src/control_api/v5.py backend/services/control_api/src/control_api/v5_registry backend/services/capability_worker/src/capability_worker/v5.py backend/services/capability_worker/src/capability_worker/v5_worker algorithm/capabilities/src/builtin_capabilities backend/tests/unit/test_v5_registry_repositories.py backend/tests/unit/test_v5_locked_worker.py backend/tests/unit/test_import_v5_registry_bundles.py algorithm/capabilities/tests/test_v5_registry_sdk.py
uv run mypy -p agent_sdk -p control_api -p capability_worker -p builtin_capabilities
uv run pytest algorithm/capabilities/tests/test_v5_registry_sdk.py backend/tests/unit/test_v5_registry_repositories.py backend/tests/unit/test_import_v5_registry_bundles.py backend/tests/unit/test_v5_locked_worker.py -v
TEST_CONTROL_DATABASE_URL="$CONTROL_TEST_DATABASE_URL" TEST_WORKER_DATABASE_URL="$WORKER_TEST_DATABASE_URL" uv run pytest backend/tests/integration/test_v5_registry_api.py backend/tests/integration/test_v5_invocation_delivery.py -v -m integration
make v5-foundation-check
```

Expected: Ruff and mypy exit 0, all focused tests pass, and Foundation verification prints `V5 foundation check passed`.

- [ ] **Step 6: Commit acceptance evidence**

```bash
git add backend/tests/integration/test_v5_registry_api.py backend/tests/integration/test_v5_invocation_delivery.py algorithm/capabilities/tests/fixtures/v5/registry-manifest.json
git commit -m "test(registry): verify V5 locked execution lifecycle"
```

## Completion Criteria

- Capability, Provider, Binding, Executor, and Human template resources remain semantically and persistently separate with independent versions, hashes, lifecycles, APIs, and audit events.
- SDK decorators derive schemas and implementation refs without embedding Provider or Executor data into Capability definitions and without a process-global registry.
- Immutable Bundles are discovered only at import/startup; deployment Executors come only from a separate deployment entry-point group and allowlist.
- All 32 built-ins have parity-tested Capability, Provider, and Binding declarations; transitional Provider synthesis/global binding maps are removed where V5 owns the path.
- Development import is production-guarded, all-or-nothing, idempotent for an identical bundle hash, and conflicting for changed same-version content.
- Worker execution rejects incomplete/mismatched locks, uses the exact Snapshot `executor_ref`, never runs an open Catalog resolver, and persists duplicate-delivery results in PostgreSQL.
- No contract, ORM, migration, exported schema, generated TypeScript, or non-P5 fixture was edited.
- P5 publishes `algorithm/capabilities/tests/fixtures/v5/registry-manifest.json` and implements behavior behind P1's frozen `/api/v5` Registry seams and `/internal/v5/invocations` route.
