# Provider Resolution And Governance Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Derive Capability requirements from Action Contracts, resolve all six governed build outcomes, persist actionable gaps and binding proposals, extend release snapshots with every runtime dependency lock, and execute automatic candidates only within the locked Snapshot under non-bypassable governance.

**Architecture:** Build-time code in `algorithm_core` deterministically derives `CapabilityRequirement` from a frozen `ActionContract`, reads versioned P5 registries, classifies candidates into `EXACT_MATCH`, `ADAPTABLE`, `COMPOSABLE`, `HUMAN_COVERED`, `GAP`, or `POLICY_BLOCKED`, persists gaps, and emits reviewable `ExecutionBindingProposal`s. P3's release compiler is extended only through P1's already-frozen Snapshot fields to lock candidates, adapters, Prompt, Model Route, Executor, policy, validators, order, and fallback. Runtime receives the immutable Snapshot, evaluates current governance for each locked candidate, invokes the exact P5 executor, persists decisions/invocations before advancement, and never reads the open Catalog or converts policy denial into Human/Agent fallback.

**Tech Stack:** Python 3.11/3.12, Pydantic v2 frozen V5 contracts, FastAPI, SQLAlchemy 2 async, PostgreSQL 16/pgvector, pytest 8, httpx, P3 compiler/package builder, P4 Action Runtime, P5 registries/SDK/capability-worker.

## Global Constraints

- P8 starts only after P5 and P7 are accepted; use the final P7 integrated branch and P1 Foundation manifest.
- Canonical Foundation inputs are only `contracts/foundation/v5-foundation.json` and `contracts/fixtures/v5/foundation-manifest.json`; no alternate Foundation/freeze manifest path is valid.
- Treat all P1 public contracts, ORM skeleton, migrations, OpenAPI, JSON Schema, generated TypeScript, statuses, events, and error categories as frozen.
- Do not add or alter public contract fields, shared ORM columns/tables, Control or Algorithm migrations, or generated artifacts. P8 fills fields/tables P1 already provided.
- Resolver input is `ActionContract` plus derived `CapabilityRequirement`, never Action name alone and never Design-time topology context from an open Catalog.
- Implement exactly six mutually exclusive resolution outcomes: `EXACT_MATCH`, `ADAPTABLE`, `COMPOSABLE`, `HUMAN_COVERED`, `GAP`, and `POLICY_BLOCKED`.
- Do not create a Capability per Action. Capability semantics must be stable, reusable, independently versioned, and already present in P5 Registry.
- `ADAPTABLE` requires deterministic, approved, versioned input/output Adapter artifacts. Runtime LLM-generated adapters are forbidden.
- `COMPOSABLE` requires an approved constrained Agent Provider with locked Prompt, Model Route, tool allowlist, depth, budget, and Executor; it is not dynamically generated at runtime.
- Human coverage may coexist with a `CapabilityGap`; a Gap does not invalidate a compliant Human-only release.
- `POLICY_BLOCKED` is terminal for the prohibited path and cannot become Human or Agent fallback. If the policy applies to all Action paths, release/run is blocked.
- Release locks exact IDs, versions, content hashes, artifact hashes, order, strategy, fallback, timeout, retry, cost, policy, and validator references.
- Runtime may evaluate current health, permissions, data policy, risk, cost, and remaining budget only for Snapshot candidates. It must never query Capability, Provider, Binding, Executor, Adapter, Prompt, or Model Route registries to discover substitutes.
- Every governance decision and invocation is persisted before external execution/advancement; idempotency prevents duplicate side effects after worker restart.
- Existing Human-only releases from P7 remain executable and require zero Registry/worker calls.
- If a required Snapshot lock, resolution enum, gap field/table, invocation field, or public error is absent or inconsistent, stop the affected work, preserve the failing test and Foundation hashes, and report to P1. Do not create a private public-contract clone, JSON extension field, compatibility alias, ORM column, migration, or generated edit. Resume only after a new Foundation Commit and full branch rebase.

---

## Objectives And Non-Goals

P8 owns requirement derivation, six-outcome resolver, the repository behind P1's existing `GET /api/v5/capability-gaps`, binding proposals, automatic Snapshot population, runtime governance, automatic invocation, and locked Human fallback. It does not add a resolution route, Gap mutation route, public contract, table, change Workflow topology or Action Contract, automatically accept proposals, build new Provider code, treat Human data as Gold, or implement Shadow/Assisted promotion lifecycle (P9B).

## Public Inputs And Outputs

- Consumes P1 `ActionContract`, `CapabilityRequirement`, `ResolutionOutcome`, `CapabilityGap`, `ExecutionBindingProposal`, `ActionExecutionPlan`, `ExecutionPlanSnapshot`, `GovernanceDecision`, `Invocation`, public errors/events/statuses, and `CapabilityRequirementRecord`, `CapabilityGapRecord`, `ExecutionBindingProposalRecord`, `ExecutionPlanSnapshotRecord`, `GovernanceDecisionRecord`, and `InvocationRecord` from `agent_sdk.db.v5_models`.
- Consumes P3 confirmed Build Candidate/release compiler extension seam and P4 ActionExecution state machine/validators.
- Consumes P5 `CapabilityDefinition`, `ProviderDefinition`, `CapabilityProviderBinding`, `ProviderExecutor` repositories and exact worker invocation interface.
- Produces deterministic requirements/reports/proposals, persisted and deduplicated gaps, Snapshot automatic locks, runtime governance decisions/invocations, and P8 fixture manifest for P9B.

