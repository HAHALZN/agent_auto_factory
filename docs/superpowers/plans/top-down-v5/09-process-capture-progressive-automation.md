# Process Capture And Progressive Automation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Establish governed Process Capture and Reference Dataset foundations after P4, then, only after P7, P8, and P9A pass, add Gold review, offline/Shadow/Assisted evaluation, promotion/demotion, and drift governance without changing running Snapshots.

**Architecture:** P9 is split by a hard internal gate. P9A branches after P4 and may run in parallel with P8: it projects P4's frozen runtime/task/validator/checkpoint events into append-only process observations, versioned metrics, governed Reference Datasets, and evidence-backed Stage boundary suggestions that can only become normal P2 Patch candidates. P9B starts only from a branch containing accepted P7, P8, and P9A: it adds reviewed Gold Dataset versions, offline evaluation, non-impacting Shadow execution, Human-responsible Assisted execution, and a lifecycle controller that promotes or demotes only by proposing a new Binding/Release; active Runs retain their original Snapshot.

**Tech Stack:** Python 3.11/3.12, Pydantic v2 frozen V5 contracts, FastAPI, SQLAlchemy 2 async, PostgreSQL 16/pgvector, pytest 8, P4 runtime events/tasks/checkpoints, P2 Patch validation/confirmation, P8 governed Provider runtime, evaluation-engine.

## Global Constraints

- **P9A gate:** begin only after P4 is accepted on the P1 Foundation; P9A may run in parallel with P8 and must not depend on P7/P8 code.
- **P9B gate:** begin only after P7, P8, and P9A are all accepted and merged. The gate command and evidence are mandatory before the first P9B code change.
- Canonical Foundation inputs are only `contracts/foundation/v5-foundation.json` and `contracts/fixtures/v5/foundation-manifest.json`; no alternate Foundation/freeze manifest path is valid.
- Treat P1 public contracts, shared ORM skeleton, migrations, generated outputs, statuses, events, and errors as frozen. P9 fills P1-defined tables/fields and uses P1-defined event/proposal/dataset contracts.
- Do not add/alter public Pydantic contracts, ORM tables/columns, Control or Algorithm migrations, OpenAPI/JSON Schema/generated TypeScript, event names, public errors, or status enums.
- Process Capture records runtime facts; it cannot change Action output, validation result, route, checkpoint, task state, Binding, Release, or active Snapshot.
- Captured Human output is `Reference Process Data`, never Gold or training data by default.
- Apply data minimization, consent/purpose authorization, field-level redaction/pseudonymization, workspace access control, and retention before dataset inclusion.
- Metrics must be partitioned by Workflow Revision, Action Contract, Binding, Provider, Dataset, and Snapshot versions; never aggregate incompatible versions into one trend.
- Stage suggestions use only aggregated/redacted evidence and remain `PROPOSED`; they pass the normal P2 schema/semantic validators and explicit user confirmation. No suggestion auto-applies a Patch.
- Gold promotion requires independent review or adjudication, provenance, scope, quality statement, version, retention, and immutable sample hashes.
- Shadow reads the same locked Action input but cannot influence ActionExecution, Human Task, validator result, route, checkpoint, output, fallback, or business event stream.
- Assisted keeps HumanProvider responsible for final standard output; automatic output is a suggestion and the Human difference is captured.
- Provider promotion/demotion creates a new Execution Binding and Release. Never mutate an existing Release or a running Snapshot.
- Promote only through `OFFLINE -> SHADOW -> ASSISTED -> ACTIVE`; use `DEGRADED` and `SUSPENDED` for governed demotion. Agent promotion requires separate evidence that dynamic multi-step behavior is necessary.
- Quality decline, distribution drift, policy change, health failure, fallback/error threshold breach, or dataset invalidation triggers a proposed demotion to Assisted/Human-primary or suspension according to frozen policy.
- `POLICY_BLOCKED` cannot be overridden by Shadow, Assisted, promotion, fallback, or Human review.
- If P9 needs a missing public capture/dataset/lifecycle field or P1 table/index/RLS/migration, stop that phase. Save the failing test plus Foundation/gate hashes, report to P1, and do not create side tables, JSON extension fields, private public-contract copies, migration revisions, or generated edits. Resume only after P1 publishes a new Foundation Commit and all dependent branches rebase. P9B must rerun its full gate after any such rebase.

---

## Objectives And Non-Goals

P9A owns capture, metrics, Reference Dataset governance, and private Stage suggestions. P9B owns Gold review/adjudication, offline/Shadow/Assisted evaluation, promotion/demotion, and drift. P9 implements only P1's existing Reference Dataset, dataset review/adjudication, and promotion-evaluation route skeletons; it does not add metrics, export, suggestion, Shadow, Assisted, or lifecycle routes, change business contracts/topology automatically, train models, generate Provider code, bypass P8 governance, or modify active Snapshots.

## Public Inputs And Outputs

- P9A consumes P4 frozen event stream, `ActionExecutionRecord`, `HumanTaskV5Record`, validator/checkpoint records, P1 `ProcessCaptureEventRecord`, `ProcessMetricObservationRecord`, `ReferenceDatasetRecord`, and `DatasetItemRecord`, and P2 Patch proposal service.
- P9A produces append-only P1 `ProcessCaptureEvent`s, P1 `ProcessMetricObservation`s, immutable P1 `ReferenceDataset` versions and `DatasetItem`s, private Stage boundary suggestions, and a P9A fixture manifest/gate report.
- P9B consumes P7 real Human-only seam, P8 Snapshot/governance/invocation fixtures, P9A Reference Datasets/metrics, and evaluation-engine.
- P9B produces P1 Gold `ReferenceDataset` versions, private offline/Shadow/Assisted reports, P1 `PromotionEvaluation`s, new confirmed Bindings/Releases, private drift decisions, and P9B fixtures.

## File Structure

### P9A Files

- `backend/services/runtime_api/src/runtime_api/v5/process_capture.py`: idempotent event-to-observation projector; no runtime decision methods.
- `backend/services/runtime_api/src/runtime_api/v5/capture_redaction.py`: policy-driven minimization, redaction, pseudonymization, and evidence references.
- `backend/services/runtime_api/src/runtime_api/v5/process_repository.py`: P1 process observation repository.
- `algorithm/core/src/algorithm_core/v5_process_metrics.py`: pure version-partitioned metrics.
- `algorithm/services/algorithm_api/src/algorithm_api/v5_metrics_repository.py`: metric window persistence/query.
- `algorithm/services/algorithm_api/src/algorithm_api/v5_reference_datasets.py`: immutable Reference Dataset builder/repository over governed observations.
- `algorithm/core/src/algorithm_core/v5_stage_suggestions.py`: evidence thresholds and proposed Patch construction.
- `algorithm/services/algorithm_api/src/algorithm_api/v5_capture_services.py`: private metric/dataset/suggestion orchestration; no HTTP routes.
- `backend/services/control_api/src/control_api/main.py`: implement only P1's existing `GET/POST /api/v5/reference-datasets` skeleton.
- `backend/tests/unit/test_v5_process_capture.py`: capture idempotency and non-interference.
- `backend/tests/unit/test_v5_capture_redaction.py`: minimization/redaction/retention/access.
- `algorithm/tests/test_v5_process_metrics.py`: formula and version partition tests.
- `algorithm/tests/test_v5_reference_datasets.py`: provenance/version/export tests.
- `algorithm/tests/test_v5_stage_suggestions.py`: evidence and no-auto-apply tests.
- `tests/fixtures/v5/p9a/*`: capture/metrics/reference/suggestion fixtures and manifest.

