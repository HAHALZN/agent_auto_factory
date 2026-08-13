# V5 Console Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the V5 console for Stage-first authoring, candidate review, human-first release review, distinct work and gate tasks, and snapshot-bound runtime debugging on desktop and mobile.

**Architecture:** Keep `frontend/console` a thin Vue 3 client. A typed `V5ConsoleApi` boundary consumes P1's generated OpenAPI TypeScript declarations, while P6 develops against frozen P2-P4 fixtures through an in-memory adapter; P7 alone binds that interface to real Control APIs after the public OpenAPI surface is complete. Pinia stores own server state and selection, while focused components render Stage topology, a selected Stage's ActionFlow, immutable candidate diffs, contracts, build coverage, tasks, and debugger projections without recreating domain rules in the browser.

**Tech Stack:** Vue 3.5, TypeScript 5.8, Pinia 3, Vue Flow 1.48, ELK.js 0.10, Vitest 3, Vue Test Utils 2, Playwright 1.54, Vite 7, generated `openapi-typescript` declarations.

## Global Constraints

- P6 starts only after P1's Foundation Commit is accepted and P2-P4 fixture manifests are available; it may occupy a Wave 1 slot only after another main track finishes, so total mainline concurrency never exceeds four.
- Canonical Foundation inputs are only `contracts/foundation/v5-foundation.json` and `contracts/fixtures/v5/foundation-manifest.json`; no alternate Foundation/freeze manifest path is valid.
- Treat `foundation_commit`, `contract_schema_hash`, `control_database_migration_head`, `algorithm_database_migration_head`, `openapi_schema_hash`, `typescript_generated_types_hash`, and `foundation_fixture_manifest_hash` as immutable inputs.
- Consume `frontend/console/src/generated/*.ts`; never manually edit generated TypeScript declarations.
- Consume P2 fixtures from `tests/fixtures/top_down_v5/p2/`, P3 fixtures from `tests/fixtures/top_down_v5/p3/`, and P4 provenance from `backend/tests/fixtures/v5/runtime-manifest.json`; verify Foundation provenance only through the two canonical Foundation files.
- Do not modify public Pydantic contracts, shared ORM models, either Alembic tree, OpenAPI JSON, JSON Schema, generated TypeScript, frozen event names, public errors, or status enums. Those are P1-owned.
- Do not query or display an open Capability Catalog while authoring Stage/Action topology. P6 displays only build proposals and release-locked references returned by V5 APIs or fixtures.
- Keep `HumanProviderTemplate` work distinct from `HUMAN_GATE`: `ACTION_WORK` produces an Action standard output; `GATE_DECISION` chooses an explicit business route.
- Candidate Patches are previews. Only an explicit confirmation call may create a new immutable Workflow Revision.
- Runtime views are Snapshot-bound and read-only except for frozen task/gate actions; they must never offer candidate discovery, Prompt editing, policy relaxation, or executor substitution.
- Preserve the existing visual language and Chinese-first copy, provide `zh-CN` and `en-US` keys together, and support 1280px desktop and 390px mobile viewports without horizontal page overflow.
- Every task must run its focused tests before commit. Do not commit generated drift or unrelated files.
- Task 1 must verify that generated P1 types include `WorkflowRevision`, `WorkflowCandidateView`, `StageFlowCandidateView`, `ActionExecutionPlan`, and `ExecutionPlanSnapshot`. It must also verify every operation needed by the eventual HTTP adapter. A missing `RuntimeDebuggerV5View` or public Control authoring/task/debugger operation is an expected Foundation omission to report, not permission for P6 to invent a public DTO or route.
- If a required generated field, endpoint, enum, Fixture, or database-backed response is absent or contradictory, stop the affected seam. Record a minimal failing test and fixture/hash evidence, report it to the P1 owner, and do not add a local type, compatibility field, migration, generated-file edit, or `as unknown as` cast. Resume only after P1 publishes a new Foundation Commit and all active branches rebase to it.

---

## Objectives And Non-Goals

P6 owns the V5 interaction surface: Stage canvas, Stage Inspector with ActionFlow, Patch diff and confirmation, Action Contract inspection, coverage badges, Build Candidate and Binding review, Human Task work/gate distinction, Runtime Debugger, and responsive behavior. It does not implement planning, semantic validation, compilation, provider resolution, runtime state transitions, or data persistence. P7 replaces the fixture adapter with real integrated APIs and owns cutover.