## File Structure

- `algorithm/core/src/algorithm_core/v5_requirements.py`: pure `derive_capability_requirement(ActionContract) -> CapabilityRequirement`.
- `algorithm/core/src/algorithm_core/v5_resolution.py`: pure compatibility/policy classification and deterministic six-outcome resolver.
- `algorithm/core/src/algorithm_core/v5_binding_proposals.py`: converts resolution reports to reviewable proposals without mutating confirmed bindings.
- `backend/services/control_api/src/control_api/v5/resolution_service.py`: private build-time orchestration over P5 typed repositories; no HTTP route.
- `backend/services/control_api/src/control_api/v5/gap_repository.py`: P1 Control-table repository with dedup, priority, owner, lifecycle, and traceability.
- `backend/services/control_api/src/control_api/v5_automatic_snapshot.py`: populate already-frozen automatic candidate lock fields.
- `backend/services/runtime_api/src/runtime_api/v5/governance.py`: governance evaluator over one Snapshot candidate and invocation context.
- `backend/services/runtime_api/src/runtime_api/v5/provider_client.py`: exact executor invocation using Snapshot lock and idempotency token.
- `backend/services/runtime_api/src/runtime_api/v5/automatic_execution.py`: candidate order, governance, calls, validators, retry, and locked fallback orchestration.
- `backend/services/runtime_api/src/runtime_api/main.py`: wire automatic ActionExecution into existing P4 runtime routes/worker.
- `backend/services/capability_worker/src/capability_worker/main.py`: expose frozen V5 invocation route using P5 executor whitelist.
- `algorithm/tests/test_v5_requirements.py`: requirement derivation tests.
- `algorithm/tests/test_v5_resolution.py`: six outcomes, determinism, policy, and no-Catalog-topology tests.
- `backend/tests/integration/test_v5_gap_repository.py`: persistence/dedup/lifecycle/RLS integration tests over P1 Control tables.
- `backend/tests/unit/test_v5_automatic_snapshot.py`: complete lock/hash tests.
- `backend/tests/unit/test_v5_governance.py`: policy precedence and audit tests.
- `backend/tests/unit/test_v5_automatic_execution.py`: calls/order/fallback/idempotency tests.
- `backend/tests/integration/test_v5_automatic_runtime.py`: registry-to-release-to-runtime integration with registry disabled after release.
- `tests/fixtures/v5/p8/resolution-outcomes.v5.json`: six resolution reports.
- `tests/fixtures/v5/p8/binding-proposals.v5.json`: automatic and Human-covered proposals.
- `tests/fixtures/v5/p8/automatic-snapshot.v5.json`: extended locked Snapshot.
- `tests/fixtures/v5/p8/governance-decisions.v5.json`: allowed/denied governance records.
- `tests/fixtures/v5/p8/invocations.v5.json`: exact locked invocation records.
- `tests/fixtures/v5/p8/manifest.json`: canonical hashes, Foundation Commit, and producer `P8`.

### Task 1: Derive CapabilityRequirement From ActionContract

**Files:**
- Create: `algorithm/core/src/algorithm_core/v5_requirements.py`
- Create: `algorithm/tests/test_v5_requirements.py`
- Modify: `algorithm/core/src/algorithm_core/__init__.py`

**Interfaces:**
- Consumes: `ActionContract`, `CapabilityRequirement`, `ResourceRefV5`, and `JsonObject` from `agent_contracts`.
- Produces: `derive_capability_requirement(contract: ActionContract, *, workflow_revision_ref: ResourceRefV5, stage_id: str, non_functional_constraints: JsonObject) -> CapabilityRequirement`; `action_id=contract.id`, and output ID/hash uses the P1 canonical hash helper while fields map contract semantics, schemas, acceptance, failures, data class, risk, and confirmed latency/cost/reliability constraints.

- [ ] **Step 1: Write the failing derivation test**

```python
def test_requirement_is_derived_from_contract_not_action_name(action_contract):
    renamed = action_contract.model_copy(update={"name": "Unrelated display label"})
    original = derive_capability_requirement(
        action_contract,
        workflow_revision_ref=WORKFLOW_REVISION_REF,
        stage_id="review",
        non_functional_constraints={"timeout_seconds": 30, "minimum_reliability": 0.99},
    )
    changed = derive_capability_requirement(
        renamed,
        workflow_revision_ref=WORKFLOW_REVISION_REF,
        stage_id="review",
        non_functional_constraints={"timeout_seconds": 30, "minimum_reliability": 0.99},
    )
    assert changed.required_semantics == original.required_semantics
    assert changed.compatibility["input_schema"] == action_contract.input_schema
    assert changed.compatibility["standard_output_schema"] == action_contract.standard_output_schema
    assert changed.compatibility["acceptance"] == [
        item.model_dump(mode="json") for item in action_contract.acceptance
    ]
    assert changed.risk_constraints["data_classification"] == action_contract.data_classification
```

