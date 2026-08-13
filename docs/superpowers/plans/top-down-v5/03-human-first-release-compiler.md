# P3 Human-first Release Compiler Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the Human-first V5 Build Candidate and release compiler that gives every ordinary Action a confirmed `HUMAN_PRIMARY` binding, locks Action-scoped HumanProvider templates into an immutable Action-level Snapshot, verifies source IDs and canonical hashes, and emits a deterministic release package.

**Architecture:** Consume only P1's frozen contracts/Control ORM tables and P2's checked-in fixture JSON; do not import P2 implementation. Keep candidate construction and compilation as pure `control_api` services, persistence/API orchestration in a P1-table repository and `/api/v5` router, and durable execution in `agent_compiler`. P3 emits static Build Candidate/Release/Snapshot fixtures so P4 can remain independent; P3 never imports P4 or calls Runtime API.

**Tech Stack:** Python 3.11-3.12, Pydantic v2 frozen `agent_contracts`, FastAPI, SQLAlchemy 2 async, PostgreSQL JSONB, deterministic ZIP archives, existing object-store client, pytest 8, pytest-asyncio, Ruff, mypy.

## Global Constraints

- Start from the exact P1 Foundation payload commit named by `contracts/foundation/v5-foundation.json`, not from P2. Verify `contracts/fixtures/v5/foundation-manifest.json` separately. The checked-in files under `tests/fixtures/top_down_v5/p2/` are data inputs only.
- Verify P1's frozen `contract_schema_hash`, Control/Algorithm migration heads, OpenAPI hash, generated TypeScript hash, and Foundation fixture manifest hash before implementation.
- Import P1's accepted `WorkflowRevision`, `CreateHumanFirstBuildCandidateRequest`, `ConfirmWorkflowBuildCandidateRequest`, `WorkflowBuildReview`, `PublishWorkflowReleaseRequest`, `WorkflowCompileJobViewV5`, `WorkflowBuildCandidate`, `ActionBuildCandidate`, `ExecutionBindingProposal`, `ExecutionBinding`, `HumanProviderTemplate`, `ActionExecutionPlan`, `ExecutionPlanSnapshot`, and `WorkflowReleaseV5` directly from `agent_contracts`. Do not invent aliases or transport DTOs.
- Do not modify anything under `contracts/`, `backend/migrations/`, `algorithm/migrations/`, `backend/packages/agent_sdk/src/agent_sdk/db/models.py`, `algorithm/services/algorithm_api/src/algorithm_api/models.py`, or `frontend/console/src/generated/`.
- Do not edit public contracts, ORM declarations, Alembic revisions, OpenAPI JSON, JSON Schema exports, or generated TypeScript. P1 owns them; P7 alone resolves cross-plan seams and regenerates final artifacts.
- Use only P1-owned Control ORM records `WorkflowBuildCandidateRecord`, `ExecutionBindingProposalRecord`, `ExecutionBindingRecord`, `HumanProviderTemplateRecord`, `ExecutionPlanSnapshotRecord`, `WorkflowReleaseV5Record`, and `WorkflowCompileJobRecord`. If an accepted class or column is genuinely missing, use the Foundation defect stop path.
- Build Candidates use `workflow_revision_ref: ResourceRefV5`, whose ID and `content_sha256` must resolve to the confirmed Workflow Revision. Compile jobs lock the accepted ORM fields `workflow_revision_id`, `workflow_revision_hash`, `build_candidate_id`, and `build_candidate_hash` before compiling.
- Every ordinary Action receives exactly one Action-scoped `HumanProviderTemplate` and one `ExecutionBindingProposal(strategy="HUMAN_PRIMARY")` by default. Templates reference Action Contracts by ID/version/hash and do not duplicate input, output, or acceptance schemas.
- `HUMAN_GATE` is a decision node and must never receive a HumanProvider template, execution binding, provider candidate, or Action Snapshot.
- A HumanProvider is work execution; a Human Gate is business approval/routing. Compilation must preserve this distinction.
- The P3 compiler must not query, enumerate, include, or hash the Capability/Provider Catalog. No Capability Gap is required for this Human-only milestone.
- `ExecutionPlanSnapshot.action_plans` is Action-level: each ordinary Action has an `ActionExecutionPlan` locking `action_contract_ref`, `execution_binding_ref`, strategy, ordered `candidates`, `human_template_ref`, fallback order, and Action/Stage validator refs. It has no open Catalog.
- The release package is deterministic: canonical JSON, lexicographically sorted entries, ZIP timestamp `1980-01-01T00:00:00`, mode `0644`, fixed compression, no actor timestamps or random IDs in package contents, and SHA-256 over exact bytes.
- P3 must publish static Build Candidate, Release, and Snapshot fixtures plus its own manifest. P4 consumes those fixtures, never P3 code. P3 must not import `runtime_api`, `algorithm_runtime_engine`, P4 repositories, or Human Task runtime implementation.
- P3/P4 independence is mandatory: P3 unit/integration tests run with runtime packages unavailable; P4 can validate static Snapshot fixtures before P3 merges. P7 alone adds live compiler-to-runtime seam regression.
- P3/P2 independence is mandatory during wave 1: P3 tests load P2 JSON fixtures directly and never import `algorithm_core`, `workflow_core.v5_patches`, or `algorithm_api.v5_authoring`.
- All task commits shown below are implementation-time commits. Do not commit while authoring or reviewing this plan.
- Non-goals: Workflow authoring, patch validation, runtime state machines, Human Task lifecycle, Provider/Capability resolution, worker execution of Actions, Runtime API calls, UI, Process Capture, and automatic Provider governance.

## Foundation Defect Stop Path

If an accepted P1 artifact named in `contracts/foundation/v5-foundation.json`, the P1 frozen contract/ORM inventory, or `contracts/fixtures/v5/foundation-manifest.json` is missing or fails its published check:

1. Stop the affected P3 task; do not patch through the problem locally.
2. Add no public compatibility DTO, ORM field, table, migration, generated file, alternate enum, or hash implementation.
3. Send P1 maintainers a minimal reproducer with Foundation payload commit, manifest hash, exact import/query/validation command, accepted interface, and actual failure.
4. Wait for replacement Foundation payload/attestation and manifests, rebase P3 directly onto them, and rerun Task 1 plus all previously completed P3 tests.

This path repairs Foundation defects only. It is not a normal contract-extension process.

## Frozen P1 Interfaces Used