## Public Inputs And Outputs

- Consumes P1 generated `paths`/`components` declarations from `frontend/console/src/generated/control-api.ts` and frozen schema/event/status values.
- Consumes P2 `WorkflowRevision`, `WorkflowCandidateView`, `StageFlowCandidateView`, validation results, and candidate diff fixtures.
- Consumes P3 `WorkflowBuildCandidate`, `ExecutionBindingProposal`, `ExecutionPlanSnapshot`, and `WorkflowReleaseV5` fixtures; Build Review is a client projection over those frozen generated types, not a new public DTO.
- Consumes P4 `HumanTaskV5`, `ActionExecution`, `RuntimeDebuggerV5View`, timeline events, governance records, validation records, and `StageCheckpoint` fixtures.
- Produces the stable frontend interface `V5ConsoleApi`, fixture-backed mocks, component contracts, accessible test selectors, and P6 frontend fixture manifest consumed by P7 seam tests.

## File Structure

- `frontend/console/src/v5/contracts.ts`: aliases generated OpenAPI operation/component types; contains no handwritten mirror interfaces.
- `frontend/console/src/v5/api.ts`: `V5ConsoleApi` interface and API error normalization; P7 adds the HTTP implementation after its OpenAPI gate.
- `frontend/console/src/mock/v5-api.ts`: deterministic fixture-backed `V5ConsoleApi` used by Vitest and pre-integration development.
- `frontend/console/src/stores/v5-authoring.ts`: workflow revision, selected Stage/Action, candidate, validation, and confirmation state.
- `frontend/console/src/stores/v5-build.ts`: Build Candidate, Binding proposal, coverage, release review, and confirmation state.
- `frontend/console/src/stores/v5-tasks.ts`: available/mine task lists and work/gate mutation flows.
- `frontend/console/src/stores/v5-debugger.ts`: snapshot, ActionExecution, events, validations, governance decisions, checkpoints, and live cursor.
- `frontend/console/src/adapters/v5-stage-graph.ts`: pure Stage and ActionFlow Vue Flow projections.
- `frontend/console/src/adapters/v5-diff.ts`: pure operation-to-diff grouping with stable labels.
- `frontend/console/src/components/v5/StageCanvas.vue`: Stage topology and coverage/status badges.
- `frontend/console/src/components/v5/StageInspector.vue`: selected Stage summary and embedded ActionFlow.
- `frontend/console/src/components/v5/ActionFlowCanvas.vue`: Action topology within one Stage.
- `frontend/console/src/components/v5/ActionContractInspector.vue`: input, standard output, acceptance, failure, data, and risk contract sections.
- `frontend/console/src/components/v5/PatchDiffPanel.vue`: Workflow/StageFlow candidate operations, validation results, confirm/reject actions.
- `frontend/console/src/components/v5/CoverageBadge.vue`: frozen coverage outcome rendering.
- `frontend/console/src/components/v5/BuildReviewPanel.vue`: Human-first Binding and release/snapshot review.
- `frontend/console/src/components/v5/HumanWorkTask.vue`: `ACTION_WORK` claim, schema form, submit, and revision feedback.
- `frontend/console/src/components/v5/HumanGateTask.vue`: `GATE_DECISION` choices and route consequence.
- `frontend/console/src/components/v5/RuntimeDebugger.vue`: Stage/Action timeline, attempts, locked dependencies, governance, validators, and checkpoints.
- `frontend/console/src/pages/V5WorkflowPage.vue`: responsive composition and narrow-screen pane navigation.
- `frontend/console/src/pages/HumanTasksPage.vue`: replace V4 task data path and dispatch to the two V5 task components.
- `frontend/console/src/App.vue`: add the V5 workflow section and route the existing shell to V5 pages.
- `frontend/console/src/i18n/locales/zh-CN.json`, `frontend/console/src/i18n/locales/en-US.json`: complete V5 labels and status copy.
- `frontend/console/src/styles.css`: responsive layout, status tokens, focus styles, and mobile pane behavior.
- `frontend/console/tests/fixtures/v5/single-action-human-workflow.v5.json`: byte-for-byte P2 single-Action fixture copy.
- `frontend/console/tests/fixtures/v5/multi-action-human-workflow.v5.json`: byte-for-byte P2 two-Stage/three-Action fixture copy.
- `frontend/console/tests/fixtures/v5/human-gate-workflow.v5.json`: byte-for-byte P2 explicit-gate fixture copy.
- `frontend/console/tests/fixtures/v5/multi-action-human-build-candidate.v5.json`: byte-for-byte P3 candidate fixture copy.
- `frontend/console/tests/fixtures/v5/multi-action-human-snapshot.v5.json`: byte-for-byte P3 Snapshot fixture copy.
- `frontend/console/tests/fixtures/v5/multi-action-human-release.v5.json`: byte-for-byte P3 Release fixture copy.
- `frontend/console/tests/v5-*.test.ts`: focused adapter, API, store, and component tests.
- `frontend/console/tests/e2e/v5-console.spec.ts`: fixture-backed desktop/mobile interaction smoke test; P7 adds real-API E2E.
- `frontend/console/tests/fixtures/v5/manifest.json`: P6 manifest with schema version, canonical hashes, Foundation Commit, and producer plan.