### P9B Files

- `algorithm/services/algorithm_api/src/algorithm_api/v5_gold_datasets.py`: review assignments, adjudication, immutable Gold versions.
- `algorithm/evaluation_engine/src/evaluation_engine/v5_offline.py`: locked-dataset quality/reliability/cost/latency/safety evaluation.
- `backend/services/runtime_api/src/runtime_api/v5/shadow.py`: out-of-band, Snapshot-locked shadow queue/executor.
- `backend/services/runtime_api/src/runtime_api/v5/assisted.py`: suggestion attachment to P4 Human work task without changing responsibility.
- `algorithm/core/src/algorithm_core/v5_promotion.py`: lifecycle eligibility and new Binding/Release proposals.
- `algorithm/core/src/algorithm_core/v5_drift.py`: versioned baseline/current window drift and demotion decisions.
- `algorithm/services/algorithm_api/src/algorithm_api/v5_automation_lifecycle.py`: private reports/proposals repository and orchestration.
- `backend/services/control_api/src/control_api/main.py`: implement only P1's existing dataset review/adjudication and promotion-evaluation skeletons.
- `backend/tests/integration/test_v5_shadow_non_interference.py`: business result equivalence with Shadow disabled/enabled.
- `backend/tests/integration/test_v5_assisted_responsibility.py`: Human final responsibility/diff capture.
- `algorithm/tests/test_v5_gold_datasets.py`: review/adjudication invariants.
- `algorithm/tests/test_v5_offline_evaluation.py`: fixed dataset thresholds.
- `algorithm/tests/test_v5_promotion.py`: staged promotion/new release/no snapshot mutation.
- `algorithm/tests/test_v5_drift.py`: drift/demotion/suspension.
- `backend/tests/e2e/test_v5_progressive_automation.py`: Human -> Shadow -> Assisted -> Active -> Degraded journey.
- `tests/fixtures/v5/p9b/*`: Gold/evaluation/lifecycle/drift fixtures and manifest.

## P9A Capture Foundation

### Task 1: Enforce The P9A Gate And Capture Non-Interference Harness

**Files:**
- Create: `backend/tests/seams/test_p9a_gate.py`
- Create: `backend/tests/unit/test_v5_process_capture.py`

**Interfaces:**
- Consumes: `contracts/foundation/v5-foundation.json`, `contracts/fixtures/v5/foundation-manifest.json`, and `backend/tests/fixtures/v5/runtime-manifest.json` with accepted P4 producer commit.
- Produces: `assert_p9a_gate()` and a before/after runtime projection comparator over ActionExecution, output, route, checkpoint, and business events.

- [ ] **Step 1: Write the gate test**

```python
def test_p9a_requires_p4_and_both_canonical_foundation_files(
    git, foundation, foundation_fixture_manifest, p4_manifest
):
    assert foundation_fixture_manifest["foundation_commit"] == foundation["foundation_commit"]
    assert git.is_ancestor(foundation["foundation_commit"], "HEAD")
    assert git.is_ancestor(p4_manifest["producer_commit"], "HEAD")
    assert p4_manifest["foundation_commit"] == foundation["foundation_commit"]
```

- [ ] **Step 2: Run the P9A gate before implementation**

Run: `uv run pytest backend/tests/seams/test_p9a_gate.py -q`

Expected: PASS only on a branch containing accepted P4 and matching P1 hashes; otherwise stop P9A.

- [ ] **Step 3: Write the failing non-interference test**

```python
async def test_capture_cannot_change_business_projection(runtime_case):
    without_capture = await runtime_case.run(capture_enabled=False)
    with_capture = await runtime_case.run(capture_enabled=True)
    assert with_capture.business_projection == without_capture.business_projection
    assert with_capture.capture_observation_count > 0
```

- [ ] **Step 4: Run and verify capture is not implemented**

Run: `uv run pytest backend/tests/unit/test_v5_process_capture.py -q`

Expected: FAIL because the capture projector is absent, while the gate remains PASS.

- [ ] **Step 5: Commit the P9A gate/harness**

```bash
git add backend/tests/seams/test_p9a_gate.py backend/tests/unit/test_v5_process_capture.py
git commit -m "test(capture): enforce P9A gate and non-interference"
```

### Task 2: Redact And Persist Idempotent Process Observations

**Files:**
- Create: `backend/services/runtime_api/src/runtime_api/v5/capture_redaction.py`
- Create: `backend/services/runtime_api/src/runtime_api/v5/process_repository.py`
- Create: `backend/services/runtime_api/src/runtime_api/v5/process_capture.py`
- Create: `backend/tests/unit/test_v5_capture_redaction.py`
- Modify: `backend/tests/unit/test_v5_process_capture.py`

**Interfaces:**
- Consumes: P4 events for Action input/final output, task edits/submissions, validators, durations, revision/rejection, exception/fallback, evidence refs, handoff/escalation, checkpoint, and frozen version refs.
- Produces: `CaptureProjector.project(event) -> ProcessCaptureEvent | None`; dedup key is frozen source event ID; repository `append(event: ProcessCaptureEvent) -> bool` is idempotent through P1 `ProcessCaptureEventRecord`.

Do not define `ProcessObservation`: P1 `ProcessCaptureEvent` already contains source ID, minimized summaries, evidence refs, duration fields, validation/revision/fallback/handoff facts, and version dimensions and is the only persisted payload.

- [ ] **Step 1: Write redaction and replay tests**

```python
def test_capture_minimizes_and_redacts_sensitive_fields(capture_policy, action_event):
    observation = CaptureProjector(capture_policy).project(action_event)
    assert observation.input_summary["customer_email"] == "[PSEUDONYMIZED]"
    assert "api_key" not in observation.input_summary
    assert observation.evidence_refs[0].id == "artifact:case-17"

async def test_replayed_event_creates_one_observation(repository, observation):
    assert await repository.append(observation) is True
    assert await repository.append(observation) is False
```

- [ ] **Step 2: Run and verify missing projector/repository failure**