```python
from agent_contracts import (
    ActionBuildCandidate,
    ActionExecutionPlan,
    ConfirmWorkflowBuildCandidateRequest,
    CreateHumanFirstBuildCandidateRequest,
    ExecutionBinding,
    ExecutionBindingProposal,
    ExecutionPlanSnapshot,
    HumanProviderTemplate,
    PublishWorkflowReleaseRequest,
    ResourceRefV5,
    WorkflowBuildCandidate,
    WorkflowBuildReview,
    WorkflowCompileJobViewV5,
    WorkflowReleaseV5,
    WorkflowRevision,
    canonical_json,
    content_sha256,
)
from agent_sdk.db.v5_models import (
    ExecutionBindingProposalRecord,
    ExecutionBindingRecord,
    ExecutionPlanSnapshotRecord,
    HumanProviderTemplateRecord,
    WorkflowBuildCandidateRecord,
    WorkflowCompileJobRecord,
    WorkflowReleaseV5Record,
)
```

Required P1-owned persistent fields are authoritative. `WorkflowBuildCandidateRecord` stores `(workspace_id, workflow_revision_id, workflow_revision_hash, candidate_version, status, content, content_hash, confirmed_by, confirmed_at)`. `ExecutionBindingProposalRecord` stores `(workspace_id, build_candidate_id, stage_id, action_id, proposal_version, status, proposal, content_hash, confirmation audit)`. `ExecutionBindingRecord` stores `(workspace_id, build_candidate_id, stage_id, action_id, version, strategy, binding, content_hash, created_by)`. `HumanProviderTemplateRecord` stores `(workspace_id, template_key, version, status, action_contract_sha256, template, content_sha256, created_by)`. `ExecutionPlanSnapshotRecord` stores `(workspace_id, workflow_revision_id, workflow_revision_hash, build_candidate_id, build_candidate_hash, snapshot_version, content, content_hash, created_by, created_at)`. `WorkflowReleaseV5Record` stores `(workspace_id, version, workflow_revision_id, workflow_revision_hash, build_candidate_id, build_candidate_hash, snapshot_id, snapshot_hash, manifest, manifest_hash, package_sha256, object_key, compiler_version, status, published_by, published_at)`. `WorkflowCompileJobRecord` stores the corresponding locked source IDs/hashes, requested version, compiler version, idempotency/lease/result fields. Contract resources use `content_sha256` except accepted orchestration contracts (`WorkflowRevision`, `WorkflowBuildCandidate`, candidate views), which use `content_hash`; map those fields explicitly to the ORM inventory. Do not infer columns from prior V2 Agent compile rows. Any genuinely missing accepted inventory item triggers the Foundation defect stop path.

## File Structure

- Create `backend/services/control_api/src/control_api/v5_human_build.py`: pure Human-first Build Candidate construction, Action-scoped template defaults, candidate review diff, and confirmation validation.
- Create `backend/services/control_api/src/control_api/v5_release_compiler.py`: source ID/hash validation, full-human release checks, Action Snapshot compilation, deterministic manifest/package generation.
- Create `backend/services/control_api/src/control_api/v5_release_repository.py`: P1 Control ORM reads/writes, row locks, job enqueue, immutable Snapshot/Release persistence.
- Create `backend/services/control_api/src/control_api/v5_releases.py`: `/api/v5` Build Candidate/review/confirm/compile/release router.
- Modify `backend/services/control_api/src/control_api/main.py`: include only the V5 release router.
- Create `backend/workers/agent_compiler/src/agent_compiler/v5_processor.py`: claim-to-compile orchestration, object upload, atomic persistence, and cleanup.
- Modify `backend/workers/agent_compiler/src/agent_compiler/queue.py`: claim both frozen V5 workflow compile jobs and existing jobs without changing existing semantics.
- Modify `backend/workers/agent_compiler/src/agent_compiler/main.py`: dispatch V5 jobs to `V5WorkflowCompileProcessor`.
- Create `backend/tests/unit/test_v5_p3_foundation_guard.py`: Foundation, prohibited-import, and P2/P4 independence gates.
- Create `backend/tests/unit/test_v5_human_build.py`: default bindings/templates, gate exclusion, review diff, confirmation and hash tests.
- Create `backend/tests/unit/test_v5_release_compiler.py`: source ID/hash validation, Action Snapshot, human-only rules, and deterministic package tests.
- Create `backend/tests/integration/test_v5_release_repository.py`: P1 table transactions, idempotency, immutability, and stale-input tests.
- Create `backend/tests/unit/test_v5_release_api.py`: authenticated `/api/v5` behavior using a fake repository.
- Create `backend/tests/unit/test_v5_compiler_worker.py`: V5 worker success, retry, cleanup, and no-runtime-import tests.
- Create `backend/tests/unit/test_v5_p3_fixtures.py`: P2 input validation and P3 output manifest/hash checks.
- Create `tests/fixtures/top_down_v5/p3/single-action-human-build-candidate.v5.json`: confirmed candidate derived from P2 single-Action fixture.
- Create `tests/fixtures/top_down_v5/p3/multi-action-human-build-candidate.v5.json`: confirmed candidate derived from P2 multi-Action fixture.
- Create `tests/fixtures/top_down_v5/p3/human-gate-build-candidate.v5.json`: confirmed candidate with no binding/template for the gate.
- Create `tests/fixtures/top_down_v5/p3/multi-action-human-snapshot.v5.json`: representative Action-level static Snapshot for P4.
- Create `tests/fixtures/top_down_v5/p3/multi-action-human-release.v5.json`: representative immutable Release referencing the Snapshot.
- Create `tests/fixtures/top_down_v5/p3/manifest.json`: P3 fixture manifest with exact source lineage and canonical hashes.

---

### Task 1: Verify Foundation and P2/P4 Independence

**Files:**
- Create: `backend/tests/unit/test_v5_p3_foundation_guard.py`

**Interfaces:**
- Consumes: P1 freeze manifest, frozen imports, and P2 fixture manifest.
- Produces: an executable ownership/dependency gate for every later P3 task.

- [ ] **Step 1: Write the failing Foundation and import-isolation tests**

```python
from pathlib import Path
import ast
import json
import subprocess

from agent_contracts import ExecutionPlanSnapshot, WorkflowBuildCandidate

ROOT = Path(__file__).parents[3]
P3_SOURCE = (
    ROOT / "backend/services/control_api/src/control_api/v5_human_build.py",
    ROOT / "backend/services/control_api/src/control_api/v5_release_compiler.py",
    ROOT / "backend/workers/agent_compiler/src/agent_compiler/v5_processor.py",
)

def test_p3_uses_frozen_p1_and_static_p2_fixtures() -> None:
    freeze = json.loads((ROOT / "contracts/foundation/v5-foundation.json").read_text())
    subprocess.run(["git", "merge-base", "--is-ancestor", freeze["foundation_commit"], "HEAD"],
                   cwd=ROOT, check=True)
    p2 = json.loads((ROOT / "tests/fixtures/top_down_v5/p2/manifest.json").read_text())
    assert p2["generated_by_plan"] == "P2"
    assert "action_plans" in ExecutionPlanSnapshot.model_fields
    assert "workflow_revision_ref" in WorkflowBuildCandidate.model_fields

def test_p3_has_no_p2_implementation_or_p4_runtime_imports() -> None:
    forbidden = ("algorithm_core", "workflow_core.v5", "algorithm_api.v5",
                 "runtime_api", "algorithm_runtime_engine", "human_tasks")
    imported = []
    for path in P3_SOURCE:
        tree = ast.parse(path.read_text())
        imported.extend(node.module or "" for node in ast.walk(tree)
                        if isinstance(node, ast.ImportFrom))
    assert not [name for name in imported if name.startswith(forbidden)]
```

