# P2 StageFlow Conversation Authoring Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build Stage-first V5 conversation authoring that proposes business topology without consulting the Capability Catalog, refines each Stage into an Action-level `StageFlow`, validates and previews typed patches, and creates a new immutable Workflow Revision only after explicit hash-bound confirmation.

**Architecture:** Keep planning and patch application as pure functions in `algorithm_core` and `workflow_core`; keep persistence and HTTP translation in `algorithm_api`. Consume P1's frozen contracts and Algorithm ORM tables without changing them. Candidate graphs are derived previews, while confirmed revisions are append-only records; P3 consumes only the four canonical P2 fixture revisions and their manifest, never this branch's Python implementation.

**Tech Stack:** Python 3.11-3.12, Pydantic v2 frozen `agent_contracts`, FastAPI, SQLAlchemy 2 async, PostgreSQL JSONB, pytest 8, pytest-asyncio, Ruff, mypy.

## Global Constraints

- Start from the exact P1 Foundation payload commit named by `contracts/foundation/v5-foundation.json`; run `git merge-base --is-ancestor "$(jq -r .foundation_commit contracts/foundation/v5-foundation.json)" HEAD` before any implementation task. Verify the Foundation fixture set separately against `contracts/fixtures/v5/foundation-manifest.json`.
- Treat `contract_schema_hash`, both migration heads, `openapi_schema_hash`, `typescript_generated_types_hash`, and `foundation_fixture_manifest_hash` in the freeze manifest as immutable inputs.
- Import the accepted P1 types `WorkflowGraphV5`, `StageDefinition`, `StageFlowSpec`, `ActionContract`, `WorkflowPatch`, `StageFlowPatch`, `WorkflowCandidateView`, `StageFlowCandidateView`, `WorkflowRevision`, `PatchValidationReport`, and `ConfirmWorkflowCandidateRequest` from `agent_contracts`; do not redefine, subclass, wrap as a public DTO, add fields, or introduce another candidate-view alias.
- Do not modify anything under `contracts/`, `backend/migrations/`, `algorithm/migrations/`, `backend/packages/agent_sdk/src/agent_sdk/db/models.py`, `algorithm/services/algorithm_api/src/algorithm_api/models.py`, or `frontend/console/src/generated/`.
- Do not edit ORM declarations, Alembic revisions, OpenAPI JSON, JSON Schema exports, or generated TypeScript. P1 owns all contract, ORM, migration, and generated files; P7 owns final regeneration.
- The authoring path must not import, query, accept, cache, hash, or log Capability, Provider, Binding, Executor, or Catalog data. Catalog state must have no effect on graph IDs, topology, Action Contracts, candidate hashes, diffs, or revisions.
- A newly proposed Stage contains exactly one Action with `id="default_action"`; later Action refinement occurs only through a `StageFlowPatch` for that Stage.
- `HUMAN_GATE` is explicit Workflow topology. Human execution of ordinary work remains an Action and must never be represented as a gate.
- LLM/model output is untrusted patch input. Both schema and semantic validation must pass before a candidate is shown; neither validation nor candidate creation persists a Workflow Revision.
- Confirmation must bind `candidate_id`, `base_revision`, `base_content_sha256`, `patch_id`, `patch_content_sha256`, and `candidate_content_sha256` from `ConfirmWorkflowCandidateRequest`; the repository re-applies the locked patch and recomputes the candidate before appending a revision. Stale or mismatched input fails without writes.
- Rejection and revision of a candidate preserve the previous patch, validation report, and diff as audit history. They do not mutate a confirmed Workflow Revision.
- The only P2 fixture files are the four Workflow JSON files and `manifest.json` under `tests/fixtures/top_down_v5/p2`. The plan-owned manifest records `schema_version="plan.fixture-manifest.v5"`, `foundation_commit`, `generated_by_plan="P2"`, and sorted `files` entries containing `path`, `schema_id`, and canonical `content_sha256`; it does not use P1's Foundation-only `FixtureManifestV5`.
- Use `agent_contracts.canonical_json` and `agent_contracts.content_sha256` for all hashes. Do not introduce a second canonicalization implementation.
- All task commits shown below are implementation-time commits. Do not commit while authoring or reviewing this plan.
- Non-goals: Build Candidate creation, HumanProvider templates, execution bindings, Snapshot compilation, releases, runtime execution, Capability matching, Provider resolution, and UI work.

## Foundation Defect Stop Path

If an accepted P1 artifact named in `contracts/foundation/v5-foundation.json`, the P1 frozen contract/ORM inventory, or `contracts/fixtures/v5/foundation-manifest.json` is missing or fails its published check:

1. Stop the affected task immediately; keep the branch limited to already passing P2 work.
2. Add no local public type, compatibility field, ORM column, migration, generated file, or alternate hash function.
3. Record a minimal reproducer containing the Foundation manifest hash, import or validation command, accepted interface, and actual error for the P1 maintainer.
4. Resume only after P1 publishes a replacement Foundation payload/attestation and manifests, then rebase the entire P2 branch and rerun Task 1.

This is an exceptional Foundation repair path, not permission to expand P1 contracts from P2.

## Frozen P1 Interfaces Used

The implementation must use these P1-owned interfaces directly:

```python
from agent_contracts import (
    ConfirmWorkflowCandidateRequest,
    PatchValidationReport,
    StageFlowPatch,
    StageFlowCandidateView,
    WorkflowCandidateView,
    WorkflowGraphV5,
    WorkflowPatch,
    WorkflowRevision,
    canonical_json,
    content_sha256,
)
from algorithm_api.v5_models import (
    StageFlowPatchV5Record,
    WorkflowPatchV5Record,
    WorkflowRevisionV5Record,
)
```