Run: `uv run pytest backend/tests/unit/test_v5_capture_redaction.py backend/tests/unit/test_v5_process_capture.py -q`

Expected: FAIL with missing modules.

- [ ] **Step 3: Implement an allowlist projector**

Use Action Contract data classifications and workspace capture policy to select fields. Store summaries/hashes and governed artifact references, not Secrets or unrestricted raw payloads. Include Workflow/Stage/Action Contract/Human Template/Binding/Provider/Snapshot versions, queue/work/end-to-end durations, validation errors, revision count, rejection reason, fallback, handoff, escalation, and interruption. The projector catches persistence failure, emits the frozen internal capture-failed metric, and never fails/advances the business Action.

- [ ] **Step 4: Run capture tests including non-interference**

Run: `uv run pytest backend/tests/unit/test_v5_capture_redaction.py backend/tests/unit/test_v5_process_capture.py -q`

Expected: PASS for replay, redaction, capture outage, and identical business projection.

- [ ] **Step 5: Commit capture foundation**

```bash
git add backend/services/runtime_api/src/runtime_api/v5/capture_redaction.py backend/services/runtime_api/src/runtime_api/v5/process_repository.py backend/services/runtime_api/src/runtime_api/v5/process_capture.py backend/tests/unit/test_v5_capture_redaction.py backend/tests/unit/test_v5_process_capture.py
git commit -m "feat(capture): persist governed process observations"
```

### Task 3: Compute Version-Partitioned Process Metrics

**Files:**
- Create: `algorithm/core/src/algorithm_core/v5_process_metrics.py`
- Create: `algorithm/services/algorithm_api/src/algorithm_api/v5_metrics_repository.py`
- Create: `algorithm/tests/test_v5_process_metrics.py`

**Interfaces:**
- Consumes: governed observations within `[window_start, window_end)`.
- Produces: `compute_process_metrics(observations, window) -> list[ProcessMetricWindow]` grouped by workspace, Workflow Revision, Stage, Action Contract, Binding, Provider, Dataset, Snapshot; metrics include contract completeness, coverage, queue/work/end-to-end latency, first-pass acceptance, revision, escalation, fallback, quality, cost, reliability, handoff, checkpoint reuse, and recovery success.

`ProcessMetricWindow` is an internal frozen dataclass containing the complete version-dimension key, window bounds, sample count, nullable metric values, and canonical hash; repositories flatten each metric into P1 `ProcessMetricObservationRecord` rows.

- [ ] **Step 1: Write formula and partition tests**

```python
def test_metrics_do_not_mix_contract_or_binding_versions(observations):
    windows = compute_process_metrics(observations, WINDOW)
    keys = {(item.contract_ref.version, item.binding_ref.version) for item in windows}
    assert keys == {("1.0.0", "1.0.0"), ("1.0.0", "2.0.0")}
    assert windows[0].first_pass_acceptance_rate == pytest.approx(0.5)
```

- [ ] **Step 2: Run and verify missing metrics code**

Run: `uv run pytest algorithm/tests/test_v5_process_metrics.py -q`

Expected: FAIL with missing `compute_process_metrics`.

- [ ] **Step 3: Implement explicit denominators and immutable windows**

Define first-pass rate as Actions accepted on first submission divided by completed Actions; revision/escalation/fallback rates use completed plus terminal-failed Actions; latency percentiles use the frozen P1 quantile rule. Empty denominators return `None`, not zero. Upsert only an identical hash; changed results require a new metric window version.

- [ ] **Step 4: Run metrics tests**

Run: `uv run pytest algorithm/tests/test_v5_process_metrics.py -q`

Expected: PASS for formulas, empty windows, partitioning, and deterministic hashes.

- [ ] **Step 5: Commit metrics**

```bash
git add algorithm/core/src/algorithm_core/v5_process_metrics.py algorithm/services/algorithm_api/src/algorithm_api/v5_metrics_repository.py algorithm/tests/test_v5_process_metrics.py
git commit -m "feat(capture): compute versioned process metrics"
```

### Task 4: Build Governed Reference Dataset Versions

**Files:**
- Create: `algorithm/services/algorithm_api/src/algorithm_api/v5_reference_datasets.py`
- Create: `algorithm/tests/test_v5_reference_datasets.py`

**Interfaces:**
- Consumes: explicit dataset scope, capture purpose/consent policy, observation IDs, Action Contract version, retention date, actor.
- Produces: `ReferenceDatasetRepository.create_version(request: ReferenceDataset) -> tuple[ReferenceDatasetRecord, list[DatasetItemRecord]]`; immutable sorted `item_hashes`; `kind` remains `REFERENCE` and status follows P1 `DatasetStatus`.

Return P1 `ReferenceDataset` plus its persisted P1 `DatasetItem` list; do not create `ReferenceDatasetVersion` or another public schema.

- [ ] **Step 1: Write authorization, provenance, and non-Gold tests**

```python
async def test_reference_dataset_is_not_gold(repository, governed_observations):
    dataset = await repository.create_version(reference_request(governed_observations))
    assert dataset.resource.kind == "REFERENCE"
    assert dataset.resource.quality_statement is None
    assert all(item.source_capture_event_id for item in dataset.items)
    assert dataset.resource.item_hashes == sorted(item.item_sha256 for item in dataset.items)
```

- [ ] **Step 2: Run and verify missing repository failure**

Run: `uv run pytest algorithm/tests/test_v5_reference_datasets.py -q`

Expected: FAIL because the Reference Dataset repository is absent.

- [ ] **Step 3: Implement governed immutable versions**

Reject observations outside workspace/contract/scope, lacking allowed purpose/consent, beyond retention, or containing unresolved sensitive fields. Store provenance, redaction policy version, selection query hash, sample hash, creator, and expiry. Export returns a manifest plus authorized sample refs; it never flips status to Gold.

- [ ] **Step 4: Run dataset tests**

Run: `uv run pytest algorithm/tests/test_v5_reference_datasets.py -q`

Expected: PASS for immutable versioning, unauthorized access, retention exclusion, redaction, provenance, and explicit non-Gold status.

- [ ] **Step 5: Commit Reference Dataset support**

```bash
git add algorithm/services/algorithm_api/src/algorithm_api/v5_reference_datasets.py algorithm/tests/test_v5_reference_datasets.py
git commit -m "feat(capture): build governed reference datasets"
```

### Task 5: Propose Evidence-Backed Stage Boundaries Without Applying Them

**Files:**
- Create: `algorithm/core/src/algorithm_core/v5_stage_suggestions.py`
- Create: `algorithm/tests/test_v5_stage_suggestions.py`
- Create: `algorithm/services/algorithm_api/src/algorithm_api/v5_capture_services.py`