- [ ] **Step 2: Run and verify the missing function failure**

Run: `uv run pytest algorithm/tests/test_v5_requirements.py -q`

Expected: FAIL with `ImportError: cannot import name 'derive_capability_requirement'`.

- [ ] **Step 3: Implement a pure canonical projection**

Map `required_semantics` from the normalized objective and failure semantics; map `compatibility` to exact input schema, standard output schema, and acceptance criteria; map `risk_constraints` to data classification and risk tags; map `non_functional_constraints` from the confirmed Build request's timeout/cost/reliability constraints. Exclude Action display name, Stage position, current Provider IDs, Prompt, Executor, and Catalog contents. Build `requirement_id = f"requirement:{contract.id}:{contract.version}"` and `content_sha256` through P1's canonical helper.

- [ ] **Step 4: Run derivation and contract tests**

Run: `uv run pytest algorithm/tests/test_v5_requirements.py contracts/tests/test_v5_governance_contracts.py -q`

Expected: PASS; renamed display labels do not alter semantic matching inputs, while schema/risk changes alter the requirement hash.

- [ ] **Step 5: Commit requirement derivation**

```bash
git add algorithm/core/src/algorithm_core/v5_requirements.py algorithm/core/src/algorithm_core/__init__.py algorithm/tests/test_v5_requirements.py
git commit -m "feat(resolver): derive capability requirements"
```

### Task 2: Compatibility And Policy Evaluation Primitives

**Files:**
- Create: `algorithm/core/src/algorithm_core/v5_resolution.py`
- Create: `algorithm/tests/test_v5_resolution.py`

**Interfaces:**
- Consumes: `CapabilityRequirement`, P5 Capability/Provider/Binding/Executor views, approved Adapter/Agent resources, and frozen policy constraints.
- Produces: `evaluate_candidate(requirement, candidate, policy) -> CandidateAssessment` with exact semantic/schema/non-functional/policy reasons and optional locked Adapter/Agent resources.

Define `CandidateAssessment` as an internal frozen dataclass with `capability_ref`, `provider_ref`, `binding_ref`, `executor_ref`, optional input/output Adapter refs, optional Prompt/Model Route refs, `compatibility_class: Literal["EXACT_MATCH", "ADAPTABLE", "COMPOSABLE"] | None`, `compatible: bool`, `policy_blocked: bool`, sorted `reasons: tuple[str, ...]`, `reliability`, `estimated_cost`, and `estimated_latency_seconds`. It is never returned directly by a public API.

- [ ] **Step 1: Write compatibility and policy tests**

```python
@pytest.mark.parametrize(
    ("fixture", "compatible", "reason"),
    [
        ("exact", True, "contract_exact"),
        ("adapter", True, "approved_adapter"),
        ("schema_mismatch", False, "output_schema_incompatible"),
        ("permission_denied", False, "policy_permission_denied"),
    ],
)
def test_candidate_assessment(fixture, compatible, reason, assessments):
    result = assessments[fixture]
    assert result.compatible is compatible
    assert reason in result.reasons
```

- [ ] **Step 2: Run and verify failure**

Run: `uv run pytest algorithm/tests/test_v5_resolution.py -q`

Expected: FAIL because `CandidateAssessment`/`evaluate_candidate` do not exist.

- [ ] **Step 3: Implement deterministic assessment**

Require semantic capability compatibility, contravariant accepted input, covariant standard output, acceptance support, failure/data/risk constraints, active lifecycle, approved exact Executor, and policy. Adapter compatibility requires both input and output mappings with immutable version/hash/artifact hash. Sort reason codes and never use fuzzy Action names as proof.

- [ ] **Step 4: Run tests and static checks**

Run: `uv run pytest algorithm/tests/test_v5_resolution.py -q && uv run mypy -p algorithm_core`

Expected: PASS.

- [ ] **Step 5: Commit assessment primitives**

```bash
git add algorithm/core/src/algorithm_core/v5_resolution.py algorithm/tests/test_v5_resolution.py
git commit -m "feat(resolver): assess provider compatibility"
```

### Task 3: Implement The Six Mutually Exclusive Resolution Outcomes

**Files:**
- Modify: `algorithm/core/src/algorithm_core/v5_resolution.py`
- Modify: `algorithm/tests/test_v5_resolution.py`
- Create: `tests/fixtures/v5/p8/resolution-outcomes.v5.json`

**Interfaces:**
- Consumes: assessments, optional compliant Human template, and approved constrained Agent resources.
- Produces: `resolve_requirement(request: ResolutionRequest) -> CapabilityResolutionReport` whose `outcome` is exactly one frozen outcome and candidates are sorted by compatibility class, policy, reliability descending, cost/latency ascending, then stable IDs.

Define internal `ResolutionRequest(requirement, assessments, human_template_ref)` and internal `CapabilityResolutionReport(requirement, outcome: ResolutionOutcome, ordered_candidates, rejected_candidates, human_template_ref, gap_required, reason_codes, content_sha256)`. The private Control build service converts the report into P1 `ExecutionBindingProposal` and optional P1 `CapabilityGap`; no new public model or route is introduced.