Required repository columns are P1-owned and must already exist. `WorkflowRevisionV5Record` uses `(id, workspace_id, workflow_id, revision, status, graph, content_hash, created_from_patch_id, confirmed_by, confirmed_at, created_by, created_at)`. `WorkflowPatchV5Record` uses `(id, workspace_id, workflow_id, base_revision, base_content_hash, status, patch, content_hash, validation_report, candidate, candidate_content_hash, supersedes_patch_id, source/audit timestamps)`. `StageFlowPatchV5Record` uses the same patch fields plus `stage_id`. Map contract `base_content_sha256`/`content_sha256` to ORM `base_content_hash`/`content_hash` explicitly. If an accepted class or column is genuinely missing, use the Foundation defect stop path rather than adapting the schema.

## File Structure

- Create `algorithm/core/src/algorithm_core/v5_authoring.py`: internal business-step intents, deterministic Stage-first graph proposal, and Action Contract refinement.
- Create `algorithm/workflow_core/src/workflow_core/v5_validation.py`: schema/semantic validation orchestration and dataflow checks for Workflow and StageFlow patches.
- Create `algorithm/workflow_core/src/workflow_core/v5_patches.py`: pure patch application, canonical candidate diff, supersession, rejection, and confirmation functions.
- Modify `algorithm/core/src/algorithm_core/__init__.py`: export only `BusinessStepIntent`, `StageFirstAuthoringService`, and `refine_action_contract`.
- Modify `algorithm/workflow_core/src/workflow_core/__init__.py`: export P2 validator and patch service interfaces.
- Create `algorithm/services/algorithm_api/src/algorithm_api/v5_authoring_repository.py`: append-only P1 ORM access and row locking.
- Create `algorithm/services/algorithm_api/src/algorithm_api/v5_authoring.py`: `/internal/v5` FastAPI router and public error mapping.
- Modify `algorithm/services/algorithm_api/src/algorithm_api/main.py`: include the V5 authoring router only.
- Create `algorithm/tests/test_v5_foundation_guard.py`: freeze checks and source-level Catalog isolation guard.
- Create `algorithm/tests/test_v5_stage_first_authoring.py`: default Action, deterministic topology, and refinement tests.
- Create `algorithm/tests/test_v5_patch_validation.py`: schema, graph, StageFlow, dataflow, and gate semantics tests.
- Create `algorithm/tests/test_v5_patch_candidates.py`: patch application, diff, stale/hash conflict, reject/revise, and immutable confirmation tests.
- Create `algorithm/tests/test_v5_authoring_repository.py`: transactional persistence tests against P1 tables.
- Create `algorithm/tests/test_v5_authoring_api.py`: authenticated endpoint and error-contract tests with a fake repository.
- Create `algorithm/tests/test_v5_p2_fixtures.py`: fixture schema/hash/semantic validation and exact manifest coverage.
- Create `tests/fixtures/top_down_v5/p2/single-action-human-workflow.v5.json`: one Stage with `default_action`.
- Create `tests/fixtures/top_down_v5/p2/multi-action-human-workflow.v5.json`: two Stages and three Actions with explicit mappings.
- Create `tests/fixtures/top_down_v5/p2/human-gate-workflow.v5.json`: explicit `HUMAN_GATE` between ordinary Action Stages.
- Create `tests/fixtures/top_down_v5/p2/invalid-dataflow-workflow.v5.json`: schema-valid graph whose required Action input is unavailable.
- Create `tests/fixtures/top_down_v5/p2/manifest.json`: P2 fixture manifest containing exactly the four files above.

---

### Task 1: Verify the Frozen Foundation and Enforce P2 Ownership

**Files:**
- Create: `algorithm/tests/test_v5_foundation_guard.py`

**Interfaces:**
- Consumes: P1 freeze manifest and the exact imports in “Frozen P1 Interfaces Used”.
- Produces: an executable branch gate that prevents accidental Catalog, contract, ORM, migration, or generated-file drift.

- [ ] **Step 1: Write the failing Foundation and source-isolation tests**

```python
from pathlib import Path
import ast
import json
import subprocess

from agent_contracts import WorkflowGraphV5, WorkflowPatch, StageFlowPatch

ROOT = Path(__file__).parents[2]
OWNED = (
    ROOT / "algorithm/core/src/algorithm_core/v5_authoring.py",
    ROOT / "algorithm/workflow_core/src/workflow_core/v5_patches.py",
    ROOT / "algorithm/workflow_core/src/workflow_core/v5_validation.py",
)


def test_p2_runs_on_frozen_foundation() -> None:
    freeze = json.loads((ROOT / "contracts/foundation/v5-foundation.json").read_text())
    subprocess.run(
        ["git", "merge-base", "--is-ancestor", freeze["foundation_commit"], "HEAD"],
        cwd=ROOT,
        check=True,
    )
    assert len(freeze["contract_schema_hash"]) == 64
    assert WorkflowGraphV5.model_fields["schema_version"].default == "workflow.graph.v5"
    assert "base_revision" in WorkflowPatch.model_fields
    assert "stage_id" in StageFlowPatch.model_fields


def test_p2_authoring_has_no_catalog_or_provider_dependency() -> None:
    forbidden = (
        "algorithm_core.v2_catalog",
        "algorithm_api.v2_catalog_repository",
        "builtin_capabilities",
        "capability_worker",
    )
    imports: list[str] = []
    for path in OWNED:
        tree = ast.parse(path.read_text())
        imports.extend(node.module or "" for node in ast.walk(tree)
                       if isinstance(node, ast.ImportFrom))
        imports.extend(alias.name for node in ast.walk(tree)
                       if isinstance(node, ast.Import) for alias in node.names)
    assert not [name for name in imports if name.startswith(forbidden)]
```