**Interfaces:**
- Consumes: aggregated/redacted metrics for cross-team handoff, fixed gate, long wait, reused result, checkpoint reuse, failure isolation, and permission/audit boundary.
- Produces: `suggest_stage_boundaries(graph, metrics, policy) -> list[StageBoundarySuggestion]`; private `submit_stage_suggestion(suggestion) -> WorkflowCandidateView | StageFlowCandidateView` invokes P2's existing internal Patch proposal service and never confirms a revision.

Define `StageBoundarySuggestion` as an internal frozen dataclass with `id`, `base_revision`, `base_content_sha256`, `action_ids`, `reason_codes`, metric-window refs/hashes, proposed P1 Patch operations, `status: Literal["PROPOSED"]`, and canonical hash. The accepted API response is P1 `WorkflowCandidateView`/`StageFlowCandidateView`.

- [ ] **Step 1: Write threshold and no-auto-apply tests**

```python
def test_repeated_handoff_and_checkpoint_reuse_propose_stage_boundary(graph, metrics):
    suggestions = suggest_stage_boundaries(graph, metrics, POLICY)
    assert suggestions[0].evidence.reason_codes == ["CROSS_TEAM_HANDOFF", "CHECKPOINT_REUSE"]
    assert suggestions[0].status == "PROPOSED"

async def test_accepting_suggestion_creates_unconfirmed_patch(client, suggestion):
    candidate = await client.accept_suggestion(suggestion.id)
    assert candidate.pending_patch.status == "VALIDATED"
    assert candidate.committed_revision == suggestion.base_revision
```

- [ ] **Step 2: Run and verify missing suggestion engine**

Run: `uv run pytest algorithm/tests/test_v5_stage_suggestions.py -q`

Expected: FAIL with missing engine/private handoff.

- [ ] **Step 3: Implement deterministic evidence rules and P2 handoff**

Require minimum sample count plus at least one boundary signal; include metric window IDs/hashes and expected impact. Use aggregated values only. The private service invokes P2 Patch proposal, then normal schema/semantic validators; it exposes no route, has no confirm call, and cannot mutate a revision.

- [ ] **Step 4: Run suggestion and P2 regressions**

Run: `uv run pytest algorithm/tests/test_v5_stage_suggestions.py algorithm/tests/test_v5_patches.py -q`

Expected: PASS; formal graph changes only after the existing P2 confirm endpoint is separately called.

- [ ] **Step 5: Commit Stage suggestions**

```bash
git add algorithm/core/src/algorithm_core/v5_stage_suggestions.py algorithm/services/algorithm_api/src/algorithm_api/v5_capture_services.py algorithm/tests/test_v5_stage_suggestions.py
git commit -m "feat(capture): propose evidence-backed stage boundaries"
```

### Task 6: Implement The Frozen Reference Dataset Skeleton Only

**Files:**
- Modify: `backend/services/control_api/src/control_api/main.py`
- Create: `backend/tests/unit/test_v5_capture_api.py`

**Interfaces:**
- Consumes: P9A Reference Dataset repository and P1's exact `GET/POST /api/v5/reference-datasets` skeleton using `ReferenceDataset` as the create/success model.
- Produces: behavior behind only those two frozen operations; capture append, metric queries, item export, and Stage suggestions remain private and add no route.

- [ ] **Step 1: Write role/workspace/retention API tests**

```python
async def test_reference_dataset_create_uses_frozen_route_and_model(client, editor_token, payload):
    response = await client.post("/api/v5/reference-datasets", json=payload, headers=editor_token)
    assert response.status_code == 201
    assert ReferenceDataset.model_validate(response.json()).kind == "REFERENCE"
```

- [ ] **Step 2: Run and verify the skeleton still returns 501**

Run: `uv run pytest backend/tests/unit/test_v5_capture_api.py -q`

Expected: FAIL with P1 `FOUNDATION_BEHAVIOR_NOT_IMPLEMENTED` until repository behavior replaces the skeleton response.

- [ ] **Step 3: Implement only the two frozen operations**

Enforce workspace scope, create permission, retention on list reads, and idempotency on create. Add an OpenAPI assertion that P9A introduces no metric, export, suggestion, or capture route; authorized internal export uses repository methods and governed object references only.

- [ ] **Step 4: Run API and security tests**

Run: `uv run pytest backend/tests/unit/test_v5_capture_api.py backend/tests/unit/test_auth.py -q`

Expected: PASS.

- [ ] **Step 5: Commit P9A APIs**

```bash
git add backend/services/control_api/src/control_api/main.py backend/tests/unit/test_v5_capture_api.py
git commit -m "feat(capture): implement reference dataset skeleton"
```

### Task 7: Publish P9A Fixtures And Gate Report

**Files:**
- Create: `tests/fixtures/v5/p9a/process-observations.v5.json`
- Create: `tests/fixtures/v5/p9a/process-metrics.v5.json`
- Create: `tests/fixtures/v5/p9a/reference-dataset.v5.json`
- Create: `tests/fixtures/v5/p9a/stage-suggestions.v5.json`
- Create: `tests/fixtures/v5/p9a/manifest.json`
- Create: `tests/fixtures/v5/p9a/gate-report.json`

**Interfaces:**
- Consumes: P9A canonical outputs and P1 fixture helper.
- Produces: machine-readable report with Foundation/P4 commits, focused commands, non-interference result, fixture hashes, and `p9a_status: PASSED` consumed by the P9B gate.

- [ ] **Step 1: Write the gate-report validation test**

```python
def test_p9a_gate_report_proves_capture_non_interference(report):
    assert report["p9a_status"] == "PASSED"
    assert report["business_projection_equal"] is True
    assert report["reference_dataset_quality_status"] == "REFERENCE"
    assert report["auto_applied_patch_count"] == 0
```

- [ ] **Step 2: Run full P9A verification before marking passed**

Run: `uv run ruff check backend/services/runtime_api/src/runtime_api/v5/process_capture.py backend/services/runtime_api/src/runtime_api/v5/capture_redaction.py backend/services/runtime_api/src/runtime_api/v5/process_repository.py algorithm/core/src/algorithm_core/v5_process_metrics.py algorithm/core/src/algorithm_core/v5_stage_suggestions.py algorithm/services/algorithm_api/src/algorithm_api/v5_metrics_repository.py algorithm/services/algorithm_api/src/algorithm_api/v5_reference_datasets.py && uv run mypy && uv run pytest backend/tests/seams/test_p9a_gate.py backend/tests/unit/test_v5_process_capture.py backend/tests/unit/test_v5_capture_redaction.py backend/tests/unit/test_v5_capture_api.py algorithm/tests/test_v5_process_metrics.py algorithm/tests/test_v5_reference_datasets.py algorithm/tests/test_v5_stage_suggestions.py -q`

Expected: PASS before `p9a_status` may be written as `PASSED`.

- [ ] **Step 3: Generate fixtures and gate report from test results**