- [ ] **Step 1: Add one exact test per outcome**

```python
@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("exact", "EXACT_MATCH"),
        ("adapter", "ADAPTABLE"),
        ("agent", "COMPOSABLE"),
        ("human", "HUMAN_COVERED"),
        ("none", "GAP"),
        ("blocked", "POLICY_BLOCKED"),
    ],
)
def test_six_resolution_outcomes(case, expected, resolution_cases):
    report = resolve_requirement(resolution_cases[case])
    assert report.outcome == expected
```

- [ ] **Step 2: Run and verify incomplete classification**

Run: `uv run pytest algorithm/tests/test_v5_resolution.py -q`

Expected: FAIL until all six cases are classified.

- [ ] **Step 3: Implement precedence and coexistence rules**

Use precedence: policy applying to every allowed path -> `POLICY_BLOCKED`; exact -> `EXACT_MATCH`; approved deterministic adapter -> `ADAPTABLE`; approved constrained Agent -> `COMPOSABLE`; compliant Human only -> `HUMAN_COVERED`; otherwise `GAP`. Record `gap_required=True` for `HUMAN_COVERED` without auto coverage, but retain the single outcome. Repeat resolution with reversed repository input and assert identical report hash.

- [ ] **Step 4: Run all six cases and determinism checks**

Run: `uv run pytest algorithm/tests/test_v5_resolution.py -q`

Expected: PASS for six outcomes, policy precedence, Human+Gap coexistence, and stable sorting/hash.

- [ ] **Step 5: Commit the resolver**

```bash
git add algorithm/core/src/algorithm_core/v5_resolution.py algorithm/tests/test_v5_resolution.py tests/fixtures/v5/p8/resolution-outcomes.v5.json
git commit -m "feat(resolver): classify six resolution outcomes"
```

### Task 4: Persist Deduplicated Capability Gaps

**Files:**
- Create: `backend/services/control_api/src/control_api/v5/gap_repository.py`
- Create: `backend/tests/integration/test_v5_gap_repository.py`

**Interfaces:**
- Consumes: P1 `CapabilityGapRecord` from `agent_sdk.db.v5_models` and `CapabilityGap` contract.
- Produces: `CapabilityGapRepository.upsert_from_report(workspace_id, report) -> CapabilityGapRecord` and `list(workspace_id, status, priority, limit, cursor) -> list[CapabilityGapRecord]`; dedup key is P1's frozen `CapabilityGap.dedupe_hash` stored in `(workspace_id, dedupe_key)`. Owner and lifecycle updates use P1's existing record fields through private repository methods only; P8 adds no mutation route.

- [ ] **Step 1: Write integration tests for traceability and dedup**

```python
@pytest.mark.integration
async def test_human_covered_resolution_creates_one_traceable_gap(repository, report):
    first = await repository.upsert_from_report(WORKSPACE, report)
    second = await repository.upsert_from_report(WORKSPACE, report)
    assert second.id == first.id
    gap = CapabilityGap.model_validate(first.gap)
    assert gap.requirement_id == report.requirement.id
    assert gap.workflow_revision_ref == report.requirement.workflow_revision_ref
    assert gap.stage_id == report.requirement.stage_id
    assert gap.action_id == report.requirement.action_id
```

- [ ] **Step 2: Run and verify missing repository failure**

Run: `uv run pytest backend/tests/integration/test_v5_gap_repository.py -q`

Expected: FAIL because the repository is absent.

- [ ] **Step 3: Implement repository lifecycle using P1 tables only**

Lock rows for update, increment optimistic version, require owner before `IN_PROGRESS`, require a verified Capability/Binding reference before `CLOSED`, allow `WONT_FIX` with reason, and keep closed gaps immutable. Scope every query by workspace and rely on P1 RLS.

- [ ] **Step 4: Run repository and RLS tests**

Run: `uv run pytest backend/tests/integration/test_v5_gap_repository.py -m integration -q`

Expected: PASS for dedup, priority, owner, lifecycle, stale version, and cross-workspace invisibility.

- [ ] **Step 5: Commit gap persistence**

```bash
git add backend/services/control_api/src/control_api/v5/gap_repository.py backend/tests/integration/test_v5_gap_repository.py
git commit -m "feat(resolver): persist capability gaps"
```

### Task 5: Build-Time Resolution Service And Binding Proposals

**Files:**
- Create: `algorithm/core/src/algorithm_core/v5_binding_proposals.py`
- Create: `backend/services/control_api/src/control_api/v5/resolution_service.py`
- Modify: `backend/services/control_api/src/control_api/v5_release_compiler.py`
- Create: `algorithm/tests/test_v5_binding_proposals.py`
- Create: `backend/tests/unit/test_v5_resolution_service.py`

**Interfaces:**
- Consumes: confirmed Workflow Revision, current P5 registry snapshot, Human templates, and six-outcome reports.
- Produces: `propose_execution_binding(report) -> tuple[ExecutionBindingProposal, CapabilityGap | None]` and private `V5ResolutionService.resolve_build_candidate(candidate: WorkflowBuildCandidate) -> list[ExecutionBindingProposal]`; the existing P3 Build Candidate review/confirm/compile flow remains the only public orchestration surface.