### Task 1: Generated Contract Boundary And Frozen Fixture Adapter

**Files:**
- Create: `frontend/console/src/v5/contracts.ts`
- Create: `frontend/console/src/v5/api.ts`
- Create: `frontend/console/src/mock/v5-api.ts`
- Create: `frontend/console/tests/v5-api.test.ts`
- Create: `frontend/console/tests/fixtures/v5/manifest.json`
- Copy without modification: `frontend/console/tests/fixtures/v5/single-action-human-workflow.v5.json`
- Copy without modification: `frontend/console/tests/fixtures/v5/multi-action-human-workflow.v5.json`
- Copy without modification: `frontend/console/tests/fixtures/v5/human-gate-workflow.v5.json`
- Copy without modification: `frontend/console/tests/fixtures/v5/multi-action-human-build-candidate.v5.json`
- Copy without modification: `frontend/console/tests/fixtures/v5/multi-action-human-snapshot.v5.json`
- Copy without modification: `frontend/console/tests/fixtures/v5/multi-action-human-release.v5.json`

**Interfaces:**
- Consumes: `WorkflowRevision`, `WorkflowCandidateView`, `StageFlowCandidateView`, `WorkflowBuildCandidate`, `ExecutionBindingProposal`, `ActionExecutionPlan`, `ExecutionPlanSnapshot`, `HumanTaskV5`, and `RuntimeDebuggerV5View` schemas from `frontend/console/src/generated/{algorithm-api,control-api,runtime-api}.ts` after the Foundation gate.
- Produces: `V5ConsoleApi` with `getRevision(workflowId, revision)`, `getCandidate(workflowId)`, `confirmCandidate(workflowId, candidateId, body)`, `rejectCandidate(workflowId, candidateId, body)`, `getBuildCandidate(id)`, `getBuildReview(id)`, `confirmBuildCandidate(id, body)`, `listHumanTasks(scope)`, `claimTask(id, expectedVersion)`, `submitTask(id, body)`, and `getRunDebugger(runId)`.

- [ ] **Step 1: Write the failing generated-boundary test**

```ts
import { describe, expect, it } from 'vitest'
import { createFixtureV5ConsoleApi } from '../src/mock/v5-api'

describe('V5ConsoleApi fixture adapter', () => {
  it('returns the frozen two-Stage, three-Action revision without a Catalog', async () => {
    const api = createFixtureV5ConsoleApi()
    const revision = await api.getRevision('human-review', 1)
    const stages = revision.graph.nodes.filter((node) => node.kind === 'STAGE')
    expect(stages).toHaveLength(2)
    expect(stages.flatMap((node) => node.stage.flow.actions)).toHaveLength(3)
    expect(JSON.stringify(revision)).not.toContain('capability_catalog')
  })
})
```

- [ ] **Step 2: Run the test and verify the missing module failure**

Run: `cd frontend/console && npm run test -- --run tests/v5-api.test.ts`

Expected: FAIL with `Cannot find module '../src/mock/v5-api'`.

- [ ] **Step 3: Add generated aliases and the exact API boundary**

```ts
import type { components as algorithm } from '../generated/algorithm-api'
import type { components as control } from '../generated/control-api'
import type { components as runtime } from '../generated/runtime-api'

export type WorkflowRevision = algorithm['schemas']['WorkflowRevision']
export type WorkflowCandidateView = algorithm['schemas']['WorkflowCandidateView']
export type StageFlowCandidateView = algorithm['schemas']['StageFlowCandidateView']
export type WorkflowBuildCandidate = control['schemas']['WorkflowBuildCandidate']
export type ActionExecutionPlan = control['schemas']['ActionExecutionPlan']
export type ExecutionPlanSnapshot = control['schemas']['ExecutionPlanSnapshot']
export type HumanTaskV5 = runtime['schemas']['HumanTaskV5']
export type RuntimeDebuggerV5View = runtime['schemas']['RuntimeDebuggerV5View']
```