Record exact commands, commits, hashes, `business_projection_equal=true`, `reference_dataset_quality_status=REFERENCE`, and `auto_applied_patch_count=0`. Do not hand-edit sample hashes.

- [ ] **Step 4: Verify no Foundation/migration/generated drift**

Run: `FOUNDATION_COMMIT="$(jq -r .foundation_commit contracts/foundation/v5-foundation.json)" && uv run python -m backend.scripts.export_contracts --check && test "$(uv run alembic heads | wc -l)" -eq 1 && test "$(uv run alembic -c algorithm/alembic.ini heads | wc -l)" -eq 1 && git diff --exit-code "$FOUNDATION_COMMIT"...HEAD -- contracts/python/agent_contracts/src/agent_contracts backend/packages/agent_sdk/src/agent_sdk/db/v5_models.py algorithm/services/algorithm_api/src/algorithm_api/v5_models.py backend/migrations algorithm/migrations frontend/console/src/generated && git diff --exit-code -- contracts/python/agent_contracts/src/agent_contracts backend/packages/agent_sdk/src/agent_sdk/db/v5_models.py algorithm/services/algorithm_api/src/algorithm_api/v5_models.py backend/migrations algorithm/migrations frontend/console/src/generated`

Expected: PASS with no diff in P1-owned paths.

- [ ] **Step 5: Commit P9A stable outputs**

```bash
git add tests/fixtures/v5/p9a
git commit -m "test(capture): publish P9A gate evidence"
```

## P9B Progressive Automation

### Task 8: Enforce The P9B Gate After P7, P8, And P9A

**Files:**
- Create: `backend/tests/seams/test_p9b_gate.py`

**Interfaces:**
- Consumes: P7 cutover commit from the integrated branch, `tests/fixtures/v5/p8/manifest.json`, `tests/fixtures/v5/p9a/gate-report.json`, `tests/fixtures/v5/p9a/manifest.json`, `contracts/foundation/v5-foundation.json`, and `contracts/fixtures/v5/foundation-manifest.json`.
- Produces: `assert_p9b_gate()`; no P9B module may be imported or feature enabled unless it passes.

- [ ] **Step 1: Write the hard gate test**

```python
def test_p9b_requires_p7_p8_and_p9a(
    git, p7_cutover_commit, p8_manifest, p9a_report, foundation, foundation_fixture_manifest
):
    assert git.is_ancestor(p7_cutover_commit, "HEAD")
    assert git.is_ancestor(p8_manifest["producer_commit"], "HEAD")
    assert git.is_ancestor(p9a_report["producer_commit"], "HEAD")
    assert p9a_report["p9a_status"] == "PASSED"
    assert p9a_report["business_projection_equal"] is True
    assert p9a_report["auto_applied_patch_count"] == 0
    assert {
        foundation_fixture_manifest["foundation_commit"],
        p8_manifest["foundation_commit"],
        p9a_report["foundation_commit"],
    } == {
        foundation["foundation_commit"]
    }
```

- [ ] **Step 2: Run before any P9B code change**

Run: `uv run pytest backend/tests/seams/test_p9b_gate.py -q`

Expected: PASS only on the integrated P7+P8+P9A branch. On failure, stop P9B; do not scaffold later modules or enable flags.

- [ ] **Step 3: Add a source-tree guard**

The same test rejects imports/routes for `v5_gold_datasets`, `runtime_api.v5.shadow`, `runtime_api.v5.assisted`, `v5_promotion`, and `v5_drift` when gate evidence is absent or mismatched.

- [ ] **Step 4: Re-run the gate and Foundation integrity checks**

Run: `uv run pytest backend/tests/seams/test_p9b_gate.py backend/tests/seams/test_v5_foundation_integrity.py -q`

Expected: PASS.

- [ ] **Step 5: Commit the P9B gate**

```bash
git add backend/tests/seams/test_p9b_gate.py
git commit -m "test(automation): enforce P9B dependency gate"
```

### Task 9: Review And Adjudicate Immutable Gold Dataset Versions

**Files:**
- Create: `algorithm/services/algorithm_api/src/algorithm_api/v5_gold_datasets.py`
- Create: `algorithm/tests/test_v5_gold_datasets.py`

**Interfaces:**
- Consumes: immutable Reference Dataset version, independent reviewer assignments, sample review decisions, adjudicator decision for disagreements, quality statement, retention/access policy.
- Produces: `GoldDatasetRepository.create_review`, `submit_review`, `adjudicate`, and `publish_version -> tuple[ReferenceDatasetRecord, list[DatasetItemRecord]]`; immutable P1 `ReferenceDataset(kind=GOLD)` references exact item hashes.

Use P1 `ReferenceDataset` with `kind=GOLD`, non-empty `quality_statement`, and included P1 `DatasetItem.item_sha256` values after P1 `DatasetReview`/`DatasetAdjudication` decisions; do not define `GoldDatasetVersion` or a second dataset contract. Implement only P1's existing review/adjudication route skeletons.

- [ ] **Step 1: Write review/adjudication tests**

```python
async def test_disagreement_requires_independent_adjudication(repository, reference_dataset):
    review = await repository.create_review(reference_dataset.id, reviewers=[A, B])
    await repository.submit_review(review.id, A, {"sample-1": "ACCEPT"})
    await repository.submit_review(review.id, B, {"sample-1": "REJECT"})
    with pytest.raises(ConflictError, match="adjudication"):
        await repository.publish_version(review.id)
```

- [ ] **Step 2: Run and verify missing Gold repository**

Run: `uv run pytest algorithm/tests/test_v5_gold_datasets.py -q`

Expected: FAIL with missing module.

- [ ] **Step 3: Implement independent review and immutable publication**

Require reviewer != source actor for designated critical samples, prevent duplicate reviewer vote, require adjudicator distinct from conflicting reviewers, preserve rejected samples/reasons in audit but exclude them from Gold, and require quality statement plus scope/version/retention. Publishing creates a new version; Reference Dataset remains unchanged.

- [ ] **Step 4: Run Gold tests**

Run: `uv run pytest algorithm/tests/test_v5_gold_datasets.py -q`

Expected: PASS for agreement, disagreement, reviewer independence, provenance, immutability, and access/retention.

- [ ] **Step 5: Commit Gold governance**

```bash
git add algorithm/services/algorithm_api/src/algorithm_api/v5_gold_datasets.py algorithm/tests/test_v5_gold_datasets.py
git commit -m "feat(automation): govern Gold dataset review"
```

### Task 10: Offline Evaluation On Locked Dataset Versions

**Files:**
- Create: `algorithm/evaluation_engine/src/evaluation_engine/v5_offline.py`
- Create: `algorithm/tests/test_v5_offline_evaluation.py`