- [ ] **Step 1: Write proposal invariants**

```python
def test_gap_does_not_replace_human_primary_binding(human_covered_report):
    proposal, gap = propose_execution_binding(human_covered_report)
    assert proposal.strategy == "HUMAN_PRIMARY"
    assert proposal.human_template_ref == human_covered_report.human_template_ref
    assert proposal.capability_binding_refs == []
    assert gap is not None
```

- [ ] **Step 2: Run and verify missing proposal/API behavior**

Run: `uv run pytest algorithm/tests/test_v5_binding_proposals.py backend/tests/unit/test_v5_resolution_service.py -q`

Expected: FAIL with missing proposal function/private service.

- [ ] **Step 3: Implement proposals and explicit confirmation**

Exact/Adaptable/Composable proposals carry P1 `capability_binding_refs` and remain `PROPOSED`. Human coverage preserves `HUMAN_PRIMARY` and `human_template_ref`. Gap is persisted separately. Policy blocked produces a non-confirmable proposal. The service writes only P1 `CapabilityRequirementRecord`, `ExecutionBindingProposalRecord`, and optional `CapabilityGapRecord`; existing P3 confirmation continues to use `ConfirmWorkflowBuildCandidateRequest { candidate_id, candidate_content_hash }` and no endpoint mutates Action Contracts or topology.

- [ ] **Step 4: Run focused tests**

Run: `uv run pytest algorithm/tests/test_v5_binding_proposals.py backend/tests/unit/test_v5_resolution_service.py backend/tests/integration/test_v5_gap_repository.py -q`

Expected: PASS.

- [ ] **Step 5: Commit APIs and proposals**

```bash
git add algorithm/core/src/algorithm_core/v5_binding_proposals.py backend/services/control_api/src/control_api/v5/resolution_service.py backend/services/control_api/src/control_api/v5_release_compiler.py algorithm/tests/test_v5_binding_proposals.py backend/tests/unit/test_v5_resolution_service.py
git commit -m "feat(resolver): propose governed execution bindings"
```

### Task 6: Extend Snapshot Population With Complete Automatic Locks

**Files:**
- Create: `backend/services/control_api/src/control_api/v5_automatic_snapshot.py`
- Modify: `backend/services/control_api/src/control_api/v5_release_compiler.py`
- Modify: `backend/workers/agent_compiler/src/agent_compiler/v5_processor.py`
- Create: `backend/tests/unit/test_v5_automatic_snapshot.py`
- Create: `tests/fixtures/v5/p8/automatic-snapshot.v5.json`

**Interfaces:**
- Consumes: confirmed P3 Build Candidate/Binding proposals and exact P5 resources.
- Produces: existing P1 `ActionExecutionPlan` and `ExecutionPlanSnapshot` fields populated with ordered `LockedProviderCandidate`s: `provider_ref`, optional `capability_binding_ref`, `executor_ref`, optional input/output Adapter refs, optional Prompt/Model Route refs, `governance_policy_ref`, timeout/attempt/cost limits, Human template, exact `fallback_order`, and validator refs. P8 adds no Snapshot field.

- [ ] **Step 1: Write a complete-lock rejection test**

```python
@pytest.mark.parametrize(
    "missing",
    [
        "provider_ref",
        "executor_ref",
        "input_adapter_ref",
        "prompt_ref",
        "model_route_ref",
        "governance_policy_ref",
    ],
)
def test_compiler_rejects_incomplete_automatic_lock(automatic_build, missing):
    broken = remove_lock(automatic_build, missing)
    with pytest.raises(ValueError, match=missing):
        build_automatic_snapshot(broken)
```

- [ ] **Step 2: Run and verify compiler lacks automatic lock population**

Run: `uv run pytest backend/tests/unit/test_v5_automatic_snapshot.py -q`

Expected: FAIL because `build_automatic_snapshot` is missing.

- [ ] **Step 3: Populate frozen fields and bind hashes**

For each Action populate only P1 `ActionExecutionPlan`: contract/binding refs, strategy, ordered P1 `LockedProviderCandidate`s, Human template, exact ordinal permutation in `fallback_order`, and Action/Stage validator refs. Every `ResourceRefV5` carries its content hash; Executor artifact/config hashes remain authoritative in the P1 `ProviderExecutor` resource addressed by `executor_ref`, not in a new Snapshot field. Reject hash mismatch, suspended Provider, unapproved Adapter/Executor, or `POLICY_BLOCKED`. Do not serialize a Catalog snapshot.

- [ ] **Step 4: Run compiler and P3 regressions**

Run: `uv run pytest backend/tests/unit/test_v5_automatic_snapshot.py backend/tests/unit/test_v5_release* -q`

Expected: PASS; Human-only Snapshot fixture hash is unchanged; automatic fixture contains `action_plans[].candidates` and no `capability_catalog`.

- [ ] **Step 5: Commit Snapshot extension**

```bash
git add backend/services/control_api/src/control_api/v5_automatic_snapshot.py backend/services/control_api/src/control_api/v5_release_compiler.py backend/workers/agent_compiler/src/agent_compiler/v5_processor.py backend/tests/unit/test_v5_automatic_snapshot.py tests/fixtures/v5/p8/automatic-snapshot.v5.json
git commit -m "feat(compiler): lock automatic provider plans"
```