- [ ] **Step 2: Run the guard to verify it fails before P2 files exist**

Run: `uv run pytest algorithm/tests/test_v5_foundation_guard.py -q`

Expected: FAIL because `algorithm_core/v5_authoring.py` is absent. An import failure for a required P1 V5 symbol is instead a Foundation defect and triggers the stop path.

- [ ] **Step 3: Create empty owned modules only as part of the first implementation task**

Create the three source files with `from __future__ import annotations` and no public implementation. This is the only scaffolding step; subsequent tasks replace it immediately.

- [ ] **Step 4: Run the freeze checks and inspect prohibited paths**

Run: `uv run pytest algorithm/tests/test_v5_foundation_guard.py::test_p2_runs_on_frozen_foundation -q`

Expected: PASS.

Run: `git diff --name-only "$(jq -r .foundation_commit contracts/foundation/v5-foundation.json)"...HEAD -- contracts backend/migrations algorithm/migrations backend/packages/agent_sdk/src/agent_sdk/db/v5_models.py algorithm/services/algorithm_api/src/algorithm_api/v5_models.py frontend/console/src/generated`

Expected: no output.

- [ ] **Step 5: Commit the executable branch gate**

```bash
git add algorithm/tests/test_v5_foundation_guard.py algorithm/core/src/algorithm_core/v5_authoring.py algorithm/workflow_core/src/workflow_core/v5_patches.py algorithm/workflow_core/src/workflow_core/v5_validation.py
git commit -m "test(v5): guard stage authoring foundation"
```

### Task 2: Produce Deterministic Stages with `default_action`

**Files:**
- Modify: `algorithm/core/src/algorithm_core/v5_authoring.py`
- Modify: `algorithm/core/src/algorithm_core/__init__.py`
- Create: `algorithm/tests/test_v5_stage_first_authoring.py`

**Interfaces:**
- Consumes: frozen `GoalDefinition`, `StageDefinition`, `StageFlowSpec`, `ActionContract`, and `WorkflowGraphV5`.
- Produces: `BusinessStepIntent` and `StageFirstAuthoringService.propose(...) -> WorkflowGraphV5`.

- [ ] **Step 1: Write a failing deterministic default-Action test**

```python
def test_stage_first_proposal_creates_one_default_action_without_catalog_input() -> None:
    service = StageFirstAuthoringService()
    intent = BusinessStepIntent(
        key="acquire_sources",
        name="Acquire sources",
        objective="Collect relevant source documents",
        depends_on=(),
        input_schema=OBJECT_WITH_QUERY,
        output_schema=OBJECT_WITH_SOURCES,
        acceptance=(ACCEPT_AT_LEAST_ONE_SOURCE,),
    )
    first = service.propose(
        workflow_id="literature_review",
        name="Literature review",
        goal="Produce an evidence-backed review",
        steps=(intent,),
        source_message_ids=("message-1",),
    )
    second = service.propose(
        workflow_id="literature_review",
        name="Literature review",
        goal="Produce an evidence-backed review",
        steps=(intent,),
        source_message_ids=("message-1",),
    )
    stage = first.stages[0]
    assert stage.flow.actions[0].id == "default_action"
    assert stage.flow.actions[0].contract.input_schema == stage.input_schema
    assert stage.flow.actions[0].contract.standard_output_schema == stage.output_schema
    assert stage.flow.actions[0].contract.acceptance == stage.acceptance
    assert first == second
    assert first.metadata["planning_strategy"] == "stage_first"
    assert first.metadata["catalog_used_for_topology"] is False
```

- [ ] **Step 2: Run the test to verify the missing service failure**

Run: `uv run pytest algorithm/tests/test_v5_stage_first_authoring.py::test_stage_first_proposal_creates_one_default_action_without_catalog_input -q`

Expected: FAIL with `ImportError: cannot import name 'StageFirstAuthoringService'`.

- [ ] **Step 3: Implement the minimal Stage-first service**

```python
@dataclass(frozen=True)
class BusinessStepIntent:
    key: str
    name: str
    objective: str
    depends_on: tuple[str, ...]
    input_schema: JsonObject
    output_schema: JsonObject
    acceptance: tuple[AcceptanceCriterion, ...]


class StageFirstAuthoringService:
    def propose(self, *, workflow_id: str, name: str, goal: GoalDefinition,
                steps: Sequence[BusinessStepIntent],
                source_message_ids: Sequence[str]) -> WorkflowGraphV5:
        if not steps:
            raise ValueError("at least one business step is required")
        stage_ids = {step.key: f"stage_{index}_{_slug(step.key)}"
                     for index, step in enumerate(steps, start=1)}
        stages = [
            StageDefinition(
                id=stage_ids[step.key], name=step.name, objective=step.objective,
                input_schema=step.input_schema, output_schema=step.output_schema,
                acceptance=list(step.acceptance), flow=StageFlowSpec(
                    actions=[ActionDefinition(
                        id="default_action",
                        contract=ActionContract(
                            id=f"{stage_ids[step.key]}.default_action", version=1,
                            name=step.name, objective=step.objective,
                            input_schema=step.input_schema,
                            standard_output_schema=step.output_schema,
                            acceptance=list(step.acceptance),
                            failure_semantics=["Return to the assigned operator for revision"],
                            data_classification="INTERNAL",
                        ), source_message_ids=sorted(set(source_message_ids)),
                    )], edges=[], entry_action_ids=["default_action"],
                    completion_action_ids=["default_action"],
                ),
                source_message_ids=sorted(set(source_message_ids)),
            )
            for step in steps
        ]
        return WorkflowGraphV5(
            id=_slug(workflow_id), revision=1, name=name, goal=goal,
            business_maturity="DEFINED",
            entrypoints=[_entrypoint(stages)],
            nodes=_workflow_nodes(stages),
            edges=_workflow_edges(steps, stage_ids),
            metadata={"planning_strategy": "stage_first", "catalog_used_for_topology": False},
        )
```