**Interfaces:**
- Consumes: exact Gold Dataset ref/hash, Action Contract ref/hash, P8 Provider/Binding/Executor/Adapter/Prompt/Model Route locks, evaluation policy thresholds.
- Produces: `run_offline_evaluation(request) -> OfflineEvaluationReport` with quality, contract, safety, reliability, cost, latency, per-slice results, and eligibility.

`OfflineEvaluationReport` is internal and frozen: exact dataset/provider/binding/dependency refs and hashes, sample count, unrounded aggregate/per-slice metrics, threshold policy ref/hash, reason codes, `eligible_for_shadow`, and canonical hash. Promotion persists its values in P1 `PromotionEvaluation.metrics`/`criteria` rather than exposing a new public DTO.

- [ ] **Step 1: Write fixed-threshold tests**

```python
def test_offline_gate_requires_quality_reliability_cost_latency_and_safety(report_factory):
    report = report_factory(quality=0.96, reliability=0.999, cost=0.03, latency=1.2, safety=1.0)
    assert evaluate_offline_gate(report, POLICY).eligible_for_shadow is True
    assert evaluate_offline_gate(report.model_copy(update={"safety_rate": 0.99}), POLICY).eligible_for_shadow is False
```

- [ ] **Step 2: Run and verify missing offline evaluator**

Run: `uv run pytest algorithm/tests/test_v5_offline_evaluation.py -q`

Expected: FAIL with missing evaluator.

- [ ] **Step 3: Implement reproducible evaluation**

Reject Reference-only datasets and any lock/hash mismatch. Execute the exact P8 locked resources, compare standard outputs with Gold using frozen validators/scorers, report overall and data-class/scope slices, and apply policy thresholds without rounding before decisions.

- [ ] **Step 4: Run offline tests**

Run: `uv run pytest algorithm/tests/test_v5_offline_evaluation.py algorithm/tests/test_evaluation_engine.py -q`

Expected: PASS for reproducibility, threshold boundaries, invalid dataset, and hash mismatch.

- [ ] **Step 5: Commit offline evaluation**

```bash
git add algorithm/evaluation_engine/src/evaluation_engine/v5_offline.py algorithm/tests/test_v5_offline_evaluation.py
git commit -m "feat(automation): evaluate providers offline"
```

### Task 11: Shadow Execution With Proven Business Non-Interference

**Files:**
- Create: `backend/services/runtime_api/src/runtime_api/v5/shadow.py`
- Create: `backend/tests/integration/test_v5_shadow_non_interference.py`

**Interfaces:**
- Consumes: completed Human-primary Action input, P8 locked shadow candidate plan, P8 governance/client, Action Contract validator, Gold/reference comparison policy.
- Produces: private frozen `ShadowEvaluationReport` persisted into P1 `PromotionEvaluation.metrics`/`criteria` for the `OFFLINE -> SHADOW` evidence window; no new ORM row, route, ActionExecution, or business event mutation.

- [ ] **Step 1: Write byte-equivalent business projection tests**

```python
@pytest.mark.integration
async def test_shadow_cannot_change_business_result(platform, release):
    baseline = await platform.complete_run(release, shadow=False)
    shadowed = await platform.complete_run(release, shadow=True, shadow_output={"decision": "wrong"})
    assert shadowed.business_projection == baseline.business_projection
    assert shadowed.shadow_reports[0].affected_business_result is False
```

- [ ] **Step 2: Run and verify missing shadow implementation**

Run: `uv run pytest backend/tests/integration/test_v5_shadow_non_interference.py -q`

Expected: FAIL with missing shadow queue/executor.

- [ ] **Step 3: Implement an out-of-band queue**

Enqueue only after the authoritative Human input/output are durably available. Invoke only the release-locked shadow candidate under P8 governance and a separate shadow idempotency key/budget. Keep candidate output, validator result, comparison, cost, latency, and denial/error in the private evaluation-engine report, then persist only P1 `PromotionEvaluation` fields. Do not add a Shadow table/route, emit P4 business events, write checkpoints, trigger fallback, or expose output to the Human before final submission.

- [ ] **Step 4: Run non-interference, denial, and restart tests**

Run: `uv run pytest backend/tests/integration/test_v5_shadow_non_interference.py backend/tests/unit/test_v5_automatic_execution.py -q`

Expected: PASS; Shadow failure/denial/outage leaves the business projection unchanged and replay creates one record.

- [ ] **Step 5: Commit Shadow mode**

```bash
git add backend/services/runtime_api/src/runtime_api/v5/shadow.py backend/tests/integration/test_v5_shadow_non_interference.py
git commit -m "feat(automation): add non-impacting Shadow mode"
```

### Task 12: Assisted Execution With Human Responsibility

**Files:**
- Create: `backend/services/runtime_api/src/runtime_api/v5/assisted.py`
- Create: `backend/tests/integration/test_v5_assisted_responsibility.py`

**Interfaces:**
- Consumes: Snapshot strategy `HUMAN_ASSISTED`, P8 governed suggestion candidate, P4 `ACTION_WORK` task, same Action validator.
- Produces: suggestion in P1 `HumanTaskV5.request` as non-authoritative content, Human final output, and P1 `ProcessCaptureEvent.suggestion_summary`/`human_edit_summary`; no new task field, route, or table.

- [ ] **Step 1: Write responsibility and validation tests**

```python
@pytest.mark.integration
async def test_assisted_suggestion_never_completes_action(platform, assisted_release):
    task = await platform.start_to_task(assisted_release)
    await platform.wait_for_suggestion(task.id)
    action = await platform.action_execution(task.action_execution_id)
    assert action.status == "WAITING_FOR_HUMAN"
    assert action.final_output is None
    completed = await platform.submit(task.id, {"decision": "human-edited"})
    assert completed.final_output == {"decision": "human-edited"}
```

- [ ] **Step 2: Run and verify missing Assisted path**

Run: `uv run pytest backend/tests/integration/test_v5_assisted_responsibility.py -q`

Expected: FAIL until suggestions attach without completing Actions.

- [ ] **Step 3: Implement suggestion-only behavior**

Persist governance/invocation before attaching suggestion, label provenance/version/confidence, allow Human accept/edit/reject, validate only Human submission as final output, and capture field-level diff/rejection reason. Suggestion failure leaves a normal Human task; `POLICY_BLOCKED` records no suggestion and cannot be bypassed.

- [ ] **Step 4: Run Assisted and Human regressions**

Run: `uv run pytest backend/tests/integration/test_v5_assisted_responsibility.py backend/tests/integration/test_v5_runtime_api.py backend/tests/unit/runtime_v5/test_human_tasks.py -q`

Expected: PASS for accept/edit/reject, suggestion failure, policy denial, revision loop, and Human responsibility.

- [ ] **Step 5: Commit Assisted mode**

```bash
git add backend/services/runtime_api/src/runtime_api/v5/assisted.py backend/tests/integration/test_v5_assisted_responsibility.py
git commit -m "feat(automation): add Human-responsible Assisted mode"
```