- [ ] **Step 2: Run it to verify failure before P3 source exists**

Run: `uv run pytest backend/tests/unit/test_v5_p3_foundation_guard.py -q`

Expected: FAIL with `FileNotFoundError` for a P3 source file. A missing accepted P1 artifact triggers the Foundation defect stop path. A missing P2 manifest means P2's static fixture deliverable is not ready; stop P3 fixture/input work and wait for P2 rather than reporting a Foundation defect.

- [ ] **Step 3: Create source module scaffolds with imports only**

Create the three P3 source files with `from __future__ import annotations`; do not add runtime or P2 implementation imports.

- [ ] **Step 4: Run the Foundation test and prohibited-path diff**

Run: `uv run pytest backend/tests/unit/test_v5_p3_foundation_guard.py -q`

Expected: PASS with 2 tests.

Run: `git diff --name-only "$(jq -r .foundation_commit contracts/foundation/v5-foundation.json)"...HEAD -- contracts backend/migrations algorithm/migrations backend/packages/agent_sdk/src/agent_sdk/db/v5_models.py algorithm/services/algorithm_api/src/algorithm_api/v5_models.py frontend/console/src/generated`

Expected: no output.

- [ ] **Step 5: Commit the P3 branch gates**

```bash
git add backend/tests/unit/test_v5_p3_foundation_guard.py backend/services/control_api/src/control_api/v5_human_build.py backend/services/control_api/src/control_api/v5_release_compiler.py backend/workers/agent_compiler/src/agent_compiler/v5_processor.py
git commit -m "test(v5): guard human release compiler foundation"
```

### Task 2: Build Default Human-first Candidates from Static Workflow Revisions

**Files:**
- Modify: `backend/services/control_api/src/control_api/v5_human_build.py`
- Create: `backend/tests/unit/test_v5_human_build.py`

**Interfaces:**
- Consumes: confirmed `WorkflowRevision` plus `CreateHumanFirstBuildCandidateRequest` carrying source ID/hash and default eligible roles.
- Produces: `HumanFirstBuildService.create_candidate(revision, request) -> WorkflowBuildCandidate` with `workflow_revision_ref`, one `ActionBuildCandidate` per ordinary Action, Action-scoped `human_provider_templates`, `human_gate_ids`, and `status=VALIDATED`.

- [ ] **Step 1: Write failing ordinary-Action and gate-exclusion tests**

```python
def test_candidate_defaults_every_action_to_human_primary() -> None:
    candidate = HumanFirstBuildService().create_candidate(
        multi_action_revision(), request_for(multi_action_revision())
    )
    assert [item.action_id for item in candidate.actions] == [
        "collect_sources", "synthesize_findings", "default_action"
    ]
    assert {item.binding_proposal.strategy for item in candidate.actions} == {
        "HUMAN_PRIMARY"
    }
    assert len(candidate.human_provider_templates) == 3

def test_human_gate_never_receives_template_or_binding() -> None:
    candidate = HumanFirstBuildService().create_candidate(
        human_gate_revision(), request_for(human_gate_revision())
    )
    assert candidate.human_gate_ids == ["gate_approve_release"]
    assert "gate_approve_release" not in {item.action_id for item in candidate.actions}
```

- [ ] **Step 2: Run tests to verify the missing service failure**

Run: `uv run pytest backend/tests/unit/test_v5_human_build.py::test_candidate_defaults_every_action_to_human_primary backend/tests/unit/test_v5_human_build.py::test_human_gate_never_receives_template_or_binding -q`

Expected: FAIL with `ImportError: cannot import name 'HumanFirstBuildService'`.

- [ ] **Step 3: Implement deterministic Action-scoped defaults**

```python
class HumanFirstBuildService:
    def create_candidate(self, revision: WorkflowRevision,
                         request: CreateHumanFirstBuildCandidateRequest) -> WorkflowBuildCandidate:
        _validate_revision_identity(revision, request.workflow_revision_id,
                                    request.workflow_revision_hash)
        templates = [
            self._template(stage, action, request.default_eligible_roles)
            for stage, action in _ordinary_actions(revision)
        ]
        proposals = [_with_resource_hash(ExecutionBindingProposal(
            id=f"binding_{stage.id}_{action.id}_human_primary",
            version=1, action_id=action.id,
            action_contract_ref=_resource_ref(action.contract), strategy="HUMAN_PRIMARY",
            human_template_ref=_resource_ref(template), capability_binding_refs=[],
            fallback_order=[0], content_sha256="0" * 64, status="VALIDATED",
        )) for (stage, action), template in zip(
            _ordinary_actions(revision), templates, strict=True
        )]
        return _with_content_hash(WorkflowBuildCandidate(
            id=content_addressed_uuid("build-candidate", revision.id, 1), version=1,
            workflow_revision_ref=ResourceRefV5(
                id=revision.id, version=revision.revision,
                content_sha256=revision.content_hash,
            ), status="VALIDATED",
            actions=[
                ActionBuildCandidate.from_human_primary(stage.id, action, proposal, template)
                for (stage, action), proposal, template in zip(
                    _ordinary_actions(revision), proposals, templates, strict=True
                )
            ], human_provider_templates=templates,
            human_gate_ids=sorted(_human_gate_ids(revision.graph)), content_hash="0" * 64,
        ))
```

`_template` must set `assignment_policy="SHARED_TASK_POOL"`, task instructions from the Action objective, eligible roles from `request.default_eligible_roles`, output UI schema derived only from `ActionContract.standard_output_schema`, concrete SLA/escalation/revision/rejection/notification defaults, and the exact `action_contract_ref`. It must not copy `input_schema`, `standard_output_schema`, or `acceptance` into the template. `_with_resource_hash` and `_with_content_hash` use P1's `resource_content_sha256`; they are not a second canonicalization algorithm.

- [ ] **Step 4: Add identity/hash, one-template-per-Action, deterministic order, and no-duplicate-contract tests**

Run: `uv run pytest backend/tests/unit/test_v5_human_build.py -q`

Expected: PASS with 7 tests. A non-confirmed source revision returns frozen error `INVALID_STATE_TRANSITION`; resource hash mismatch returns `CONTENT_HASH_MISMATCH`.

- [ ] **Step 5: Commit Human-first candidate construction**