### Task 7: Runtime Governance Evaluator With Denial Precedence

**Files:**
- Create: `backend/services/runtime_api/src/runtime_api/v5/governance.py`
- Create: `backend/tests/unit/test_v5_governance.py`

**Interfaces:**
- Consumes: one locked Snapshot candidate, principal/invocation context, current Provider health by exact locked ref, and remaining budget.
- Produces: `GovernanceEvaluator.evaluate(candidate, context) -> GovernanceDecision`; dimensions are permission, data class/transfer, risk, cost, health, tenant policy, and emergency suspension.

- [ ] **Step 1: Write denial-precedence tests**

```python
@pytest.mark.parametrize("dimension", ["permission", "data", "risk", "cost", "health", "tenant_policy"])
def test_any_governance_denial_rejects_candidate(dimension, candidate, context):
    decision = evaluator_with_denial(dimension).evaluate(candidate, context)
    assert decision.outcome == "DENIED"
    assert decision.provider_ref == candidate.provider_ref
    assert dimension in decision.reason_codes
```

- [ ] **Step 2: Run and verify failure**

Run: `uv run pytest backend/tests/unit/test_v5_governance.py -q`

Expected: FAIL because the evaluator is absent.

- [ ] **Step 3: Implement deny-overrides evaluation**

Evaluate all dimensions, sort reasons, include policy/health versions and input data-class summary, never include Secrets/raw sensitive values, and return frozen P1 decision statuses. Emergency suspension denies even a historically active locked Provider. A `POLICY_BLOCKED` binding produces the frozen non-bypassable public error before candidate iteration.

- [ ] **Step 4: Run governance tests**

Run: `uv run pytest backend/tests/unit/test_v5_governance.py -q`

Expected: PASS for all dimensions, redaction, emergency suspension, and deterministic decision hash.

- [ ] **Step 5: Commit governance evaluator**

```bash
git add backend/services/runtime_api/src/runtime_api/v5/governance.py backend/tests/unit/test_v5_governance.py
git commit -m "feat(runtime): evaluate locked provider governance"
```

### Task 8: Exact Locked Provider Calls And Durable Invocations

**Files:**
- Create: `backend/services/runtime_api/src/runtime_api/v5/provider_client.py`
- Create: `backend/tests/unit/test_v5_provider_client.py`
- Create: `backend/tests/unit/test_v5_worker_locked_execution.py`

**Interfaces:**
- Consumes: P5 `LockedProviderExecutionRequest`/`LockedProviderExecutionResult`, `/internal/v5/invocations`, locked Provider and Executor refs/hashes, Adapter refs, Action input, Snapshot ID/hash, ActionExecution ID, candidate ordinal, attempt.
- Produces: `V5ProviderClient.invoke(request: LockedProviderExecutionRequest) -> LockedProviderExecutionResult`; idempotency key is canonical `(run_id, action_execution_id, candidate_ordinal, attempt, snapshot_hash)`.

- [ ] **Step 1: Write exact-ref and idempotency tests**

```python
async def test_worker_executes_exact_snapshot_executor_and_replays_result(client, worker):
    first = await client.invoke(invocation)
    second = await client.invoke(invocation)
    assert second == first
    assert worker.executed_refs == [invocation.executor_ref]
    assert worker.registry_search_count == 0
```

- [ ] **Step 2: Run and verify missing V5 invocation path**

Run: `uv run pytest backend/tests/unit/test_v5_provider_client.py backend/tests/unit/test_v5_worker_locked_execution.py -q`

Expected: FAIL with missing client/route.

- [ ] **Step 3: Implement exact invocation and persist-before-return**

Runtime creates the Invocation record and governance link before HTTP. Worker verifies provider/executor/adapter hashes against its deployment whitelist, performs deterministic adapter input/output steps, executes the exact ref, and caches the result by invocation ID. It never selects by Provider kind or queries Registry.

- [ ] **Step 4: Run focused tests**

Run: `uv run pytest backend/tests/unit/test_v5_provider_client.py backend/tests/unit/test_v5_worker_locked_execution.py -q`

Expected: PASS for replay, hash mismatch, unavailable executor, timeout, and redacted audit.

- [ ] **Step 5: Commit provider calls**

```bash
git add backend/services/runtime_api/src/runtime_api/v5/provider_client.py backend/tests/unit/test_v5_provider_client.py backend/tests/unit/test_v5_worker_locked_execution.py
git commit -m "feat(runtime): invoke exact locked providers"
```

### Task 9: Candidate Order, Validation, And Locked Human Fallback

**Files:**
- Create: `backend/services/runtime_api/src/runtime_api/v5/automatic_execution.py`
- Modify: `backend/services/runtime_api/src/runtime_api/v5/coordinator.py`
- Create: `backend/tests/unit/test_v5_automatic_execution.py`