### Task 13: Promotion Creates New Bindings And Releases

**Files:**
- Create: `algorithm/core/src/algorithm_core/v5_promotion.py`
- Create: `algorithm/services/algorithm_api/src/algorithm_api/v5_automation_lifecycle.py`
- Create: `algorithm/tests/test_v5_promotion.py`
- Modify: `backend/services/control_api/src/control_api/main.py`

**Interfaces:**
- Consumes: offline/Shadow/Assisted reports, minimum sample/window/duration thresholds, P8 Binding proposal/compiler APIs, current Release/Snapshot.
- Produces: `evaluate_promotion(evidence, policy) -> PromotionEvaluation` and a proposed new Binding/Build Candidate/Release; modes `OFFLINE`, `SHADOW`, `ASSISTED`, `ACTIVE`.

Return P1 `PromotionEvaluation` directly; pending/rejected evaluations have no new refs, while approved evaluations contain both `new_binding_ref` and `new_release_ref`. Implement only P1's existing `POST /api/v5/promotion-evaluations` skeleton; no separate lifecycle route is added.

- [ ] **Step 1: Write staged transition and immutability tests**

```python
@pytest.mark.parametrize(
    ("current", "target"),
    [("OFFLINE", "SHADOW"), ("SHADOW", "ASSISTED"), ("ASSISTED", "ACTIVE")],
)
def test_only_next_stage_can_be_proposed(current, target, eligible_evidence):
    assert evaluate_promotion(eligible_evidence(current), POLICY).proposed_mode == target

def test_promotion_never_mutates_running_snapshot(platform):
    old = platform.running_snapshot_hash
    proposal = platform.propose_promotion()
    assert proposal.new_binding_version != platform.current_binding_version
    assert platform.running_snapshot_hash == old
```

- [ ] **Step 2: Run and verify missing lifecycle engine**

Run: `uv run pytest algorithm/tests/test_v5_promotion.py -q`

Expected: FAIL with missing promotion engine.

- [ ] **Step 3: Implement auditable staged proposals**

Require exact Contract/Provider/Dataset scope, consecutive eligible windows, no unresolved policy/safety failures, and each next state only. On approval, call P8 to create a new Binding proposal and P3/P8 compiler to create a new Release. Preserve Human fallback for Active. Agent target additionally requires an evidence flag for dynamic multi-step/tool-observation necessity and constrained Agent review.

- [ ] **Step 4: Run promotion and P8 regressions**

Run: `uv run pytest algorithm/tests/test_v5_promotion.py backend/tests/unit/test_v5_automatic_snapshot.py backend/tests/integration/test_v5_automatic_runtime.py -q`

Expected: PASS; existing Run keeps old Snapshot and a new Run uses the promoted Release only after explicit confirmation.

- [ ] **Step 5: Commit promotion lifecycle**

```bash
git add algorithm/core/src/algorithm_core/v5_promotion.py algorithm/services/algorithm_api/src/algorithm_api/v5_automation_lifecycle.py algorithm/tests/test_v5_promotion.py backend/services/control_api/src/control_api/main.py
git commit -m "feat(automation): govern staged provider promotion"
```

### Task 14: Drift Detection, Demotion, Degradation, And Suspension

**Files:**
- Create: `algorithm/core/src/algorithm_core/v5_drift.py`
- Create: `algorithm/tests/test_v5_drift.py`
- Modify: `algorithm/services/algorithm_api/src/algorithm_api/v5_automation_lifecycle.py`

**Interfaces:**
- Consumes: version-partitioned baseline/current windows for quality, disagreement, fallback, exceptions, reliability, cost, latency, data distribution, health, policy, and dataset validity.
- Produces: `evaluate_drift(baseline, current, policy) -> PromotionEvaluation`; `proposed_mode` is `DEGRADED`, `ASSISTED`, or `SUSPENDED`, `target_strategy` may be `HUMAN_ASSISTED` or `HUMAN_PRIMARY`, and structural changes always use new binding/release except emergency runtime suspension.

Return P1 `PromotionEvaluation` directly with exact `baseline_metric_refs`/`current_metric_refs`, `reason_codes`, `drift_action`, `proposed_mode`, `target_strategy`, `allow_fallback`, and content hash. Approved structural action contains new Binding/Release refs; no `DriftDecision` DTO, row, or route is added.

- [ ] **Step 1: Write threshold/hysteresis and policy tests**

```python
def test_quality_drift_proposes_assisted_demotion():
    decision = evaluate_drift(BASELINE, current(quality_drop=0.08), POLICY)
    assert decision.drift_action == "DEMOTE"
    assert decision.target_strategy == "HUMAN_ASSISTED"

def test_policy_change_suspends_without_fallback():
    decision = evaluate_drift(BASELINE, current(policy_blocked=True), POLICY)
    assert decision.proposed_mode == "SUSPENDED"
    assert decision.allow_fallback is False
```

- [ ] **Step 2: Run and verify missing drift engine**

Run: `uv run pytest algorithm/tests/test_v5_drift.py -q`

Expected: FAIL with missing engine.

- [ ] **Step 3: Implement version-safe windows and demotion precedence**

Reject mixed Contract/Binding/Provider/Dataset versions. Use minimum sample sizes, consecutive-window hysteresis, absolute safety/policy blockers, and sorted evidence. Emergency Provider suspension causes P8 governance denial for active Runs; structural demotion creates a proposed new Binding/Release for new Runs. Never rewrite an old Snapshot.

- [ ] **Step 4: Run drift, promotion, and governance tests**

Run: `uv run pytest algorithm/tests/test_v5_drift.py algorithm/tests/test_v5_promotion.py backend/tests/unit/test_v5_governance.py -q`

Expected: PASS for quality/distribution/cost/latency/health/policy/dataset drift, hysteresis, and no bypass.

- [ ] **Step 5: Commit drift governance**

```bash
git add algorithm/core/src/algorithm_core/v5_drift.py algorithm/tests/test_v5_drift.py algorithm/services/algorithm_api/src/algorithm_api/v5_automation_lifecycle.py
git commit -m "feat(automation): demote providers on drift"
```

### Task 15: Progressive Automation E2E And Stable Fixtures

**Files:**
- Create: `backend/tests/e2e/test_v5_progressive_automation.py`
- Create: `tests/fixtures/v5/p9b/gold-dataset.v5.json`
- Create: `tests/fixtures/v5/p9b/offline-report.v5.json`
- Create: `tests/fixtures/v5/p9b/shadow-report.v5.json`
- Create: `tests/fixtures/v5/p9b/assisted-report.v5.json`
- Create: `tests/fixtures/v5/p9b/promotion-decisions.v5.json`
- Create: `tests/fixtures/v5/p9b/drift-decisions.v5.json`
- Create: `tests/fixtures/v5/p9b/manifest.json`