```bash
git add backend/services/control_api/src/control_api/v5_human_build.py backend/tests/unit/test_v5_human_build.py
git commit -m "feat(v5): build human first workflow candidates"
```

### Task 3: Produce Candidate Review and Hash-bound Confirmation

**Files:**
- Modify: `backend/services/control_api/src/control_api/v5_human_build.py`
- Modify: `backend/tests/unit/test_v5_human_build.py`

**Interfaces:**
- Consumes: proposed `WorkflowBuildCandidate` and frozen `ConfirmWorkflowBuildCandidateRequest`.
- Produces: `review(candidate) -> WorkflowBuildReview` and `confirm(candidate, request, actor_id, confirmed_at) -> WorkflowBuildCandidate`.

- [ ] **Step 1: Write failing review and confirmation tests**

```python
def test_review_lists_action_coverage_and_gate_exclusion() -> None:
    review = service.review(service.create_candidate(human_gate_revision(), gate_request()))
    assert [item.action_id for item in review.actions] == ["default_action", "default_action"]
    assert review.human_gate_ids == ["gate_approve_release"]
    assert review.execution_coverage == "HUMAN_ONLY"
    assert review.blocking_errors == []

def test_confirmation_requires_candidate_and_source_hashes() -> None:
    candidate = service.create_candidate(single_action_revision(), single_request())
    confirmed = service.confirm(candidate, ConfirmWorkflowBuildCandidateRequest(
        candidate_id=candidate.id, candidate_content_hash=candidate.content_hash,
        workflow_revision_id=UUID(candidate.workflow_revision_ref.id),
        workflow_revision_hash=candidate.workflow_revision_ref.content_sha256,
    ), actor_id="builder-1", confirmed_at=NOW)
    assert confirmed.status == "CONFIRMED"
    assert confirmed.confirmed_by == "builder-1"
```

- [ ] **Step 2: Run tests to verify methods are missing**

Run: `uv run pytest backend/tests/unit/test_v5_human_build.py -k 'review or confirmation' -q`

Expected: FAIL with `AttributeError` for `review` and `confirm`.

- [ ] **Step 3: Implement stable review and confirmation**

```python
def confirm(self, candidate: WorkflowBuildCandidate,
            request: ConfirmWorkflowBuildCandidateRequest, *, actor_id: str,
            confirmed_at: datetime) -> WorkflowBuildCandidate:
    if candidate.status != "VALIDATED":
        raise BuildConflict("INVALID_STATE_TRANSITION")
    if request.candidate_id != candidate.id or \
       request.candidate_content_hash != candidate.content_hash or \
       str(request.workflow_revision_id) != candidate.workflow_revision_ref.id or \
       request.workflow_revision_hash != candidate.workflow_revision_ref.content_sha256:
        raise BuildConflict("CONTENT_HASH_MISMATCH")
    if resource_content_sha256(candidate) != candidate.content_hash:
        raise BuildConflict("CONTENT_HASH_MISMATCH")
    return candidate.model_copy(update={"status": "CONFIRMED", "confirmed_by": actor_id,
                                        "confirmed_at": confirmed_at})
```

Review rows are sorted by `(stage_id, action_id)`. They show template, strategy, eligible roles, dispatcher policy, and source hashes, but never include a Catalog list. Confirmation metadata is outside candidate content hashing per P1's frozen method.

- [ ] **Step 4: Verify each ID/hash mismatch and repeated confirmation fails without mutation**

Run: `uv run pytest backend/tests/unit/test_v5_human_build.py -q`

Expected: PASS with 12 tests.

- [ ] **Step 5: Commit review and confirmation**

```bash
git add backend/services/control_api/src/control_api/v5_human_build.py backend/tests/unit/test_v5_human_build.py
git commit -m "feat(v5): review and confirm build candidates"
```

### Task 4: Validate Compile Inputs and Full-Human Release Eligibility

**Files:**
- Modify: `backend/services/control_api/src/control_api/v5_release_compiler.py`
- Create: `backend/tests/unit/test_v5_release_compiler.py`

**Interfaces:**
- Consumes: exact Workflow Revision ID/hash, exact confirmed Build Candidate ID/hash.
- Produces: `validate_compile_inputs(revision, candidate, request) -> None` and `validate_human_first_coverage(revision, candidate) -> None`.

- [ ] **Step 1: Write failing source identity and coverage tests**

```python
@pytest.mark.parametrize("field", [
    "workflow_revision_id", "workflow_revision_hash",
    "build_candidate_id", "build_candidate_hash",
])
def test_compile_rejects_each_stale_source_field(field: str) -> None:
    request = publish_request().model_copy(update={field: "0" * 64 if field.endswith("hash") else "wrong"})
    with pytest.raises(CompileRejected, match="CONTENT_HASH_MISMATCH"):
        validate_compile_inputs(workflow_revision(), confirmed_candidate(), request)

def test_human_gate_is_not_counted_as_uncovered_action() -> None:
    validate_human_first_coverage(human_gate_revision(), human_gate_candidate())
```

- [ ] **Step 2: Run tests to verify functions are missing**

Run: `uv run pytest backend/tests/unit/test_v5_release_compiler.py -k 'stale_source or gate_is_not_counted' -q`

Expected: FAIL with `ImportError` for `validate_compile_inputs`.

- [ ] **Step 3: Implement strict source and human-only validation**

```python
def validate_compile_inputs(revision: WorkflowRevision, candidate: WorkflowBuildCandidate,
                            request: PublishWorkflowReleaseRequest) -> None:
    actual = (revision.id, revision.content_hash, candidate.id, candidate.content_hash)
    expected = (request.workflow_revision_id, request.workflow_revision_hash,
                request.build_candidate_id, request.build_candidate_hash)
    if actual != expected:
        raise CompileRejected("CONTENT_HASH_MISMATCH")
    if revision.status != "CONFIRMED":
        raise CompileRejected("INVALID_STATE_TRANSITION")
    if candidate.status != "CONFIRMED":
        raise CompileRejected("BUILD_CANDIDATE_NOT_CONFIRMED")
    if resource_content_sha256(revision.graph) != revision.content_hash:
        raise CompileRejected("CONTENT_HASH_MISMATCH")
    if candidate.workflow_revision_ref.id != str(revision.id) or \
       candidate.workflow_revision_ref.content_sha256 != revision.content_hash:
        raise CompileRejected("CONTENT_HASH_MISMATCH")
```

Coverage validation builds an exact set of ordinary `(stage_id, action_id)` pairs and requires one binding/template pair for each, no extras, `HUMAN_PRIMARY`, empty automated candidates, valid contract/template hashes, and no gate IDs.

- [ ] **Step 4: Add missing/duplicate/extra binding, wrong strategy, copied contract, and open-Catalog tests**

Run: `uv run pytest backend/tests/unit/test_v5_release_compiler.py -q`

Expected: PASS with 10 tests; candidate serialization contains none of `catalog`, `capabilities`, `providers`, or `executor_candidates`.