**Interfaces:**
- Consumes: P4 ActionExecution repository/state machine, complete Snapshot Action plan, governance evaluator, V5 Provider client, Human Task dispatcher, and common Action/Stage validators.
- Produces: `execute_action_plan(action_execution_id: UUID) -> ActionExecution`; tries only locked candidates in order and follows the locked strategy/fallback.

- [ ] **Step 1: Write candidate/fallback/policy tests**

```python
async def test_auto_failure_uses_only_locked_human_fallback(runtime, snapshot):
    result = await runtime.execute(snapshot, provider_results={"auto-1": "FAILED"})
    assert result.status == "WAITING_FOR_HUMAN"
    assert [item.provider_ref.id for item in runtime.invocations] == ["auto-1"]
    assert runtime.human_tasks[-1].template_ref.id == "human-review"

async def test_policy_denial_does_not_fall_back(runtime, policy_blocked_snapshot):
    result = await runtime.execute(policy_blocked_snapshot)
    assert result.status == "FAILED"
    assert result.error.category == "POLICY_BLOCKED"
    assert runtime.human_tasks == []
```

- [ ] **Step 2: Run and verify missing orchestration**

Run: `uv run pytest backend/tests/unit/test_v5_automatic_execution.py -q`

Expected: FAIL because the automatic executor is absent.

- [ ] **Step 3: Implement the Snapshot-only loop**

Transition `PENDING -> RESOLVING`; evaluate governance and persist decision; if allowed, `RUNNING` and invoke; persist result; validate through the same Action validator; on locked retry/next candidate continue; on locked Human fallback dispatch P4 task and enter `WAITING_FOR_HUMAN`; on success `VALIDATING -> COMPLETED`. Governance denial skips only that candidate unless it is binding-level `POLICY_BLOCKED`; never invent a fallback.

- [ ] **Step 4: Run automatic and P4 Human regressions**

Run: `uv run pytest backend/tests/unit/test_v5_automatic_execution.py backend/tests/unit/runtime_v5/test_state_machine.py backend/tests/unit/runtime_v5/test_validators.py backend/tests/unit/runtime_v5/test_human_tasks.py backend/tests/unit/runtime_v5/test_coordinator.py backend/tests/integration/test_v5_runtime_repository.py backend/tests/integration/test_v5_runtime_api.py -q`

Expected: PASS; Human-only behavior remains unchanged.

- [ ] **Step 5: Commit runtime orchestration**

```bash
git add backend/services/runtime_api/src/runtime_api/v5/automatic_execution.py backend/services/runtime_api/src/runtime_api/v5/coordinator.py backend/tests/unit/test_v5_automatic_execution.py
git commit -m "feat(runtime): govern automatic action execution"
```

### Task 10: Prove Runtime Has No Open Catalog

**Files:**
- Create: `backend/tests/integration/test_v5_automatic_runtime.py`
- Create: `backend/tests/unit/test_v5_no_catalog_imports.py`

**Interfaces:**
- Consumes: real P5 registry at build time, P8 resolver/compiler, then a stopped/failing registry during run.
- Produces: executable proof that new registry entries after release are invisible to an existing Run and runtime modules do not import Catalog repositories.

- [ ] **Step 1: Write the release-boundary integration test**

```python
@pytest.mark.integration
async def test_run_uses_snapshot_after_registry_is_unavailable(platform):
    release = await platform.build_and_release_with_provider("provider-a")
    await platform.registry.register("provider-b", higher_score=True)
    platform.registry.fail_all_reads()
    run = await platform.runtime.start(release)
    assert run.invocations[0].provider_id == "provider-a"
    assert platform.registry.read_count_after_release == 0
```

- [ ] **Step 2: Run and observe any runtime Catalog dependency**

Run: `uv run pytest backend/tests/integration/test_v5_automatic_runtime.py backend/tests/unit/test_v5_no_catalog_imports.py -q`

Expected: FAIL if runtime discovers candidates or imports a Registry/Catalog repository.

- [ ] **Step 3: Remove open-Catalog dependencies**

Allow only exact health/status lookup by locked ref in governance; this lookup cannot return substitutes. Add an AST test rejecting imports containing `catalog`, `CapabilityRepository`, `ProviderRepository`, or `BindingRepository` under `backend/services/runtime_api/src/runtime_api/v5/` except the exact health port.

- [ ] **Step 4: Run integration and restart/idempotency tests**

Run: `uv run pytest backend/tests/integration/test_v5_automatic_runtime.py backend/tests/unit/test_v5_no_catalog_imports.py backend/tests/unit/test_v5_automatic_execution.py -q`

Expected: PASS; Provider B is never seen, worker restart reuses persisted Invocation, and registry read count after release is 0.

- [ ] **Step 5: Commit boundary proof**

```bash
git add backend/tests/integration/test_v5_automatic_runtime.py backend/tests/unit/test_v5_no_catalog_imports.py
git commit -m "test: prove V5 runtime is catalog closed"
```

### Task 11: Publish P8 Fixtures And Run Full Verification

**Files:**
- Create: `tests/fixtures/v5/p8/manifest.json`
- Create: `tests/fixtures/v5/p8/governance-decisions.v5.json`
- Create: `tests/fixtures/v5/p8/invocations.v5.json`
- Modify: existing P8 fixture files only to canonicalize final generated values.