Implement `_entrypoint`, `_workflow_nodes`, and `_workflow_edges` in P2 using P1's accepted `WorkflowEntrypointV5`, `StartNodeV5`, `StageNodeV5`, `JoinNodeV5`, `EndNodeV5`, and `WorkflowEdgeV5` constructors. Emit one START and END, deterministic JOIN nodes for multi-dependency Stages, sorted edge IDs, and no Router/Human Gate unless the business intent explicitly requests one. These P2 helpers add behavior over accepted contracts; their planned absence is not a Foundation defect.

- [ ] **Step 4: Add failures for duplicate/unknown dependencies and run the file**

Add exact assertions for `duplicate business step key: acquire_sources` and `unknown dependency missing for stage summarize`.

Run: `uv run pytest algorithm/tests/test_v5_stage_first_authoring.py -q`

Expected: PASS with 3 tests.

- [ ] **Step 5: Commit Stage-first proposal**

```bash
git add algorithm/core/src/algorithm_core/v5_authoring.py algorithm/core/src/algorithm_core/__init__.py algorithm/tests/test_v5_stage_first_authoring.py
git commit -m "feat(v5): propose stages with default actions"
```

### Task 3: Refine Action Contracts into a StageFlow

**Files:**
- Modify: `algorithm/core/src/algorithm_core/v5_authoring.py`
- Modify: `algorithm/tests/test_v5_stage_first_authoring.py`

**Interfaces:**
- Consumes: a frozen `StageDefinition` and a sequence of frozen `ActionContract` plus `ActionFlowEdge` values.
- Produces: `refine_action_contract(stage, *, actions, edges) -> StageDefinition`; it replaces `default_action` atomically and never changes Stage identity or Workflow topology.

- [ ] **Step 1: Write the failing refinement test**

```python
def test_refinement_replaces_default_action_but_preserves_stage_boundary() -> None:
    stage = one_stage_graph().stages[0]
    refined = refine_action_contract(
        stage,
        actions=(collect_sources_action(), synthesize_action()),
        edges=(ActionFlowEdge(id="collect_to_synthesize", source="collect_sources",
                              target="synthesize", data_mapping=[SOURCE_MAPPING]),),
    )
    assert [action.id for action in refined.flow.actions] == ["collect_sources", "synthesize"]
    assert refined.id == stage.id
    assert refined.input_schema == stage.input_schema
    assert refined.output_schema == stage.output_schema
    assert all(action.id != "default_action" for action in refined.flow.actions)
```

- [ ] **Step 2: Run it to verify the undefined function failure**

Run: `uv run pytest algorithm/tests/test_v5_stage_first_authoring.py::test_refinement_replaces_default_action_but_preserves_stage_boundary -q`

Expected: FAIL with `ImportError` for `refine_action_contract`.

- [ ] **Step 3: Implement atomic StageFlow replacement**

```python
def refine_action_contract(stage: StageDefinition, *, actions: Sequence[ActionDefinition],
                           edges: Sequence[ActionFlowEdge]) -> StageDefinition:
    if not actions:
        raise ValueError("a StageFlow requires at least one Action")
    flow = StageFlowSpec(actions=list(actions), edges=list(edges))
    return stage.model_copy(update={"flow": flow})
```

- [ ] **Step 4: Verify refinement and Stage-first tests pass**

Run: `uv run pytest algorithm/tests/test_v5_stage_first_authoring.py -q`

Expected: PASS with 4 tests.

- [ ] **Step 5: Commit StageFlow refinement**

```bash
git add algorithm/core/src/algorithm_core/v5_authoring.py algorithm/tests/test_v5_stage_first_authoring.py
git commit -m "feat(v5): refine stage action contracts"
```

### Task 4: Validate Workflow and StageFlow Patches

**Files:**
- Modify: `algorithm/workflow_core/src/workflow_core/v5_validation.py`
- Modify: `algorithm/workflow_core/src/workflow_core/__init__.py`
- Create: `algorithm/tests/test_v5_patch_validation.py`

**Interfaces:**
- Consumes: `WorkflowGraphV5`, `WorkflowPatch`, and `StageFlowPatch`.
- Produces: `V5PatchValidator.validate_workflow_patch(base, patch) -> PatchValidationReport` and `validate_stage_flow_patch(base, patch) -> PatchValidationReport`.

- [ ] **Step 1: Write failing semantic validator tests**

```python
def test_validator_rejects_unreachable_stage_and_missing_action_input() -> None:
    workflow_report = V5PatchValidator().validate_workflow_patch(
        valid_graph(), disconnect_required_stage_patch()
    )
    flow_report = V5PatchValidator().validate_stage_flow_patch(
        valid_graph(), missing_dataflow_patch()
    )
    assert [(i.code, i.path) for i in workflow_report.errors] == [
        ("WORKFLOW_UNREACHABLE", "/stages/stage_review")
    ]
    assert [(i.code, i.path) for i in flow_report.errors] == [
        ("ACTION_INPUT_UNSATISFIED", "/stages/stage_review/flow/actions/publish/input_schema")
    ]


def test_validator_distinguishes_human_gate_from_human_work() -> None:
    report = V5PatchValidator().validate_workflow_patch(
        valid_graph(), gate_with_action_contract_patch()
    )
    assert report.errors[0].code == "HUMAN_GATE_HAS_ACTION_CONTRACT"
```