- [ ] **Step 5: Commit compiler validation**

```bash
git add backend/services/control_api/src/control_api/v5_release_compiler.py backend/tests/unit/test_v5_release_compiler.py
git commit -m "feat(v5): validate human first compile inputs"
```

### Task 5: Compile an Action-level Immutable Snapshot

**Files:**
- Modify: `backend/services/control_api/src/control_api/v5_release_compiler.py`
- Modify: `backend/tests/unit/test_v5_release_compiler.py`

**Interfaces:**
- Consumes: validated Workflow Revision and confirmed Build Candidate.
- Produces: `compile_execution_snapshot(revision, candidate, compiler_version) -> ExecutionPlanSnapshot`.

- [ ] **Step 1: Write the failing Action Snapshot test**

```python
def test_snapshot_locks_one_human_execution_plan_per_action() -> None:
    snapshot = compile_execution_snapshot(
        multi_action_revision(), multi_action_candidate(), compiler_version="5.0.0"
    )
    assert [(item.stage_id, item.action_id) for item in snapshot.action_plans] == [
        ("stage_research", "collect_sources"),
        ("stage_research", "synthesize_findings"),
        ("stage_review", "default_action"),
    ]
    first = snapshot.action_plans[0]
    assert first.strategy == "HUMAN_PRIMARY"
    assert first.candidates[0].provider_ref.id == "human.template.collect_sources"
    assert first.candidates[0].executor_ref.id == "human.task-center"
    assert first.action_contract_ref.content_sha256 == collect_sources_action().contract.content_sha256
    assert snapshot.content_sha256 == resource_content_sha256(snapshot)
```

- [ ] **Step 2: Run the test to verify compiler function absence**

Run: `uv run pytest backend/tests/unit/test_v5_release_compiler.py::test_snapshot_locks_one_human_execution_plan_per_action -q`

Expected: FAIL with `ImportError` for `compile_execution_snapshot`.

- [ ] **Step 3: Implement Action-level locking**

```python
def compile_execution_snapshot(revision: WorkflowRevision,
                               candidate: WorkflowBuildCandidate, *,
                               compiler_version: str) -> ExecutionPlanSnapshot:
    action_plans: list[ActionExecutionPlan] = []
    for stage, action in _ordinary_actions(revision):
        action_candidate = candidate.action_for(stage.id, action.id)
        binding = confirm_binding(action_candidate.binding_proposal)
        template = candidate.template_for(binding.human_template_ref)
        action_plans.append(ActionExecutionPlan(
            stage_id=stage.id, action_id=action.id,
            action_contract_ref=_resource_ref(action.contract),
            execution_binding_ref=_resource_ref(binding),
            strategy="HUMAN_PRIMARY",
            candidates=[LockedProviderCandidate(
                ordinal=0, provider_ref=_resource_ref(template),
                executor_ref=FOUNDATION_HUMAN_TASK_CENTER_EXECUTOR_REF,
                governance_policy_ref=FOUNDATION_HUMAN_GOVERNANCE_POLICY_REF,
                timeout_seconds=template.sla_seconds, max_attempts=1,
            )], human_template_ref=_resource_ref(template), fallback_order=[0],
            action_validator_refs=[criterion.validator_ref for criterion in action.contract.acceptance],
            stage_validator_refs=[criterion.validator_ref for criterion in stage.acceptance],
        ))
    return _with_resource_hash(ExecutionPlanSnapshot(
        id=content_addressed_id("snapshot", revision.content_hash, candidate.content_hash),
        version=1, workflow_revision_ref=_revision_ref(revision),
        build_candidate_ref=_resource_ref(candidate),
        workflow_topology=compile_topology(revision.graph), action_plans=action_plans,
        human_tasks=compile_human_task_descriptors(revision.graph, action_plans),
        workflow_validator_refs=workflow_validator_refs(revision.graph),
        compiler_version=compiler_version, created_at=FIXED_COMPILE_INSTANT,
        content_sha256="0" * 64,
    ))
```

Load the accepted executor and governance policy `ResourceRefV5` values from `contracts/fixtures/v5/foundation/execution-plan-snapshot.v5.json`, not local hash constants. Preserve Human Gates in `workflow_topology.human_gates` and `human_tasks` as `GATE_DECISION`, but never create an `ActionExecutionPlan` for a gate. Sort Action plans by `(stage order, action topological order, action_id)`.

- [ ] **Step 4: Test hash tampering, gate topology, validators, no Catalog, and deterministic repetition**

Run: `uv run pytest backend/tests/unit/test_v5_release_compiler.py -q`

Expected: PASS with 16 tests; compiling the same inputs twice yields equal Snapshot content and content hash.

- [ ] **Step 5: Commit Action Snapshot compilation**

```bash
git add backend/services/control_api/src/control_api/v5_release_compiler.py backend/tests/unit/test_v5_release_compiler.py
git commit -m "feat(v5): compile action execution snapshots"
```

### Task 6: Build a Deterministic Workflow Release Package

**Files:**
- Modify: `backend/services/control_api/src/control_api/v5_release_compiler.py`
- Modify: `backend/tests/unit/test_v5_release_compiler.py`

**Interfaces:**
- Consumes: validated Revision, confirmed Candidate, compiled Snapshot, requested semantic version, compiler version.
- Produces: `build_v5_release_package(...) -> WorkflowReleasePackageV5` containing frozen `WorkflowReleaseV5`, bytes, hashes, and Snapshot.

- [ ] **Step 1: Write the failing deterministic package test**

```python
def test_release_package_is_byte_deterministic_and_complete() -> None:
    first = build_v5_release_package(INPUTS)
    second = build_v5_release_package(INPUTS)
    assert first.content == second.content
    assert first.package_sha256 == second.package_sha256
    with ZipFile(BytesIO(first.content)) as archive:
        assert archive.namelist() == [
            "build/candidate.json",
            "release/manifest.json",
            "snapshot/execution-plan.json",
            "workflow/revision.json",
        ]
        assert all(info.date_time == (1980, 1, 1, 0, 0, 0) for info in archive.infolist())
        assert all(info.external_attr == 0o644 << 16 for info in archive.infolist())
```

- [ ] **Step 2: Run it to verify package builder absence**

Run: `uv run pytest backend/tests/unit/test_v5_release_compiler.py::test_release_package_is_byte_deterministic_and_complete -q`

Expected: FAIL with `ImportError` for `build_v5_release_package`.

- [ ] **Step 3: Implement canonical manifest and ZIP writing**

```python
@dataclass(frozen=True)
class WorkflowReleasePackageV5:
    release: WorkflowReleaseV5
    snapshot: ExecutionPlanSnapshot
    content: bytes
    package_sha256: str

def _write_json(archive: ZipFile, name: str, value: BaseModel) -> None:
    info = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    archive.writestr(info, canonical_json(value).encode("utf-8"))
```