Define the exact methods listed in **Interfaces** without choosing HTTP paths in P6, and make the fixture adapter deep-clone values before returning them so tests cannot mutate frozen fixtures. Verify each copied fixture against its source entry in `tests/fixtures/top_down_v5/p2/manifest.json`, `tests/fixtures/top_down_v5/p3/manifest.json`, or `contracts/fixtures/v5/foundation-manifest.json`; also require the P4 manifest to name the same `foundation_commit` as `contracts/foundation/v5-foundation.json`. Throw `FixtureIntegrityError` on any mismatch. If any generated alias above is absent, add a focused failing Foundation reproduction and stop Task 1.

- [ ] **Step 4: Run API and generated-drift checks**

Run: `make v5-foundation-check && (cd frontend/console && npm run test -- --run tests/v5-api.test.ts && npm run typecheck) && git diff --exit-code -- frontend/console/src/generated`

Expected: PASS; the final command prints no diff and exits 0.

- [ ] **Step 5: Commit the boundary**

```bash
git add frontend/console/src/v5 frontend/console/src/mock/v5-api.ts frontend/console/tests/v5-api.test.ts frontend/console/tests/fixtures/v5
git commit -m "feat(console): add typed V5 API boundary"
```

### Task 2: Stage And ActionFlow Projections

**Files:**
- Create: `frontend/console/src/adapters/v5-stage-graph.ts`
- Create: `frontend/console/tests/v5-stage-graph.test.ts`

**Interfaces:**
- Consumes: generated `WorkflowGraphV5`, `StageDefinition`, and `StageFlowSpec` aliases from Task 1.
- Produces: `toStageFlow(graph): { nodes: Node[]; edges: Edge[] }` and `toActionFlow(stage): { nodes: Node[]; edges: Edge[] }`; node data includes only IDs, labels, frozen status, and coverage.

- [ ] **Step 1: Write projection tests for Stage and Action boundaries**

```ts
it('projects Stage topology separately from selected Stage ActionFlow', () => {
  const stageGraph = toStageFlow(workflow.graph)
  const firstStage = workflow.graph.nodes.find((node) => node.kind === 'STAGE')!.stage
  const actionGraph = toActionFlow(firstStage)
  expect(stageGraph.nodes.map((node) => node.id)).toEqual(['intake', 'review'])
  expect(actionGraph.nodes.map((node) => node.id)).toEqual(['collect', 'assess'])
  expect(stageGraph.nodes.some((node) => node.id === 'collect')).toBe(false)
})

it('keeps HUMAN_GATE visible but excludes HumanProvider from topology', () => {
  expect(toStageFlow(gateWorkflow.graph).nodes.some((node) => node.data.kind === 'HUMAN_GATE')).toBe(true)
  expect(JSON.stringify(toStageFlow(gateWorkflow.graph))).not.toContain('human.task-center')
})
```

- [ ] **Step 2: Run the adapter tests and verify failure**

Run: `cd frontend/console && npm run test -- --run tests/v5-stage-graph.test.ts`

Expected: FAIL because `v5-stage-graph.ts` does not exist.

- [ ] **Step 3: Implement deterministic ELK-ready projections**

Use IDs from the contract, map explicit control/data edges only, sort nodes and edges by source order plus ID, and expose `parentStageId` only in Action node data. Do not flatten Actions into the Stage canvas and do not synthesize edges from display order.

- [ ] **Step 4: Run focused tests**

Run: `cd frontend/console && npm run test -- --run tests/v5-stage-graph.test.ts`

Expected: PASS with both Stage/Action separation and gate/provider distinction proven.

- [ ] **Step 5: Commit the projections**

```bash
git add frontend/console/src/adapters/v5-stage-graph.ts frontend/console/tests/v5-stage-graph.test.ts
git commit -m "feat(console): project V5 stage and action flows"
```

### Task 3: Authoring Store, Stage Canvas, And Contract Inspector