- [ ] **Step 2: Run tests to verify the missing validator failure**

Run: `uv run pytest algorithm/tests/test_v5_patch_validation.py -q`

Expected: FAIL with `ImportError: cannot import name 'V5PatchValidator'`.

- [ ] **Step 3: Implement ordered schema and semantic validation**

```python
class V5PatchValidator:
    def validate_workflow_patch(self, base: WorkflowGraphV5,
                                patch: WorkflowPatch) -> PatchValidationReport:
        issues = _preconditions(base, patch)
        candidate = None if issues else apply_workflow_operations(base, patch.operations)
        if candidate is not None:
            issues.extend(_workflow_reachability(candidate))
            issues.extend(_workflow_routes(candidate))
            issues.extend(_human_gate_semantics(candidate))
            issues.extend(_stage_boundary_completeness(candidate))
            issues.extend(_cross_stage_dataflow(candidate))
        return PatchValidationReport.from_issues(issues)

    def validate_stage_flow_patch(self, base: WorkflowGraphV5,
                                  patch: StageFlowPatch) -> PatchValidationReport:
        issues = _preconditions(base, patch)
        stage = base.stage_by_id(patch.stage_id)
        candidate = None if issues else apply_stage_flow_operations(stage, patch.operations)
        if candidate is not None:
            issues.extend(_action_references(candidate.flow))
            issues.extend(_action_reachability(candidate.flow))
            issues.extend(_action_cycles(candidate.flow))
            issues.extend(_action_dataflow(stage, candidate.flow))
            issues.extend(_acceptance_completeness(candidate.flow))
        return PatchValidationReport.from_issues(sorted(issues, key=lambda i: (i.path, i.code)))
```

Implement acyclic topological propagation using required JSON Schema property names. A required Action input is satisfied only by a required Stage input, a predecessor's required output, or an explicit edge mapping. Do not infer matches from descriptions or Action names.

- [ ] **Step 4: Cover malformed IDs, duplicate references, cycles, route defaults, empty acceptance, and valid branches**

Run: `uv run pytest algorithm/tests/test_v5_patch_validation.py -q`

Expected: PASS with 9 tests.

- [ ] **Step 5: Commit patch validators**

```bash
git add algorithm/workflow_core/src/workflow_core/v5_validation.py algorithm/workflow_core/src/workflow_core/__init__.py algorithm/tests/test_v5_patch_validation.py
git commit -m "feat(v5): validate workflow and stage flow patches"
```

### Task 5: Apply Patches and Produce Canonical Candidate Diffs

**Files:**
- Modify: `algorithm/workflow_core/src/workflow_core/v5_patches.py`
- Modify: `algorithm/workflow_core/src/workflow_core/__init__.py`
- Create: `algorithm/tests/test_v5_patch_candidates.py`

**Interfaces:**
- Consumes: a base `WorkflowRevision`, one typed patch, and `V5PatchValidator`.
- Produces: `V5CandidateService.propose_workflow(...) -> WorkflowCandidateView`, `propose_stage_flow(...) -> StageFlowCandidateView`, and `confirm(...) -> WorkflowRevision`. Rejection/supersession is repository status behavior over the accepted patch records, not a new public contract.

- [ ] **Step 1: Write failing candidate/diff tests**

```python
def test_stage_flow_candidate_has_stable_hash_and_pointer_diff() -> None:
    candidate = service.propose_stage_flow(base_revision(), valid_refinement_patch())
    assert [(change.op, change.path) for change in candidate.diff] == [
        ("replace", "/stages/stage_research/flow")
    ]
    assert candidate.pending_patch.content_sha256 == resource_content_sha256(
        candidate.pending_patch
    )
    assert candidate.candidate_flow == refined_stage_flow()


def test_unconfirmed_candidate_does_not_change_base_revision() -> None:
    base = base_revision()
    service.propose_workflow(base, add_review_stage_patch())
    assert base.revision == 1
    assert base.graph == base_revision().graph
```

- [ ] **Step 2: Run tests to verify the missing service failure**

Run: `uv run pytest algorithm/tests/test_v5_patch_candidates.py -q`

Expected: FAIL with `ImportError` for `V5CandidateService`.

- [ ] **Step 3: Implement typed operation application and deterministic RFC 6902-style diff**

```python
class V5CandidateService:
    def propose_stage_flow(self, base: WorkflowRevision,
                           patch: StageFlowPatch) -> StageFlowCandidateView:
        report = self.validator.validate_stage_flow_patch(base.graph, patch)
        if not report.valid:
            raise PatchRejected(report)
        committed = stage_for(base.graph, patch.stage_id).flow
        candidate = apply_stage_flow_operations(committed, patch.operations)
        return StageFlowCandidateView(
            workflow_id=patch.workflow_id, stage_id=patch.stage_id,
            base_revision=base.revision, committed_flow=committed,
            candidate_flow=candidate, pending_patch=patch,
            diff=canonical_diff(committed, candidate),
        )
```

Implement every discriminator in P1's frozen `WorkflowPatchOperation` and `StageFlowPatchOperation` unions with an exhaustive `match`. `canonical_diff` emits sorted JSON-pointer changes and never includes timestamps, actor data, or presentation layout.

- [ ] **Step 4: Add confirmation, rejection, and revision tests**