Build the manifest from schema version, requested version, compiler version, all four source IDs/hashes, Snapshot ID/hash, and execution coverage `HUMAN_ONLY`. Create deterministic IDs with P1's frozen content-addressed ID helper; do not call `uuid4()` or `datetime.now()` inside pure compilation. Write entries in the exact order asserted above.

- [ ] **Step 4: Verify package hash changes for each source hash/version and no nondeterministic metadata exists**

Run: `uv run pytest backend/tests/unit/test_v5_release_compiler.py -q`

Expected: PASS with 21 tests.

- [ ] **Step 5: Commit deterministic packaging**

```bash
git add backend/services/control_api/src/control_api/v5_release_compiler.py backend/tests/unit/test_v5_release_compiler.py
git commit -m "feat(v5): package deterministic human releases"
```

### Task 7: Persist Candidates, Compile Jobs, Snapshots, and Releases

**Files:**
- Create: `backend/services/control_api/src/control_api/v5_release_repository.py`
- Create: `backend/tests/integration/test_v5_release_repository.py`

**Interfaces:**
- Consumes: P1 ORM records and pure P3 services.
- Produces: async `V5ReleaseRepository.create_candidate`, `review_candidate`, `confirm_candidate`, `enqueue_compile`, `load_compile_inputs`, and `persist_release`.

- [ ] **Step 1: Write failing transactional and idempotency tests**

```python
@pytest.mark.asyncio
async def test_confirm_and_enqueue_are_hash_bound_and_idempotent(db) -> None:
    repo = V5ReleaseRepository(db.session)
    candidate = await repo.create_candidate(REVISION, CREATE_REQUEST, actor_id="builder-1")
    confirmed = await repo.confirm_candidate(CONFIRM_REQUEST, actor_id="builder-1")
    first = await repo.enqueue_compile(PUBLISH_REQUEST, actor_id="publisher-1")
    second = await repo.enqueue_compile(PUBLISH_REQUEST, actor_id="publisher-1")
    assert confirmed.status == "CONFIRMED"
    assert first.id == second.id
    assert first.idempotency_key == content_sha256({
        "revision": REVISION.content_hash,
        "candidate": confirmed.content_hash,
        "version": PUBLISH_REQUEST.requested_version,
        "idempotency_key": PUBLISH_REQUEST.idempotency_key,
    })
```

- [ ] **Step 2: Run integration tests to verify repository absence**

Run: `uv run pytest backend/tests/integration/test_v5_release_repository.py -q`

Expected: FAIL with `ModuleNotFoundError: control_api.v5_release_repository`.

- [ ] **Step 3: Implement row locking and immutable persistence**

```python
async def persist_release(self, job: WorkflowCompileJobRecord, *,
                          package: WorkflowReleasePackageV5,
                          object_key: str, published_at: datetime) -> WorkflowReleaseV5:
    locked = await self.session.scalar(
        select(WorkflowCompileJobRecord)
        .where(WorkflowCompileJobRecord.id == job.id).with_for_update()
    )
    if locked is None or locked.claimed_by is None:
        raise LookupError("compile job lease was lost")
    self.session.add(ExecutionPlanSnapshotRecord.from_contract(package.snapshot))
    self.session.add(WorkflowReleaseV5Record.from_package(
        package, object_key=object_key, published_by=locked.requested_by,
        published_at=published_at,
    ))
    locked.status = "SUCCEEDED"
    locked.result_release_id = UUID(package.release.id)
    await self.session.flush()
    return package.release
```

Candidate confirmation locks the candidate row and source revision row, persists each confirmed `ExecutionBinding` through `ExecutionBindingRecord`, and preserves proposal/template rows. Compile enqueue revalidates all IDs/hashes. Persistence inserts immutable Snapshot and Release rows in the same transaction and never updates their content. A duplicate same-hash release returns the existing row; same version with different hash returns `IDEMPOTENCY_CONFLICT`.

- [ ] **Step 4: Verify stale source, concurrent confirmation, immutable rows, duplicate version, and rollback**

Run: `uv run pytest backend/tests/integration/test_v5_release_repository.py -q`

Expected: PASS with 8 tests; rollback leaves no Snapshot/Release and the job remains retryable.

- [ ] **Step 5: Commit the Control repository**

```bash
git add backend/services/control_api/src/control_api/v5_release_repository.py backend/tests/integration/test_v5_release_repository.py
git commit -m "feat(v5): persist human release lifecycle"
```

### Task 8: Expose Build Review, Confirmation, Compile, and Release APIs

**Files:**
- Create: `backend/services/control_api/src/control_api/v5_releases.py`
- Modify: `backend/services/control_api/src/control_api/main.py`
- Create: `backend/tests/unit/test_v5_release_api.py`

**Interfaces:**
- Consumes: P1 public request/response/error contracts, existing identity dependencies, and `V5ReleaseRepository`.
- Produces: public `/api/v5` Human-first build and release endpoints.

- [ ] **Step 1: Write failing route tests**

Implement P1's accepted Control route skeletons exactly:

```text
POST /api/v5/workflow-build-candidates
POST /api/v5/workflow-build-candidates/{candidate_id}/confirm
POST /api/v5/workflow-releases
```

The build-candidate route consumes/returns `WorkflowBuildCandidate`, confirmation uses P1's accepted confirmation contract/response, and release publication consumes/returns `WorkflowReleaseV5`. Candidate review and compile-job polling remain repository/service operations unless P1's accepted OpenAPI adds those paths; do not add unaccepted public routes in P3.

```python
@pytest.mark.asyncio
async def test_release_endpoint_returns_all_locked_source_hashes(client) -> None:
    response = await client.post(
        "/api/v5/workflow-releases",
        headers=user_headers("publisher-1"), json=RELEASE.model_dump(mode="json"),
    )
    assert response.status_code == 201
    assert response.json()["build_candidate_ref"]["content_sha256"] == BUILD_HASH
    assert response.json()["workflow_revision_ref"]["content_sha256"] == REVISION_HASH
```

- [ ] **Step 2: Run route tests to verify 404 before router registration**

Run: `uv run pytest backend/tests/unit/test_v5_release_api.py -q`

Expected: FAIL because tested V5 endpoints return HTTP 404.

- [ ] **Step 3: Implement the router with frozen responses and errors**

```python
router = APIRouter(prefix="/api/v5", tags=["v5-workflow-releases"])

@router.post("/workflow-releases", response_model=WorkflowReleaseV5, status_code=201)
async def publish_release(body: WorkflowReleaseV5,
                          identity: UserIdentity = Depends(require_identity),
                          repository: V5ReleaseRepository = Depends(repository_dependency)):
    return await repository.publish(body, actor_id=identity.subject)
```