**Files:**
- Create: `frontend/console/src/stores/v5-authoring.ts`
- Create: `frontend/console/src/components/v5/StageCanvas.vue`
- Create: `frontend/console/src/components/v5/ActionFlowCanvas.vue`
- Create: `frontend/console/src/components/v5/StageInspector.vue`
- Create: `frontend/console/src/components/v5/ActionContractInspector.vue`
- Create: `frontend/console/tests/v5-authoring.test.ts`
- Create: `frontend/console/tests/v5-stage-inspector.test.ts`

**Interfaces:**
- Consumes: `V5ConsoleApi`, `toStageFlow`, `toActionFlow`, generated `ActionContract`, and frozen contract statuses.
- Produces: `useV5AuthoringStore(api)` with `loadRevision`, `selectStage`, `selectAction`, `revision`, `selectedStage`, and `selectedAction`; component emits `select-stage` and `select-action` with stable IDs.

- [ ] **Step 1: Write failing selection and contract tests**

```ts
it('opens a Stage ActionFlow and shows all contract dimensions', async () => {
  const stage = workflow.graph.nodes.find((node) => node.kind === 'STAGE')!.stage
  const wrapper = mount(StageInspector, { props: { stage } })
  await wrapper.get('[data-action-id="collect"]').trigger('click')
  expect(wrapper.text()).toContain('标准输出')
  expect(wrapper.text()).toContain('验收规则')
  expect(wrapper.text()).toContain('失败语义')
  expect(wrapper.text()).toContain('数据分类')
  expect(wrapper.text()).not.toContain('选择 Provider')
})
```

- [ ] **Step 2: Run focused tests and verify failure**

Run: `cd frontend/console && npm run test -- --run tests/v5-authoring.test.ts tests/v5-stage-inspector.test.ts`

Expected: FAIL with missing store/components.

- [ ] **Step 3: Implement the store and accessible canvases**

Render Stage cards with `button` semantics and `aria-pressed`; render ActionFlow inside the inspector, not as a second global graph. The contract inspector renders JSON Schema property name/type/required rows and acceptance/failure/data/risk lists directly from generated fields. Never infer provider suitability in the client.

- [ ] **Step 4: Run component tests and typecheck**

Run: `cd frontend/console && npm run test -- --run tests/v5-authoring.test.ts tests/v5-stage-inspector.test.ts && npm run typecheck`

Expected: PASS with no TypeScript errors.

- [ ] **Step 5: Commit the authoring view**

```bash
git add frontend/console/src/stores/v5-authoring.ts frontend/console/src/components/v5 frontend/console/tests/v5-authoring.test.ts frontend/console/tests/v5-stage-inspector.test.ts
git commit -m "feat(console): add V5 stage authoring canvas"
```

### Task 4: Candidate Diff, Validation, And Immutable Confirmation

**Files:**
- Create: `frontend/console/src/adapters/v5-diff.ts`
- Create: `frontend/console/src/components/v5/PatchDiffPanel.vue`
- Create: `frontend/console/tests/v5-patch-diff.test.ts`
- Modify: `frontend/console/src/stores/v5-authoring.ts`

**Interfaces:**
- Consumes: generated Workflow/StageFlow Patch operations, `base_revision`, `base_content_sha256`, `content_sha256`, schema and semantic validation results.
- Produces: `groupPatchDiff(candidate): PatchDiffGroup[]`, `confirmCandidate()`, and `rejectCandidate()`; confirmation body is exactly `{ base_revision, base_content_sha256, patch_content_sha256 }` from the loaded candidate, while rejection is exactly `{ reason }`.

- [ ] **Step 1: Write stale-candidate and validation tests**

```ts
it('disables confirmation until both validators pass and preserves hash inputs', async () => {
  const store = useV5AuthoringStore(createFixtureV5ConsoleApi({ semanticValid: false }))
  await store.loadCandidate('session-1')
  expect(store.canConfirmCandidate).toBe(false)
  expect(store.candidate?.base_revision).toBe(1)
  expect(store.candidate?.pending_patch.content_sha256).toMatch(/^[a-f0-9]{64}$/)
})
```

- [ ] **Step 2: Run tests and verify failure**

Run: `cd frontend/console && npm run test -- --run tests/v5-patch-diff.test.ts`

Expected: FAIL because `groupPatchDiff` and candidate store actions are absent.

- [ ] **Step 3: Implement operation groups and confirmation behavior**