```python
def test_confirmation_is_hash_bound_and_creates_revision_two() -> None:
    candidate = service.propose_workflow(base_revision(), add_review_stage_patch())
    revision = service.confirm(
        base_revision(), candidate,
        ConfirmWorkflowCandidateRequest(
            candidate_id=candidate.candidate_id, base_revision=1,
            base_content_sha256=base_revision().content_hash,
            patch_id=UUID(candidate.pending_patch.id),
            patch_content_sha256=candidate.pending_patch.content_sha256,
            candidate_content_sha256=candidate.content_hash,
        ), actor_id="designer-1", confirmed_at=NOW,
    )
    assert revision.revision == 2
    assert revision.graph == candidate.candidate_graph
    assert revision.content_hash == resource_content_sha256(revision.graph)
    assert revision.created_from_patch_id == candidate.pending_patch.id
```

Test each route ID, base revision, base hash, and patch hash mismatch independently; expect frozen public error code `CONTENT_HASH_MISMATCH` or `STALE_BASE_REVISION`. Test a revised proposal marks the previously pending row `SUPERSEDED` before inserting the new P1-shaped patch row, and rejection marks the pending row `REJECTED`; candidate views/diffs are reproducible by reapplying the stored patch.

- [ ] **Step 5: Run candidate tests and commit**

Run: `uv run pytest algorithm/tests/test_v5_patch_candidates.py -q`

Expected: PASS with 10 tests.

```bash
git add algorithm/workflow_core/src/workflow_core/v5_patches.py algorithm/workflow_core/src/workflow_core/__init__.py algorithm/tests/test_v5_patch_candidates.py
git commit -m "feat(v5): build and confirm workflow candidates"
```

### Task 6: Persist Append-only Patches and Workflow Revisions

**Files:**
- Create: `algorithm/services/algorithm_api/src/algorithm_api/v5_authoring_repository.py`
- Create: `algorithm/tests/test_v5_authoring_repository.py`

**Interfaces:**
- Consumes: P1's `WorkflowRevisionV5Record`, `WorkflowPatchV5Record`, and `StageFlowPatchV5Record`.
- Produces: `V5AuthoringRepository.latest_revision`, `propose`, `candidate`, `revise`, `reject`, and `confirm` async methods.

- [ ] **Step 1: Write a failing transactional confirmation test**

```python
@pytest.mark.asyncio
async def test_confirm_locks_base_and_appends_revision_without_updating_revision_one(db) -> None:
    repository = V5AuthoringRepository(db.session)
    original = await repository.create_initial_revision(INITIAL_REVISION)
    candidate = await repository.propose(PATCH, actor_id="designer-1")
    confirmed = await repository.confirm(CONFIRM_REQUEST, actor_id="designer-1")
    rows = await all_revision_rows(db.session, workflow_id=original.workflow_id)
    assert [row.revision for row in rows] == [1, 2]
    assert rows[0].content_hash == original.content_hash
    assert confirmed.content_hash == resource_content_sha256(candidate.candidate_graph)
```

- [ ] **Step 2: Run integration test to verify repository absence**

Run: `uv run pytest algorithm/tests/test_v5_authoring_repository.py -q`

Expected: FAIL with `ModuleNotFoundError: algorithm_api.v5_authoring_repository`.

- [ ] **Step 3: Implement repository locking and append-only writes**

```python
class V5AuthoringRepository:
    async def confirm(self, patch_id: UUID, request: ConfirmWorkflowCandidateRequest, *,
                      actor_id: str) -> WorkflowRevision:
        patch_row = await self.session.scalar(
            select(self._patch_model(patch_id))
            .where(self._patch_model(patch_id).id == patch_id)
            .with_for_update()
        )
        if patch_row is None:
            raise KeyError("workflow candidate not found")
        latest_row = await self._latest_row(patch_row.workflow_id, for_update=True)
        candidate = self._candidate_view(latest_row, patch_row)
        revision = self.service.confirm(
            self._revision(latest_row), candidate, request,
            actor_id=actor_id, confirmed_at=datetime.now(UTC),
        )
        patch_row.status = "CONFIRMED"
        self.session.add(self._revision_record(revision))
        await self.session.flush()
        return revision
```

Choose the patch table by the accepted patch schema discriminator, never by trying both tables. Keep one pending Workflow patch per `(workspace_id, workflow_id)` and one pending StageFlow patch per `(workspace_id, workflow_id, stage_id)` using P1's partial unique indexes. Catch `IntegrityError`, re-read, and return the same `content_hash` proposal; a different pending patch is an `INVALID_STATE_TRANSITION` conflict. Persist the accepted `validation_report`, candidate JSON, `candidate_content_hash`, and `supersedes_patch_id` fields so rejection/revision preserves audit history without changing a confirmed revision.

- [ ] **Step 4: Verify stale concurrent confirmation, same-hash idempotency, reject, and revise**

Run: `uv run pytest algorithm/tests/test_v5_authoring_repository.py -q`

Expected: PASS with 7 tests; the stale concurrent transaction leaves exactly two revisions and only one confirmed patch.

- [ ] **Step 5: Commit repository behavior**

```bash
git add algorithm/services/algorithm_api/src/algorithm_api/v5_authoring_repository.py algorithm/tests/test_v5_authoring_repository.py
git commit -m "feat(v5): persist authoring candidates and revisions"
```

### Task 7: Expose Conversation Authoring through `/internal/v5`

**Files:**
- Create: `algorithm/services/algorithm_api/src/algorithm_api/v5_authoring.py`
- Modify: `algorithm/services/algorithm_api/src/algorithm_api/main.py`
- Create: `algorithm/tests/test_v5_authoring_api.py`

**Interfaces:**
- Consumes: P1 request/response contracts, existing service-JWT auth, and `V5AuthoringRepository`.
- Produces: internal V5 routes used by Control API/P6/P7; no `/api/v5` public route is owned by P2.

- [ ] **Step 1: Write failing endpoint tests for Workflow proposal, StageFlow proposal, and confirmation**