Require workspace scoping on every read/write. Map validation to 422, hash/status/version conflicts to 409, missing objects to 404, and permission failure to 403 using only P1's frozen error envelope/codes.

- [ ] **Step 4: Run API and Foundation isolation tests**

Run: `uv run pytest backend/tests/unit/test_v5_release_api.py backend/tests/unit/test_v5_p3_foundation_guard.py -q`

Expected: PASS; no exported OpenAPI file changes.

- [ ] **Step 5: Commit the public API seam**

```bash
git add backend/services/control_api/src/control_api/v5_releases.py backend/services/control_api/src/control_api/main.py backend/tests/unit/test_v5_release_api.py
git commit -m "feat(v5): expose human release API"
```

### Task 9: Process V5 Compile Jobs Durably

**Files:**
- Modify: `backend/workers/agent_compiler/src/agent_compiler/v5_processor.py`
- Modify: `backend/workers/agent_compiler/src/agent_compiler/queue.py`
- Modify: `backend/workers/agent_compiler/src/agent_compiler/main.py`
- Create: `backend/tests/unit/test_v5_compiler_worker.py`

**Interfaces:**
- Consumes: leased `WorkflowCompileJobRecord`, repository-loaded exact Revision/Candidate, object store.
- Produces: uploaded deterministic ZIP, persisted immutable Snapshot/Release, and terminal job state.

- [ ] **Step 1: Write failing worker success and cleanup tests**

```python
@pytest.mark.asyncio
async def test_v5_worker_compiles_uploads_and_persists(monkeypatch) -> None:
    processor = V5WorkflowCompileProcessor(database, object_store)
    release_id = await processor.process(V5_JOB)
    assert release_id == RELEASE_ID
    assert object_store.uploads[0].key == (
        f"workflow-releases/{WORKSPACE_ID}/{WORKFLOW_ID}/1.0.0/{RELEASE_ID}.zip"
    )
    assert persisted_job.status == "SUCCEEDED"
    assert persisted_snapshot.content_hash == SNAPSHOT_HASH

@pytest.mark.asyncio
async def test_v5_worker_deletes_upload_when_database_persistence_fails() -> None:
    repository.persist_release.side_effect = RuntimeError("database unavailable")
    with pytest.raises(RuntimeError, match="database unavailable"):
        await processor.process(V5_JOB)
    assert object_store.deleted == [EXPECTED_OBJECT_KEY]
```

- [ ] **Step 2: Run tests to verify processor absence**

Run: `uv run pytest backend/tests/unit/test_v5_compiler_worker.py -q`

Expected: FAIL with `ImportError: cannot import name 'V5WorkflowCompileProcessor'`.

- [ ] **Step 3: Implement load-validate-compile-upload-persist flow**

```python
class V5WorkflowCompileProcessor:
    async def process(self, job: WorkflowCompileJobRecord) -> UUID:
        revision, candidate = await self.repository.load_compile_inputs(job)
        request = PublishWorkflowReleaseRequest(
            workflow_revision_id=job.workflow_revision_id,
            workflow_revision_hash=job.workflow_revision_hash,
            build_candidate_id=job.build_candidate_id,
            build_candidate_hash=job.build_candidate_hash,
            requested_version=job.requested_version,
            idempotency_key=job.idempotency_key,
        )
        validate_compile_inputs(revision, candidate, request)
        validate_human_first_coverage(revision, candidate)
        snapshot = compile_execution_snapshot(
            revision, candidate, compiler_version=job.compiler_version
        )
        package = build_v5_release_package(
            revision=revision, candidate=candidate, snapshot=snapshot,
            version=job.requested_version, compiler_version=job.compiler_version,
        )
        key = _object_key(job, package.release.id)
        await asyncio.to_thread(self.object_store.upload, key, BytesIO(package.content),
                                content_type="application/zip")
        try:
            await self.repository.persist_release(
                job, package=package, object_key=key, published_at=datetime.now(UTC)
            )
        except Exception:
            await asyncio.to_thread(self.object_store.delete, key)
            raise
        return UUID(package.release.id)
```

Use current lease/backoff behavior. Add a typed queue claim method for P1's V5 job table; do not overload an existing ORM row discriminator. `main.py` polls both queues fairly and dispatches by record type. Compilation itself has no Runtime API/worker dependency.

- [ ] **Step 4: Test stale input, retry/backoff, lost lease, upload failure, and runtime-package absence**

The absence test removes `runtime_api` and `algorithm_runtime_engine` from `sys.modules`, blocks those imports, then compiles successfully.

Run: `uv run pytest backend/tests/unit/test_v5_compiler_worker.py -q`

Expected: PASS with 7 tests.

- [ ] **Step 5: Commit worker orchestration**

```bash
git add backend/workers/agent_compiler/src/agent_compiler/v5_processor.py backend/workers/agent_compiler/src/agent_compiler/queue.py backend/workers/agent_compiler/src/agent_compiler/main.py backend/tests/unit/test_v5_compiler_worker.py
git commit -m "feat(v5): process human workflow compile jobs"
```

### Task 10: Publish Static P3 Candidate, Snapshot, and Release Fixtures

**Files:**
- Create: `tests/fixtures/top_down_v5/p3/single-action-human-build-candidate.v5.json`
- Create: `tests/fixtures/top_down_v5/p3/multi-action-human-build-candidate.v5.json`
- Create: `tests/fixtures/top_down_v5/p3/human-gate-build-candidate.v5.json`
- Create: `tests/fixtures/top_down_v5/p3/multi-action-human-snapshot.v5.json`
- Create: `tests/fixtures/top_down_v5/p3/multi-action-human-release.v5.json`
- Create: `tests/fixtures/top_down_v5/p3/manifest.json`
- Create: `backend/tests/unit/test_v5_p3_fixtures.py`

**Interfaces:**
- Consumes: three valid P2 Workflow fixtures and P1 fixture/hash format.
- Produces: static P3/P4/P6/P7 seam with source lineage; P4 primarily consumes `multi-action-human-snapshot.v5.json`.

- [ ] **Step 1: Write the failing input/output manifest test**

```python
OUTPUTS = {
    "single-action-human-build-candidate.v5.json",
    "multi-action-human-build-candidate.v5.json",
    "human-gate-build-candidate.v5.json",
    "multi-action-human-snapshot.v5.json",
    "multi-action-human-release.v5.json",
}

def test_p3_manifest_has_exact_outputs_and_p2_lineage() -> None:
    manifest = json.loads((P3 / "manifest.json").read_text())
    assert {entry["path"] for entry in manifest["files"]} == OUTPUTS
    assert manifest["generated_by_plan"] == "P3"
    assert manifest["source_manifests"] == [{
        "generated_by_plan": "P2",
        "content_sha256": content_sha256(json.loads((P2 / "manifest.json").read_text())),
    }]
    assert manifest["foundation_commit"] == FOUNDATION_COMMIT
    for entry in manifest["files"]:
        payload = json.loads((P3 / entry["path"]).read_text())
        assert entry["schema_id"] == payload["schema_version"]
        assert entry["content_sha256"] == content_sha256(payload)
```