Group by `WORKFLOW_TOPOLOGY`, `STAGE_BOUNDARY`, `ACTION_FLOW`, and `ACTION_CONTRACT`; show before/after values and validator issue paths. On HTTP 409, retain the diff, mark it stale, disable confirmation, and require reload. On success, replace the displayed revision with the returned immutable revision and clear the candidate.

- [ ] **Step 4: Run tests**

Run: `cd frontend/console && npm run test -- --run tests/v5-patch-diff.test.ts tests/v5-authoring.test.ts`

Expected: PASS, including a fixture-backed 409 test proving no local revision mutation.

- [ ] **Step 5: Commit candidate review**

```bash
git add frontend/console/src/adapters/v5-diff.ts frontend/console/src/components/v5/PatchDiffPanel.vue frontend/console/src/stores/v5-authoring.ts frontend/console/tests/v5-patch-diff.test.ts frontend/console/tests/v5-authoring.test.ts
git commit -m "feat(console): review and confirm V5 patches"
```

### Task 5: Coverage Badges And Human-First Build Review

**Files:**
- Create: `frontend/console/src/stores/v5-build.ts`
- Create: `frontend/console/src/components/v5/CoverageBadge.vue`
- Create: `frontend/console/src/components/v5/BuildReviewPanel.vue`
- Create: `frontend/console/tests/v5-build-review.test.ts`

**Interfaces:**
- Consumes: generated build candidate, Binding proposal, Action execution strategy, coverage outcome, release validation, and snapshot locked-reference types.
- Produces: `useV5BuildStore(api)` and badges for `HUMAN_COVERED`, `AUTOMATION_COVERED`, `AGENT_COVERED`, `GAP`, and `POLICY_BLOCKED`; build confirmation sends frozen `ConfirmWorkflowBuildCandidateRequest { candidate_id, candidate_content_hash }` unchanged.

- [ ] **Step 1: Write the Human-only and policy-block tests**

```ts
it('allows a fully Human-covered build and never treats a gate as HumanProvider work', async () => {
  const wrapper = mount(BuildReviewPanel, { props: { review: humanOnlyReview } })
  expect(wrapper.findAll('[data-coverage="HUMAN_COVERED"]')).toHaveLength(3)
  expect(wrapper.text()).toContain('HUMAN_PRIMARY')
  expect(wrapper.find('[data-node-kind="HUMAN_GATE"]').text()).toContain('业务决策')
  expect(wrapper.get('[data-confirm-build]').attributes('disabled')).toBeUndefined()
})

it('blocks confirmation for POLICY_BLOCKED', () => {
  expect(mount(BuildReviewPanel, { props: { review: blockedReview } })
    .get('[data-confirm-build]').attributes('disabled')).toBeDefined()
})
```

- [ ] **Step 2: Run tests and verify failure**

Run: `cd frontend/console && npm run test -- --run tests/v5-build-review.test.ts`

Expected: FAIL because build review components do not exist.

- [ ] **Step 3: Implement locked review rows**

Show Action Contract hash, strategy, Human template reference, candidate order, fallback, validators, and release errors. Display automatic references only when present in the proposal; do not add a Catalog picker. `GAP` is informational when Human coverage exists; `POLICY_BLOCKED` is always blocking.

- [ ] **Step 4: Run focused tests and typecheck**

Run: `cd frontend/console && npm run test -- --run tests/v5-build-review.test.ts && npm run typecheck`

Expected: PASS.

- [ ] **Step 5: Commit build review**

```bash
git add frontend/console/src/stores/v5-build.ts frontend/console/src/components/v5/CoverageBadge.vue frontend/console/src/components/v5/BuildReviewPanel.vue frontend/console/tests/v5-build-review.test.ts
git commit -m "feat(console): add human-first build review"
```

### Task 6: Distinct Action Work And Gate Decision Tasks

**Files:**
- Create: `frontend/console/src/stores/v5-tasks.ts`
- Create: `frontend/console/src/components/v5/HumanWorkTask.vue`
- Create: `frontend/console/src/components/v5/HumanGateTask.vue`
- Modify: `frontend/console/src/pages/HumanTasksPage.vue`
- Create: `frontend/console/tests/v5-human-tasks.test.ts`

**Interfaces:**
- Consumes: generated `HumanTaskV5.kind: "ACTION_WORK" | "GATE_DECISION"`, optimistic `version`, output UI schema, Action standard output schema, gate choices, and frozen task statuses.
- Produces: work submission `{ submission_id, output, attachment_ids }` and gate submission `{ decision_id, selected_route, comment }`, each sent through distinct `V5ConsoleApi` methods.