**Interfaces:**
- Consumes: live P7 Human-only platform, P8 governed Provider, P9A Reference Dataset, all P9B lifecycle modules.
- Produces: end-to-end evidence and canonical fixtures for Human -> Gold/offline -> Shadow -> Assisted -> Active -> drift -> Degraded/Human path.

- [ ] **Step 1: Write the complete lifecycle E2E**

```python
@pytest.mark.e2e
async def test_progressive_automation_never_mutates_active_snapshots(platform):
    reference = await platform.capture_human_runs(count=50)
    gold = await platform.review_to_gold(reference)
    await platform.pass_offline(gold)
    shadow_release = await platform.promote_to_shadow()
    assert await platform.shadow_business_output(shadow_release) == await platform.human_output()
    assisted_release = await platform.promote_to_assisted()
    assert (await platform.run_assisted(assisted_release)).responsible_party == "HUMAN"
    active_release = await platform.promote_to_active()
    old_run = await platform.start(active_release)
    degraded_release = await platform.trigger_quality_drift()
    assert old_run.snapshot_hash != degraded_release.snapshot_hash
```

- [ ] **Step 2: Run and verify the first missing integrated lifecycle seam**

Run: `uv run pytest backend/tests/e2e/test_v5_progressive_automation.py -m e2e -vv`

Expected: FAIL at the first incomplete real seam; no skipping P9B states.

- [ ] **Step 3: Complete integration seams and generate fixtures from the passing scenario**

Record exact dataset/report/decision hashes and Foundation/P7/P8/P9A commits. Assert Reference remains Reference, Shadow affects no business output, Assisted responsibility is Human, every transition has a new Binding/Release, drift demotes, and policy block has no fallback.

- [ ] **Step 4: Run full P9 verification**

Run: `uv run ruff check backend/services/runtime_api/src/runtime_api/v5 algorithm/core/src/algorithm_core/v5_process_metrics.py algorithm/core/src/algorithm_core/v5_stage_suggestions.py algorithm/core/src/algorithm_core/v5_promotion.py algorithm/core/src/algorithm_core/v5_drift.py algorithm/services/algorithm_api/src/algorithm_api/v5_metrics_repository.py algorithm/services/algorithm_api/src/algorithm_api/v5_reference_datasets.py algorithm/services/algorithm_api/src/algorithm_api/v5_gold_datasets.py algorithm/services/algorithm_api/src/algorithm_api/v5_automation_lifecycle.py algorithm/evaluation_engine/src/evaluation_engine/v5_offline.py && uv run mypy && uv run pytest backend/tests/seams/test_p9a_gate.py backend/tests/seams/test_p9b_gate.py backend/tests/unit/test_v5_process_capture.py backend/tests/unit/test_v5_capture_redaction.py algorithm/tests/test_v5_process_metrics.py algorithm/tests/test_v5_reference_datasets.py algorithm/tests/test_v5_stage_suggestions.py algorithm/tests/test_v5_gold_datasets.py algorithm/tests/test_v5_offline_evaluation.py algorithm/tests/test_v5_promotion.py algorithm/tests/test_v5_drift.py backend/tests/integration/test_v5_shadow_non_interference.py backend/tests/integration/test_v5_assisted_responsibility.py backend/tests/e2e/test_v5_progressive_automation.py -q && uv run python -m backend.scripts.export_contracts --check && test "$(uv run alembic heads | wc -l)" -eq 1 && test "$(uv run alembic -c algorithm/alembic.ini heads | wc -l)" -eq 1`

Expected: PASS; no contract/migration drift; both migration head counts equal 1.

- [ ] **Step 5: Commit P9B evidence**

```bash
git add backend/tests/e2e/test_v5_progressive_automation.py tests/fixtures/v5/p9b
git commit -m "test(automation): verify progressive automation lifecycle"
```

## Gate Commands

P9A entry, immediately after P4:

```bash
uv run pytest backend/tests/seams/test_p9a_gate.py -q
```

Expected: PASS with matching P1 Foundation and accepted P4 producer commit. P9A work stops otherwise.

P9B entry, after P7 + P8 + P9A:

```bash
uv run pytest backend/tests/seams/test_p9b_gate.py backend/tests/seams/test_v5_foundation_integrity.py -q
```

Expected: PASS with accepted P7 cutover, P8 producer, and P9A `PASSED` gate report on one Foundation. No Gold/Shadow/Assisted/promotion/drift work starts otherwise.

## Focused Verification

```bash
uv run pytest backend/tests/unit/test_v5_process_capture.py backend/tests/unit/test_v5_capture_redaction.py backend/tests/unit/test_v5_capture_api.py -q
uv run pytest algorithm/tests/test_v5_process_metrics.py algorithm/tests/test_v5_reference_datasets.py algorithm/tests/test_v5_stage_suggestions.py -q
uv run pytest algorithm/tests/test_v5_gold_datasets.py algorithm/tests/test_v5_offline_evaluation.py algorithm/tests/test_v5_promotion.py algorithm/tests/test_v5_drift.py -q
uv run pytest backend/tests/integration/test_v5_shadow_non_interference.py backend/tests/integration/test_v5_assisted_responsibility.py -q
uv run pytest backend/tests/e2e/test_v5_progressive_automation.py -m e2e -q
uv run python -m backend.scripts.export_contracts --check
test "$(uv run alembic heads | wc -l)" -eq 1
test "$(uv run alembic -c algorithm/alembic.ini heads | wc -l)" -eq 1
```

Expected: all commands pass; capture and Shadow business projections equal their disabled baselines; generated contracts/migrations do not drift.

## Completion Criteria

- P9A started only after P4 and published passing capture non-interference, metrics, Reference Dataset, and Stage suggestion evidence.
- Process observations are idempotent, minimized, redacted, access-controlled, retained, version-traceable, and never treated as Gold automatically.
- Metrics use explicit formulas and never mix incompatible Contract/Binding/Provider/Dataset/Snapshot versions.
- Stage suggestions are evidence-backed, redacted, validated P2 candidates and never auto-applied.
- P9B started only after the explicit P7+P8+P9A gate passed.
- Gold versions require independent review/adjudication and immutable provenance.
- Offline evaluation is reproducible on exact Gold and Provider dependency locks.
- Shadow has no path to business output/state/events/checkpoints/fallback.
- Assisted preserves Human responsibility and captures suggestion/final differences.
- Promotion follows `OFFLINE -> SHADOW -> ASSISTED -> ACTIVE`, creates new Bindings/Releases, and never changes running Snapshots.
- Drift/policy/health/dataset failures create governed degradation/demotion/suspension; `POLICY_BLOCKED` has no fallback.
- No public contract, ORM, migration, generated artifact, event, error, or status semantic change occurred outside P1; the explicit stop/rebase path handles Foundation defects.