```python
@pytest.mark.asyncio
async def test_confirm_endpoint_requires_base_and_patch_hashes_and_returns_graph_two(client) -> None:
    response = await client.post(
        "/internal/v5/workflows/literature_review/patches/00000000-0000-0000-0000-000000000001/confirm",
        headers=service_headers(actor="designer-1"), json=CONFIRM_REQUEST.model_dump(mode="json"),
    )
    assert response.status_code == 201
    assert response.json()["revision"] == 2
    assert resource_content_sha256(WorkflowGraphV5.model_validate(response.json())) == REVISION_HASH
```

Implement P1's accepted route skeletons exactly:

```text
POST /internal/v5/workflows/{workflow_id}/patches
POST /internal/v5/workflows/{workflow_id}/stages/{stage_id}/patches
POST /internal/v5/workflows/{workflow_id}/patches/{patch_id}/confirm
```

Proposal responses are `WorkflowCandidateView` and `StageFlowCandidateView`; confirmation returns the confirmed `WorkflowGraphV5`. Candidate re-read, rejection, supersession, and revision-history access remain repository/service operations until P1 accepts corresponding public routes.

- [ ] **Step 2: Run the endpoint test to verify 404 before router registration**

Run: `uv run pytest algorithm/tests/test_v5_authoring_api.py -q`

Expected: FAIL because every tested route returns HTTP 404.

- [ ] **Step 3: Implement a narrow router and frozen error mapping**

```python
router = APIRouter(prefix="/internal/v5", tags=["v5-authoring"])

@router.post("/workflows/{workflow_id}/patches/{patch_id}/confirm",
             response_model=WorkflowGraphV5, status_code=201)
async def confirm_candidate(workflow_id: str, patch_id: UUID,
                            body: ConfirmWorkflowCandidateRequest,
                            identity: ServiceIdentity = Depends(require_service_identity),
                            repository: V5AuthoringRepository = Depends(repository_dependency)):
    revision = await repository.confirm(patch_id, body, actor_id=identity.actor_subject)
    return revision.graph
```

Map validation to HTTP 422, `STALE_BASE_REVISION`/`CONTENT_HASH_MISMATCH`/`INVALID_STATE_TRANSITION` to HTTP 409, missing rows to HTTP 404, and frozen authorization errors to HTTP 403. Never return an internal exception class or a new public error code.

- [ ] **Step 4: Run API and source-isolation tests**

Run: `uv run pytest algorithm/tests/test_v5_authoring_api.py algorithm/tests/test_v5_foundation_guard.py -q`

Expected: PASS; OpenAPI route models resolve from frozen contracts even though exported OpenAPI files remain unchanged.

- [ ] **Step 5: Commit API seam**

```bash
git add algorithm/services/algorithm_api/src/algorithm_api/v5_authoring.py algorithm/services/algorithm_api/src/algorithm_api/main.py algorithm/tests/test_v5_authoring_api.py
git commit -m "feat(v5): expose conversation authoring API"
```

### Task 8: Publish the Four Canonical P2 Workflow Fixtures

**Files:**
- Create: `tests/fixtures/top_down_v5/p2/single-action-human-workflow.v5.json`
- Create: `tests/fixtures/top_down_v5/p2/multi-action-human-workflow.v5.json`
- Create: `tests/fixtures/top_down_v5/p2/human-gate-workflow.v5.json`
- Create: `tests/fixtures/top_down_v5/p2/invalid-dataflow-workflow.v5.json`
- Create: `tests/fixtures/top_down_v5/p2/manifest.json`
- Create: `algorithm/tests/test_v5_p2_fixtures.py`

**Interfaces:**
- Consumes: P1 canonical JSON/hash/manifest format and `WorkflowGraphV5`.
- Produces: the static P2/P3/P6/P7 seam; P3 may consume the three valid files and must assert the invalid file is rejected.

- [ ] **Step 1: Write the failing exact-coverage and validation test**

```python
FIXTURES = {
    "single-action-human-workflow.v5.json",
    "multi-action-human-workflow.v5.json",
    "human-gate-workflow.v5.json",
    "invalid-dataflow-workflow.v5.json",
}

def test_p2_manifest_covers_exactly_four_canonical_workflows() -> None:
    manifest = json.loads((ROOT / "manifest.json").read_text())
    assert {entry["path"] for entry in manifest["files"]} == FIXTURES
    assert manifest["generated_by_plan"] == "P2"
    for entry in manifest["files"]:
        payload = json.loads((ROOT / entry["path"]).read_text())
        assert entry["schema_id"] == payload["schema_version"]
        assert entry["content_sha256"] == content_sha256(payload)
    assert manifest["foundation_commit"] == FOUNDATION_COMMIT

def test_only_invalid_dataflow_fixture_fails_semantic_validation() -> None:
    reports = {path: validate_fixture(path) for path in sorted(FIXTURES)}
    assert reports["invalid-dataflow-workflow.v5.json"].errors[0].code == \
        "ACTION_INPUT_UNSATISFIED"
    assert all(report.valid for path, report in reports.items() if not path.startswith("invalid"))
```

- [ ] **Step 2: Run it to verify missing fixtures fail**

Run: `uv run pytest algorithm/tests/test_v5_p2_fixtures.py -q`

Expected: FAIL with `FileNotFoundError` for `tests/fixtures/top_down_v5/p2/manifest.json`.

- [ ] **Step 3: Add the four concrete graphs**

Use these exact semantic contents, serialized with `canonical_json` plus a trailing newline:

```text
single-action-human-workflow.v5.json
  id=single_action_human, revision=1
  START -> stage_fulfill -> END
  stage_fulfill/default_action: request -> completed_request

multi-action-human-workflow.v5.json
  id=multi_action_human, revision=1
  START -> stage_research -> stage_review -> END
  stage_research/collect_sources: query -> sources
  stage_research/synthesize_findings: sources -> draft
  stage_review/default_action: draft -> approved_report

human-gate-workflow.v5.json
  id=human_gate_workflow, revision=1
  START -> stage_prepare -> gate_approve_release(HUMAN_GATE) -> stage_publish -> END
  stage_prepare/default_action: request -> release_candidate
  stage_publish/default_action: release_candidate -> publication_receipt

invalid-dataflow-workflow.v5.json
  id=invalid_dataflow, revision=1
  START -> stage_publish -> END
  workflow input=request; stage_publish/default_action requires=approved_report and emits=receipt
  no edge mapping or predecessor produces approved_report
```

Every Stage includes non-empty objective, Stage input/output schema, acceptance, checkpoint/resume/handoff/failure semantics required by P1, and every Action includes objective, input/output schema, acceptance, failure semantics, and data classification. The Human Gate contains only its frozen decision contract and two explicit outcomes; it contains no Action or HumanProvider data.

- [ ] **Step 4: Create the manifest from actual canonical hashes and verify it**

Run: `uv run python -m algorithm_core.v5_authoring build-fixture-manifest --generated-by-plan P2 --foundation contracts/foundation/v5-foundation.json --foundation-fixtures contracts/fixtures/v5/foundation-manifest.json --output tests/fixtures/top_down_v5/p2/manifest.json tests/fixtures/top_down_v5/p2/single-action-human-workflow.v5.json tests/fixtures/top_down_v5/p2/multi-action-human-workflow.v5.json tests/fixtures/top_down_v5/p2/human-gate-workflow.v5.json tests/fixtures/top_down_v5/p2/invalid-dataflow-workflow.v5.json`

Expected: exit 0 and `manifest.json` has four `files` entries sorted by path. This P2-owned command writes the plan-owned manifest with P1's accepted canonical hash utility; it does not alter either P1 manifest.

Run: `uv run pytest algorithm/tests/test_v5_p2_fixtures.py -q`

Expected: PASS with 2 tests.

- [ ] **Step 5: Commit the static cross-plan seam**

```bash
git add tests/fixtures/top_down_v5/p2 algorithm/tests/test_v5_p2_fixtures.py
git commit -m "test(v5): publish stage authoring fixtures"
```

### Task 9: Run Focused P2 Acceptance and Verify Frozen Files Are Untouched

**Files:**
- Modify only if a P2-owned test or source file needs a correction discovered by these commands.

**Interfaces:**
- Consumes: all P2 deliverables.
- Produces: reviewable evidence that P2 is complete without P3, P4, Catalog, contract generation, or migrations.

- [ ] **Step 1: Run all P2 tests**

Run: `uv run pytest algorithm/tests/test_v5_foundation_guard.py algorithm/tests/test_v5_stage_first_authoring.py algorithm/tests/test_v5_patch_validation.py algorithm/tests/test_v5_patch_candidates.py algorithm/tests/test_v5_authoring_repository.py algorithm/tests/test_v5_authoring_api.py algorithm/tests/test_v5_p2_fixtures.py -q`

Expected: PASS with no skipped or xfailed tests.

- [ ] **Step 2: Run focused lint and strict typing**

Run: `uv run ruff check algorithm/core/src/algorithm_core algorithm/workflow_core/src/workflow_core algorithm/services/algorithm_api/src/algorithm_api algorithm/tests/test_v5_*.py`

Expected: `All checks passed!`

Run: `uv run mypy -p algorithm_core -p workflow_core -p algorithm_api`

Expected: `Success: no issues found`.

- [ ] **Step 3: Recheck generated contracts and migration heads without regenerating**

Run: `uv run python -m backend.scripts.export_contracts --check`

Expected: exit 0 and no generated diff.

Run: `test "$(uv run alembic -c algorithm/alembic.ini heads | grep -c '(head)')" -eq 1 && test "$(uv run alembic -c alembic.ini heads | grep -c '(head)')" -eq 1`

Expected: exit 0.

- [ ] **Step 4: Verify only P2-owned implementation and fixture paths changed**

Run: `git diff --name-only "$(jq -r .foundation_commit contracts/foundation/v5-foundation.json)"...HEAD`

Expected: only the P2 paths listed in “File Structure”; specifically no path under the prohibited directories in Global Constraints.

- [ ] **Step 5: Commit final P2-only corrections if required**

```bash
git add algorithm/core/src/algorithm_core algorithm/workflow_core/src/workflow_core algorithm/services/algorithm_api/src/algorithm_api algorithm/tests/test_v5_*.py tests/fixtures/top_down_v5/p2
git commit -m "test(v5): verify stage authoring acceptance"
```

## Completion Criteria

- Stage-first authoring is deterministic and contains no Catalog/Capability/Provider dependency.
- Every new Stage begins with one `default_action`; StageFlow refinement replaces it through a typed, validated `StageFlowPatch`.
- Workflow and StageFlow validators cover structure, references, reachability, cycles, routing, Action/Stage acceptance, explicit dataflow, and Human Gate semantics.
- Candidate graph, canonical diff, validation report, rejection, supersession, and explicit confirmation are persisted without mutating previous revisions.
- Confirmation rejects stale revisions and every ID/hash mismatch atomically.
- The four named Workflow fixtures and exact manifest pass canonical hash verification; only `invalid-dataflow-workflow.v5.json` fails semantic validation.
- P3 can build against the static P2 fixtures without importing or waiting for P2 code.
- Frozen contracts, ORM models, migrations, OpenAPI, schemas, and generated TypeScript are byte-for-byte unchanged.