**Interfaces:**
- Consumes: all P8 outputs and P1 canonical fixture utility.
- Produces: P8 manifest consumed by P9B, including schema version, canonical hash, Foundation Commit, producer plan, and source test for each fixture.

- [ ] **Step 1: Add a manifest coverage test**

```python
def test_p8_manifest_covers_all_fixture_files(p8_manifest, p8_fixture_paths):
    assert {item["path"] for item in p8_manifest["fixtures"]} == {
        str(path.relative_to(ROOT)) for path in p8_fixture_paths
    }
```

- [ ] **Step 2: Run before final manifest generation**

Run: `uv run pytest algorithm/tests/test_v5_resolution.py backend/tests/unit/test_v5_automatic_snapshot.py -q`

Expected: FAIL the manifest coverage assertion until all fixture hashes are recorded.

- [ ] **Step 3: Generate canonical fixtures from tests, not handwritten payloads**

Use P1 fixture utility to validate/serialize public `ExecutionBindingProposal`, `CapabilityGap`, `ExecutionPlanSnapshot`, `GovernanceDecision`, and `Invocation` payloads. Serialize the internal six-outcome report as test evidence only, with an explicit `internal_schema` key rather than presenting it as a public P1 contract. Verify no fixture key is named `capability_catalog`, `provider_catalog`, or `catalog_candidates`.

- [ ] **Step 4: Run complete P8 verification**

Run: `uv run ruff check algorithm/core/src/algorithm_core/v5_requirements.py algorithm/core/src/algorithm_core/v5_resolution.py algorithm/core/src/algorithm_core/v5_binding_proposals.py backend/services/control_api/src/control_api/v5 backend/services/control_api/src/control_api/v5_automatic_snapshot.py backend/services/runtime_api/src/runtime_api/v5 backend/services/capability_worker/src/capability_worker/v5 backend/workers/agent_compiler/src/agent_compiler/v5_processor.py && uv run mypy && uv run pytest algorithm/tests/test_v5_requirements.py algorithm/tests/test_v5_resolution.py algorithm/tests/test_v5_binding_proposals.py backend/tests/integration/test_v5_gap_repository.py backend/tests/unit/test_v5_resolution_service.py backend/tests/unit/test_v5_automatic_snapshot.py backend/tests/unit/test_v5_governance.py backend/tests/unit/test_v5_provider_client.py backend/tests/unit/test_v5_worker_locked_execution.py backend/tests/unit/test_v5_automatic_execution.py backend/tests/unit/test_v5_no_catalog_imports.py backend/tests/integration/test_v5_automatic_runtime.py -q && uv run python -m backend.scripts.export_contracts --check && test "$(uv run alembic heads | wc -l)" -eq 1 && test "$(uv run alembic -c algorithm/alembic.ini heads | wc -l)" -eq 1`

Expected: PASS; contract export has no drift; both migration head counts equal 1.

- [ ] **Step 5: Commit fixtures and verification manifest**

```bash
git add tests/fixtures/v5/p8 algorithm/tests backend/tests
git commit -m "test: publish P8 governed provider fixtures"
```

## Focused Verification

```bash
uv run pytest algorithm/tests/test_v5_requirements.py algorithm/tests/test_v5_resolution.py algorithm/tests/test_v5_binding_proposals.py backend/tests/integration/test_v5_gap_repository.py backend/tests/unit/test_v5_resolution_service.py -q
uv run pytest backend/tests/unit/test_v5_automatic_snapshot.py backend/tests/unit/test_v5_governance.py backend/tests/unit/test_v5_provider_client.py backend/tests/unit/test_v5_worker_locked_execution.py backend/tests/unit/test_v5_automatic_execution.py backend/tests/unit/test_v5_no_catalog_imports.py -q
uv run pytest backend/tests/integration/test_v5_automatic_runtime.py -q
uv run python -m backend.scripts.export_contracts --check
test "$(uv run alembic heads | wc -l)" -eq 1
test "$(uv run alembic -c algorithm/alembic.ini heads | wc -l)" -eq 1
```

Expected: all commands pass; no generated contract/migration drift; a Run remains executable with Registry unavailable and cannot observe a post-release Provider.

## Completion Criteria

- CapabilityRequirement is deterministically derived from ActionContract semantics and constraints, not names or Catalog topology.
- Resolver produces and tests all six mutually exclusive outcomes with deterministic precedence/order/hash.
- Gaps are traceable, deduplicated, prioritized, assignable, lifecycle-managed, and may coexist with Human coverage.
- Binding proposals are explicit and require review/confirmation; no Action Contract or topology mutation occurs.
- Snapshot locks every automatic dependency and contains no open Catalog.
- Governance evaluates every candidate call, persists auditable decisions, and denial cannot be bypassed by Agent/Human fallback.
- Runtime invokes exact locked Provider/Executor/Adapter refs, validates all outputs through P4 validators, and uses only locked candidate order/fallback.
- Human-only P7 releases remain runnable without registry/worker calls.
- P8 fixtures/manifests are stable inputs for P9B.
- No public contract, ORM, migration, generated artifact, event, error, or status semantic change occurred outside P1; Foundation defects use the stop/rebase path.