- [ ] **Step 1: Write tests proving the semantic distinction**

```ts
it.each([
  ['ACTION_WORK', HumanWorkTask, '提交标准输出'],
  ['GATE_DECISION', HumanGateTask, '确认业务路线'],
] as const)('renders %s with its own form', (kind, component, label) => {
  const task = tasks.find((item) => item.kind === kind)!
  const wrapper = mount(component, { props: { task } })
  expect(wrapper.get('button[type="submit"]').text()).toContain(label)
})
```

- [ ] **Step 2: Run tests and verify failure**

Run: `cd frontend/console && npm run test -- --run tests/v5-human-tasks.test.ts`

Expected: FAIL with missing V5 task components.

- [ ] **Step 3: Implement claim, submit, revision, and conflict flows**

For work, render fields from `output_ui_schema` while validating against the locked Action output schema; retain rejected output and show validator paths on `NEEDS_REVISION`. For gates, render only server-provided choices and route consequences. A 409 reloads the task and does not replay a stale submission; duplicate submission IDs show the persisted result.

- [ ] **Step 4: Run focused tests**

Run: `cd frontend/console && npm run test -- --run tests/v5-human-tasks.test.ts`

Expected: PASS for claim, work revision/resubmit, gate decision, and stale-version conflict cases.

- [ ] **Step 5: Commit task center changes**

```bash
git add frontend/console/src/stores/v5-tasks.ts frontend/console/src/components/v5/HumanWorkTask.vue frontend/console/src/components/v5/HumanGateTask.vue frontend/console/src/pages/HumanTasksPage.vue frontend/console/tests/v5-human-tasks.test.ts
git commit -m "feat(console): distinguish work and gate tasks"
```

### Task 7: Snapshot-Bound Runtime Debugger

**Files:**
- Create: `frontend/console/src/stores/v5-debugger.ts`
- Create: `frontend/console/src/components/v5/RuntimeDebugger.vue`
- Create: `frontend/console/tests/v5-debugger.test.ts`

**Interfaces:**
- Consumes: generated `RuntimeDebuggerV5View`, ordered events, `ActionExecution`, `Invocation`, `GovernanceDecision`, validator result, `StageCheckpoint`, and Snapshot locked candidates.
- Produces: cursor-deduplicated timeline keyed by `(run_id, sequence)`, selected Action attempt view, checkpoint diff, and redacted locked-dependency panel.

- [ ] **Step 1: Write event ordering and locked-candidate tests**

```ts
it('deduplicates replayed events and shows only Snapshot candidates', async () => {
  const store = useV5DebuggerStore(createFixtureV5ConsoleApi())
  await store.attach('run-human-only')
  await store.accept(store.events[1])
  expect(store.events.map((event) => event.sequence)).toEqual([1, 2, 3, 4])
  expect(store.lockedCandidateIds).toEqual(['human-template-review@1'])
  expect(JSON.stringify(store.debugger)).not.toContain('catalog_candidates')
})
```

- [ ] **Step 2: Run the debugger test and verify failure**

Run: `cd frontend/console && npm run test -- --run tests/v5-debugger.test.ts`

Expected: FAIL with missing V5 debugger store.

- [ ] **Step 3: Implement debugger projections**

Show Stage and Action states, strategy, task/invocation attempts, governance allow/deny reasons, Action/Stage validator outcomes, checkpoint output references, and resume location. Redact values marked by the API and never render Secret/credential fields. Governance denial appears before fallback and cannot expose a retry-as-human control unless the locked strategy explicitly contains that Human candidate and the decision is not `POLICY_BLOCKED`.

- [ ] **Step 4: Run tests**

Run: `cd frontend/console && npm run test -- --run tests/v5-debugger.test.ts`

Expected: PASS for out-of-order replay, policy denial, revision loop, checkpoint selection, and redaction.

- [ ] **Step 5: Commit debugger**

```bash
git add frontend/console/src/stores/v5-debugger.ts frontend/console/src/components/v5/RuntimeDebugger.vue frontend/console/tests/v5-debugger.test.ts
git commit -m "feat(console): add snapshot-bound V5 debugger"
```

### Task 8: Responsive Page Composition, Localization, And Browser Verification