- [ ] **Step 2: Run to verify missing P3 fixtures fail**

Run: `uv run pytest backend/tests/unit/test_v5_p3_fixtures.py -q`

Expected: FAIL with `FileNotFoundError` for `tests/fixtures/top_down_v5/p3/manifest.json`.

- [ ] **Step 3: Generate concrete fixtures through pure P3 services**

Run: `uv run python -m control_api.v5_release_compiler build-fixtures --foundation contracts/foundation/v5-foundation.json --foundation-fixtures contracts/fixtures/v5/foundation-manifest.json --p2-manifest tests/fixtures/top_down_v5/p2/manifest.json --output-dir tests/fixtures/top_down_v5/p3`

Expected: exit 0 and exactly five JSON payloads plus `manifest.json`, all under `tests/fixtures/top_down_v5/p3`.

The generator must:

```text
single-action P2 revision -> confirmed single-action Human-first candidate
multi-action P2 revision  -> confirmed multi-action Human-first candidate
human-gate P2 revision    -> confirmed candidate excluding gate binding/template
multi-action candidate    -> Action-level Human-only Snapshot
multi-action Snapshot     -> immutable Release metadata (package bytes are not a fixture)
```

Use fixed actors and `2026-08-12T00:00:00Z` only in audit fields excluded from content hashes. All content IDs are P1 content-addressed IDs. Do not consume `invalid-dataflow-workflow.v5.json` except to assert compilation rejects it before candidate creation.

- [ ] **Step 4: Validate fixture contracts, hashes, lineage, gate exclusion, and P4 independence**

```python
def test_snapshot_fixture_is_action_level_and_runtime_independent() -> None:
    snapshot = ExecutionPlanSnapshot.model_validate_json((P3 / "multi-action-human-snapshot.v5.json").read_text())
    assert len(snapshot.action_plans) == 3
    assert {item.strategy for item in snapshot.action_plans} == {"HUMAN_PRIMARY"}
    assert all(item.human_template_ref is not None for item in snapshot.action_plans)
    assert "catalog" not in canonical_json(snapshot).casefold()
```

Run: `uv run pytest backend/tests/unit/test_v5_p3_fixtures.py -q`

Expected: PASS with 4 tests.

- [ ] **Step 5: Commit static cross-plan outputs**

```bash
git add tests/fixtures/top_down_v5/p3 backend/tests/unit/test_v5_p3_fixtures.py
git commit -m "test(v5): publish human release fixtures"
```

### Task 11: Run Focused P3 Acceptance and Verify Frozen Files Are Untouched

**Files:**
- Modify only if a P3-owned source/test/fixture needs correction discovered by verification.

**Interfaces:**
- Consumes: all P3 deliverables and static P2 inputs.
- Produces: evidence that P3 works without P2 implementation, P4 runtime, contract generation, ORM edits, or migrations.

- [ ] **Step 1: Run all focused P3 tests**

Run: `uv run pytest backend/tests/unit/test_v5_p3_foundation_guard.py backend/tests/unit/test_v5_human_build.py backend/tests/unit/test_v5_release_compiler.py backend/tests/integration/test_v5_release_repository.py backend/tests/unit/test_v5_release_api.py backend/tests/unit/test_v5_compiler_worker.py backend/tests/unit/test_v5_p3_fixtures.py -q`

Expected: PASS with no skipped or xfailed tests.

- [ ] **Step 2: Run focused lint and strict typing**

Run: `uv run ruff check backend/services/control_api/src/control_api/v5_*.py backend/workers/agent_compiler/src/agent_compiler backend/tests/unit/test_v5_*.py backend/tests/integration/test_v5_release_repository.py`

Expected: `All checks passed!`

Run: `uv run mypy -p control_api -p agent_compiler`

Expected: `Success: no issues found`.

- [ ] **Step 3: Prove P3/P4 independence with import blocking**

Run: `uv run pytest backend/tests/unit/test_v5_release_compiler.py backend/tests/unit/test_v5_compiler_worker.py -q --import-mode=importlib`

Expected: PASS; tests' import blocker confirms neither `runtime_api` nor `algorithm_runtime_engine` is imported.

- [ ] **Step 4: Verify generated contracts, migration heads, and prohibited paths**

Run: `uv run python -m backend.scripts.export_contracts --check`

Expected: exit 0 and no generated diff.

Run: `test "$(uv run alembic -c algorithm/alembic.ini heads | grep -c '(head)')" -eq 1 && test "$(uv run alembic -c alembic.ini heads | grep -c '(head)')" -eq 1`

Expected: exit 0.

Run: `git diff --name-only "$(jq -r .foundation_commit contracts/foundation/v5-foundation.json)"...HEAD -- contracts backend/migrations algorithm/migrations backend/packages/agent_sdk/src/agent_sdk/db/v5_models.py algorithm/services/algorithm_api/src/algorithm_api/v5_models.py frontend/console/src/generated`

Expected: no output.

- [ ] **Step 5: Commit final P3-only corrections if required**

```bash
git add backend/services/control_api/src/control_api/v5_*.py backend/services/control_api/src/control_api/main.py backend/workers/agent_compiler/src/agent_compiler backend/tests/unit/test_v5_*.py backend/tests/integration/test_v5_release_repository.py tests/fixtures/top_down_v5/p3
git commit -m "test(v5): verify human release compiler acceptance"
```

## Completion Criteria

- Build Candidate creation consumes exact confirmed Workflow Revision ID/hash from static P2 fixture data and produces deterministic Human-first coverage.
- Every ordinary Action has one Action-scoped `HumanProviderTemplate`, one `HUMAN_PRIMARY` binding, and no automated candidates; templates reference rather than duplicate Action Contracts.
- `HUMAN_GATE` receives no template, binding, provider candidate, or Action Snapshot.
- Candidate review is complete, deterministic, free of Catalog data, and confirmation is bound to Candidate and Workflow IDs/hashes.
- Compilation rejects any stale/tampered Revision, Candidate, Contract, Binding, Template, Snapshot, or request hash.
- Snapshot content is Action-level, immutable, content-addressed, and sufficient for P4 without importing P3.
- Release package bytes and SHA-256 are deterministic across repeated builds and contain only the four declared canonical files.
- Repository, worker, and `/api/v5` lifecycle pass focused unit/integration tests with retry, cleanup, idempotency, immutability, and workspace isolation.
- P3 fixture manifest contains exact Foundation and P2 lineage; P4 can consume the static Snapshot while P3 runs with all P4 runtime imports blocked.
- Frozen contracts, ORM models, migrations, OpenAPI, schemas, and generated TypeScript remain byte-for-byte unchanged.