**Files:**
- Create: `frontend/console/src/pages/V5WorkflowPage.vue`
- Modify: `frontend/console/src/App.vue`
- Modify: `frontend/console/src/components/shell/ConversationSidebar.vue`
- Modify: `frontend/console/src/i18n/locales/zh-CN.json`
- Modify: `frontend/console/src/i18n/locales/en-US.json`
- Modify: `frontend/console/src/styles.css`
- Create: `frontend/console/tests/v5-workflow-page.test.ts`
- Create: `frontend/console/tests/e2e/v5-console.spec.ts`

**Interfaces:**
- Consumes: all P6 stores/components and the fixture adapter selected only by test injection.
- Produces: shell section `v5-workflow`, desktop split panes, mobile `canvas | inspector | review | runtime` tabs, and stable selectors used by P7 real-API E2E.

- [ ] **Step 1: Write page and mobile browser tests**

```ts
test('reviews the candidate and debugger at mobile width', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/?fixture=v5-human-only')
  await page.getByRole('button', { name: '审查变更' }).click()
  await expect(page.getByText('2 个 Stage / 3 个 Action')).toBeVisible()
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= 390)).toBe(true)
})
```

- [ ] **Step 2: Run tests and verify failure**

Run: `cd frontend/console && npm run test -- --run tests/v5-workflow-page.test.ts && npm run test:e2e -- tests/e2e/v5-console.spec.ts`

Expected: FAIL because `V5WorkflowPage.vue` and the route/section do not exist.

- [ ] **Step 3: Compose the page and responsive styles**

At `min-width: 960px`, use canvas plus a 400px inspector/review rail. Below 960px, keep one pane visible with a sticky tab bar, preserve task submit actions above the safe-area inset, and cap graph height to available viewport space. Add every V5 key to both locale files and assert no raw enum leaks into user-facing copy.

- [ ] **Step 4: Run complete P6 verification**

Run: `(cd frontend/console && npm run typecheck && npm run test && npm run build && npm run test:e2e -- tests/e2e/v5-console.spec.ts) && git diff --exit-code -- frontend/console/src/generated`

Expected: all commands PASS; Vite emits `dist/`; generated declarations remain unchanged; Playwright passes at 1280x800 and 390x844.

- [ ] **Step 5: Commit the responsive console**

```bash
git add frontend/console/src/App.vue frontend/console/src/components/shell/ConversationSidebar.vue frontend/console/src/pages/V5WorkflowPage.vue frontend/console/src/i18n frontend/console/src/styles.css frontend/console/tests/v5-workflow-page.test.ts frontend/console/tests/e2e/v5-console.spec.ts
git commit -m "feat(console): complete responsive V5 console"
```

## Focused Verification

Run from repository root:

```bash
FOUNDATION_COMMIT="$(jq -r .foundation_commit contracts/foundation/v5-foundation.json)"
PROHIBITED='^(contracts/python/agent_contracts/|contracts/schemas/|contracts/openapi/|backend/packages/agent_sdk/src/agent_sdk/db/v5_models.py$|algorithm/services/algorithm_api/src/algorithm_api/v5_models.py$|backend/migrations/|algorithm/migrations/|frontend/console/src/generated/)'
test -z "$(git diff --name-only "$FOUNDATION_COMMIT"...HEAD | grep -E "$PROHIBITED")"
test -z "$(git diff --name-only | grep -E "$PROHIBITED")"
(cd frontend/console && npm run typecheck && npm run test && npm run build && npm run test:e2e -- tests/e2e/v5-console.spec.ts)
git diff --exit-code -- frontend/console/src/generated
```

Expected: prohibited-path count is `0`; typecheck, Vitest, production build, and fixture-backed Playwright pass; generated files have no diff.

## Completion Criteria

- Stage topology and a selected Stage's ActionFlow remain distinct on desktop and mobile.
- Candidate diff exposes exact operations, hashes, schema/semantic results, stale handling, explicit confirm, and reject.
- Action Contract input, standard output, acceptance, failure, data, and risk are inspectable without Provider authoring controls.
- Coverage badges and Build Review correctly permit Human-only releases and block `POLICY_BLOCKED`.
- `ACTION_WORK` and `GATE_DECISION` use different components, payloads, labels, and outcomes.
- Runtime Debugger is ordered, deduplicated, redacted, and limited to Snapshot-locked dependencies.
- P6 publishes its fixture manifest and stable selectors; P7 can switch the same stores from fixture to HTTP without changing UI contracts.
- No public contract, ORM, migration, OpenAPI, JSON Schema, generated TypeScript, event enum, or error enum changed.
