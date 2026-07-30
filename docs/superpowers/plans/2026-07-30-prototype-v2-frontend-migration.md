# PAMI Prototype V2 Frontend Migration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the current V2 console UI with the complete `producprototype origin/v1.1` product shell while keeping the real V2 conversation, plan, Graph IR, sandbox, release, and runtime data flow.

**Architecture:** The migrated prototype components remain presentation-only. Pinia stores own real session and execution state, adapters convert V2 contracts into view models, and a separate in-memory MockAssetStore supplies pages without backend APIs. The old V2 page is removed after the new shell passes integration tests.

**Tech Stack:** Vue 3.5, TypeScript 5.8, Pinia 3, Vue Flow 1.48, Lucide Vue, Vite 7, Vitest 3, Vue Test Utils, Playwright, Docker Compose.

## Global Constraints

- `producprototype origin/v1.1` is the sole visual and information-architecture reference.
- Real V2 APIs remain the source of truth for Agent Session, Plan Review, Workflow Draft, Sandbox Run, Release, and Workflow Run.
- Project, template, catalog-management, version-history, and historical-run pages use explicitly labelled in-memory demo data.
- No `localStorage` or `sessionStorage`.
- No V2 backend, algorithm, contract, database, or runtime changes.
- No legacy UI route or feature flag remains after migration.
- Graph topology is read-only; dragging changes only in-memory layout coordinates.
- A real Workflow Draft is not shown before the user confirms an executable plan.
- Final verification rebuilds only the `web` Compose service unless dependency inspection proves another service changed.

---

## Target File Map

```text
frontend/console/src/
├── App.vue                              # Product shell and page switching
├── main.ts                              # Pinia bootstrap and global styles
├── api.ts                               # Existing HTTP/SSE transport retained
├── types.ts                             # Existing V2 contracts plus frontend view models
├── styles.css                           # Prototype visual system, migrated verbatim then typed-page additions
├── adapters/
│   ├── plan-view.ts                     # AgentPlanReviewV2 -> conversation plan card
│   ├── runtime-events.ts                # Runtime event deduplication and view projection
│   └── workflow-graph.ts                # WorkflowGraphV2 -> Vue Flow nodes and edges
├── stores/
│   ├── session.ts                       # Existing authentication store
│   ├── agent-creation.ts                # Real V2 creation, sandbox, release and run state
│   └── mock-assets.ts                   # In-memory prototype pages and source isolation
├── mock/
│   └── assets.ts                        # Typed version of prototype mock/data.js
├── components/
│   ├── shell/ConversationSidebar.vue
│   ├── conversation/ChatWorkspace.vue
│   ├── conversation/ClarificationCard.vue
│   ├── conversation/PlanReviewCard.vue
│   ├── conversation/PromptComposer.vue
│   ├── workflow/WorkflowPanel.vue
│   ├── workflow/WorkflowNode.vue
│   ├── workflow/NodeInspector.vue
│   ├── sandbox/TestDrawer.vue
│   └── assets/*.vue
└── pages/
    ├── AgentCreationPage.vue
    ├── MyAgentsPage.vue
    ├── ProjectsPage.vue
    ├── TemplatesPage.vue
    ├── CapabilitiesPage.vue
    ├── VersionsPage.vue
    └── RunRecordsPage.vue
```

## Task 1: Migrate the Prototype Shell and Demo Asset Pages

**Files:**
- Modify: `frontend/console/package.json`
- Modify: `frontend/console/package-lock.json`
- Modify: `frontend/console/src/main.ts`
- Modify: `frontend/console/src/styles.css`
- Create: `frontend/console/src/mock/assets.ts`
- Create: `frontend/console/src/stores/mock-assets.ts`
- Create: `frontend/console/src/components/shell/ConversationSidebar.vue`
- Create: `frontend/console/src/components/conversation/PromptComposer.vue`
- Create: `frontend/console/src/components/assets/MyAgents.vue`
- Create: `frontend/console/src/components/assets/Projects.vue`
- Create: `frontend/console/src/components/assets/AgentTemplates.vue`
- Create: `frontend/console/src/components/assets/AtomicCapabilities.vue`
- Create: `frontend/console/src/components/assets/AgentVersions.vue`
- Create: `frontend/console/src/components/assets/ApplicationRunRecords.vue`
- Create: `frontend/console/src/pages/MyAgentsPage.vue`
- Create: `frontend/console/src/pages/ProjectsPage.vue`
- Create: `frontend/console/src/pages/TemplatesPage.vue`
- Create: `frontend/console/src/pages/CapabilitiesPage.vue`
- Create: `frontend/console/src/pages/VersionsPage.vue`
- Create: `frontend/console/src/pages/RunRecordsPage.vue`
- Test: `frontend/console/tests/mock-assets.test.ts`
- Test: `frontend/console/tests/sidebar-navigation.test.ts`

**Interfaces:**
- Produces: `AssetSource = 'mock' | 'v2'` and typed `ProjectAsset`, `AgentAsset`, `AgentTemplateAsset`, `VersionAsset`, `RunRecordAsset`.
- Produces: `useMockAssetsStore()` with `projects`, `agents`, `templates`, `recentActivities`, `openAgent(id)`, and `addV2Projection(projection)`.
- Consumes later: every management page and the App shell navigation.

- [ ] **Step 1: Add failing source-isolation and navigation tests**

```ts
it('never treats demo agents as executable V2 assets', () => {
  const store = useMockAssetsStore()
  expect(store.agents.every((agent) => agent.source === 'mock')).toBe(true)
  expect(store.canExecute(store.agents[0].id)).toBe(false)
})

it('emits the requested page from the prototype sidebar', async () => {
  const wrapper = mount(ConversationSidebar, { props: { activeSection: 'chat' } })
  await wrapper.get('[data-section="templates"]').trigger('click')
  expect(wrapper.emitted('navigate')?.[0]).toEqual(['templates'])
})
```

- [ ] **Step 2: Run the tests and verify they fail**

Run: `cd frontend/console && npm test -- --run tests/mock-assets.test.ts tests/sidebar-navigation.test.ts`

Expected: FAIL because the typed store and migrated sidebar do not exist.

- [ ] **Step 3: Add Lucide and migrate typed demo data**

Run: `cd frontend/console && npm install lucide-vue-next@^0.468.0`

Define source-aware assets in `mock/assets.ts`:

```ts
export type AssetSource = 'mock' | 'v2'

export interface AgentAsset {
  id: string
  source: AssetSource
  name: string
  description: string
  projectId: string
  version: string
  status: 'running' | 'testing' | 'draft'
  appStatus: string
  updatedAt: string
}
```

Port the prototype data with `mock-` IDs and `source: 'mock'` on every record.

- [ ] **Step 4: Port the prototype shell components and global visual system**

Use `git -C /home/zhongnan/workspace/producprototype show origin/v1.1:<path>` as the source. Convert every `<script setup>` block to `<script setup lang="ts">`, replace implicit objects with the interfaces above, and add stable `data-section` attributes to sidebar navigation buttons.

- [ ] **Step 5: Implement the isolated MockAssetStore**

```ts
export const useMockAssetsStore = defineStore('mock-assets', () => {
  const agents = ref<AgentAsset[]>(mockAgents.map((item) => ({ ...item })))
  function canExecute(id: string): boolean {
    return agents.value.some((item) => item.id === id && item.source === 'v2')
  }
  function addV2Projection(agent: AgentAsset): void {
    if (agent.source !== 'v2') throw new Error('V2 projection must use source=v2')
    agents.value = [agent, ...agents.value.filter((item) => item.id !== agent.id)]
  }
  return { agents, projects, templates, recentActivities, canExecute, addV2Projection }
})
```

- [ ] **Step 6: Run tests and typecheck**

Run: `cd frontend/console && npm test -- --run tests/mock-assets.test.ts tests/sidebar-navigation.test.ts && npm run typecheck`

Expected: PASS.

- [ ] **Step 7: Commit the shell and demo pages**

```bash
git add frontend/console/package.json frontend/console/package-lock.json frontend/console/src/styles.css frontend/console/src/mock frontend/console/src/stores/mock-assets.ts frontend/console/src/components/shell frontend/console/src/components/assets frontend/console/src/components/conversation/PromptComposer.vue frontend/console/src/pages frontend/console/tests/mock-assets.test.ts frontend/console/tests/sidebar-navigation.test.ts
git commit -m "feat(frontend): migrate prototype product shell"
```

## Task 2: Extract the Real V2 Agent Creation Store

**Files:**
- Create: `frontend/console/src/stores/agent-creation.ts`
- Modify: `frontend/console/src/types.ts`
- Test: `frontend/console/tests/agent-creation-store.test.ts`
- Reference: `frontend/console/src/AgentCreationApp.vue`

**Interfaces:**
- Produces: `useAgentCreationStore()`.
- Produces actions: `sendMessage(message)`, `submitDecision(value)`, `confirmPlan()`, `runSandbox(input)`, `release(version)`, `startRun(input)`, `resumeRun(payload)`, `refreshSession()`.
- Produces state: `session`, `busy`, `streamingReply`, `streamingStage`, `pendingUserMessage`, `composerDraft`, `error`, `productionRun`.
- Consumes: existing `api`, `post`, `postEventStream`, `newIdempotencyKey`, and V2 contract types.

- [ ] **Step 1: Write failing store tests for streaming completion and retry preservation**

```ts
it('only commits the server session on session.completed', async () => {
  mockEventStream([
    { event: 'assistant.delta', data: { message_id: 'm1', delta: '正在规划' } },
    { event: 'session.completed', data: { session: readySession } },
  ])
  const store = useAgentCreationStore()
  await store.sendMessage('创建文献助手')
  expect(store.session).toEqual(readySession)
  expect(store.streamingReply).toBe('')
})

it('keeps the draft and idempotency envelope after an SSE failure', async () => {
  mockEventStreamFailure(new Error('offline'))
  const store = useAgentCreationStore()
  await store.sendMessage('创建文献助手')
  expect(store.composerDraft).toBe('创建文献助手')
  expect(store.retryEnvelope?.message).toBe('创建文献助手')
})
```

- [ ] **Step 2: Run the store tests and verify they fail**

Run: `cd frontend/console && npm test -- --run tests/agent-creation-store.test.ts`

Expected: FAIL because `useAgentCreationStore` does not exist.

- [ ] **Step 3: Move orchestration logic out of AgentCreationApp**

Implement the store with a single `applyStreamEvent` reducer:

```ts
function applyStreamEvent(envelope: AgentSessionStreamEventV2): void {
  if (envelope.event === 'session.status' && 'label' in envelope.data) {
    streamingStage.value = envelope.data.label
  } else if (envelope.event === 'assistant.delta' && 'delta' in envelope.data) {
    streamingStage.value = ''
    streamingReply.value += envelope.data.delta
  } else if (envelope.event === 'session.completed' && 'session' in envelope.data) {
    session.value = envelope.data.session
    resetTransientStreamState()
  } else if (envelope.event === 'session.error' && 'detail' in envelope.data) {
    throw new Error(envelope.data.detail)
  }
}
```

Keep `composerDraft` independent from the submitted message so typing during analysis is not cleared by stream completion.

- [ ] **Step 4: Move decision, plan confirmation, sandbox, release and run calls**

Preserve exact current endpoint paths and `Idempotency-Key` behavior. Validate JSON inputs before network calls and reconnect EventSource from the last known event sequence.

- [ ] **Step 5: Run store tests, existing API tests and typecheck**

Run: `cd frontend/console && npm test -- --run tests/agent-creation-store.test.ts tests/api.test.ts tests/session.test.ts && npm run typecheck`

Expected: PASS.

- [ ] **Step 6: Commit the V2 state extraction**

```bash
git add frontend/console/src/stores/agent-creation.ts frontend/console/src/types.ts frontend/console/tests/agent-creation-store.test.ts
git commit -m "refactor(frontend): isolate V2 creation state"
```

## Task 3: Build the Real Conversation, Clarification and Plan Cards

**Files:**
- Create: `frontend/console/src/adapters/plan-view.ts`
- Create: `frontend/console/src/components/conversation/ChatWorkspace.vue`
- Create: `frontend/console/src/components/conversation/ClarificationCard.vue`
- Create: `frontend/console/src/components/conversation/PlanReviewCard.vue`
- Create: `frontend/console/src/pages/AgentCreationPage.vue`
- Test: `frontend/console/tests/conversation-workspace.test.ts`
- Test: `frontend/console/tests/plan-card.test.ts`

**Interfaces:**
- Consumes: `useAgentCreationStore()` from Task 2.
- Produces: `toPlanCard(review: AgentPlanReviewV2): PlanCardView`.
- Produces: `ChatWorkspace` events `toggle-feature` and `open-test`.
- Produces: the plan confirmation gate used by the Workflow panel.

- [ ] **Step 1: Write failing tests for clarification and plan gating**

```ts
it('renders one pending decision inside the conversation', () => {
  const wrapper = mount(ChatWorkspace, { global: { plugins: [testPinia] } })
  expect(wrapper.get('[data-testid="clarification-card"]').text()).toContain('最终必须交付')
})

it('does not expose confirm when the plan is not confirmable', () => {
  const wrapper = mount(PlanReviewCard, { props: { review: blockedReview, status: 'DRAFT' } })
  expect(wrapper.find('[data-testid="confirm-plan"]').exists()).toBe(false)
})

it('emits confirm for a ready plan', async () => {
  const wrapper = mount(PlanReviewCard, { props: { review: readyReview, status: 'READY' } })
  await wrapper.get('[data-testid="confirm-plan"]').trigger('click')
  expect(wrapper.emitted('confirm')).toHaveLength(1)
})
```

- [ ] **Step 2: Run tests and verify they fail**

Run: `cd frontend/console && npm test -- --run tests/conversation-workspace.test.ts tests/plan-card.test.ts`

Expected: FAIL because the new conversation components do not exist.

- [ ] **Step 3: Implement PlanCardView projection**

```ts
export interface PlanCardView {
  title: string
  summary: string
  stateLabel: string
  confirmable: boolean
  steps: Array<{ id: string; order: number; title: string; status: string; capability?: string }>
  question?: string
}
```

Do not mutate or synthesize plan status in the adapter; `confirmable` must come from the server review.

- [ ] **Step 4: Port ChatWorkspace visuals and connect the real store**

Render server messages, transient user message, streaming assistant message, `ClarificationCard`, and `PlanReviewCard` in chronological UI order. Keep the composer draft editable while `busy`, but prevent submit until the current turn completes.

- [ ] **Step 5: Implement AgentCreationPage workspace transitions**

Use `welcome` before a session exists and `builder` after the first message. Open the feature panel only when a confirmed session contains `draft`; plan cards stay in the conversation rather than the right panel.

- [ ] **Step 6: Run tests and typecheck**

Run: `cd frontend/console && npm test -- --run tests/conversation-workspace.test.ts tests/plan-card.test.ts && npm run typecheck`

Expected: PASS.

- [ ] **Step 7: Commit the real conversation**

```bash
git add frontend/console/src/adapters/plan-view.ts frontend/console/src/components/conversation frontend/console/src/pages/AgentCreationPage.vue frontend/console/tests/conversation-workspace.test.ts frontend/console/tests/plan-card.test.ts
git commit -m "feat(frontend): connect prototype chat to V2 planning"
```

## Task 4: Adapt Graph IR to a Read-Only Vue Flow Canvas

**Files:**
- Create: `frontend/console/src/adapters/workflow-graph.ts`
- Create: `frontend/console/src/components/workflow/WorkflowNode.vue`
- Create: `frontend/console/src/components/workflow/NodeInspector.vue`
- Create: `frontend/console/src/components/workflow/WorkflowPanel.vue`
- Test: `frontend/console/tests/workflow-graph-adapter.test.ts`
- Test: `frontend/console/tests/workflow-panel.test.ts`

**Interfaces:**
- Consumes: `WorkflowDraftV2`, `WorkflowNodeV2`, and graph edges from existing V2 types.
- Produces: `toFlowGraph(draft: WorkflowDraftV2): { nodes: Node[]; edges: Edge[] }`.
- Produces: `WorkflowPanel` events `open-test`, `release`, and `start-run`.

- [ ] **Step 1: Write failing adapter tests for real edges and deterministic layout**

```ts
it('maps Graph IR edges instead of array adjacency', () => {
  const result = toFlowGraph(branchingDraft)
  expect(result.edges.map((edge) => [edge.source, edge.target])).toEqual([
    ['start', 'router'], ['router', 'a'], ['router', 'b'], ['a', 'end'], ['b', 'end'],
  ])
})

it('keeps conditional labels and stable positions', () => {
  expect(toFlowGraph(branchingDraft)).toEqual(toFlowGraph(branchingDraft))
  expect(toFlowGraph(branchingDraft).edges.find((edge) => edge.id === 'edge-risk')?.label).toBe('高风险')
})
```

- [ ] **Step 2: Run the adapter tests and verify they fail**

Run: `cd frontend/console && npm test -- --run tests/workflow-graph-adapter.test.ts`

Expected: FAIL because `toFlowGraph` does not exist.

- [ ] **Step 3: Implement deterministic layered layout**

Compute indegrees from real edges, assign each node to the maximum predecessor layer, and place nodes in a layer with fixed `xGap = 230` and `yGap = 130`. Cycles or missing targets return a typed adapter error shown by the panel.

- [ ] **Step 4: Implement Vue Flow node and edge rendering**

Use the prototype node visual language, Lucide icons, Vue Flow handles, controls, and fit-view. Node dragging updates Vue Flow state only. Disable connection creation, deletion and keyboard topology edits.

- [ ] **Step 5: Implement node inspection**

Clicking a node opens `NodeInspector` with node ID, kind, capability ID/version, stage, input/output metadata, risk and validation information. Closing the inspector keeps canvas position.

- [ ] **Step 6: Run canvas tests and typecheck**

Run: `cd frontend/console && npm test -- --run tests/workflow-graph-adapter.test.ts tests/workflow-panel.test.ts && npm run typecheck`

Expected: PASS.

- [ ] **Step 7: Commit the Graph IR canvas**

```bash
git add frontend/console/src/adapters/workflow-graph.ts frontend/console/src/components/workflow frontend/console/tests/workflow-graph-adapter.test.ts frontend/console/tests/workflow-panel.test.ts
git commit -m "feat(frontend): render V2 Graph IR with Vue Flow"
```

## Task 5: Connect the Prototype Test Drawer to the Real Sandbox

**Files:**
- Create: `frontend/console/src/components/sandbox/TestDrawer.vue`
- Test: `frontend/console/tests/test-drawer.test.ts`

**Interfaces:**
- Consumes: `useAgentCreationStore().runSandbox(input)` and `session.sandbox_run`.
- Produces: visible run progress, node status, validation errors, and retry action.
- Emits: `close` only; closing does not cancel the server run.

- [ ] **Step 1: Write failing tests for real sandbox state**

```ts
it('renders server node runs without timer simulation', () => {
  const wrapper = mount(TestDrawer, { props: { open: true }, global: { plugins: [sandboxPinia] } })
  expect(wrapper.findAll('[data-testid="sandbox-step"]')).toHaveLength(2)
  expect(wrapper.text()).toContain('SCHEMA_VALIDATION_FAILED')
})

it('does not clear sandbox state when closed', async () => {
  const wrapper = mount(TestDrawer, { props: { open: true }, global: { plugins: [sandboxPinia] } })
  await wrapper.get('[data-testid="close-sandbox"]').trigger('click')
  expect(useAgentCreationStore().session?.sandbox_run).toBeDefined()
})
```

- [ ] **Step 2: Run tests and verify they fail**

Run: `cd frontend/console && npm test -- --run tests/test-drawer.test.ts`

Expected: FAIL because the real drawer is not implemented.

- [ ] **Step 3: Port TestDrawer visuals and remove all timers**

Derive progress as completed terminal node runs divided by total node runs. Derive selected node details from server data. Use JSON input parsing from the store and display backend validation errors verbatim.

- [ ] **Step 4: Run tests and typecheck**

Run: `cd frontend/console && npm test -- --run tests/test-drawer.test.ts && npm run typecheck`

Expected: PASS.

- [ ] **Step 5: Commit the sandbox drawer**

```bash
git add frontend/console/src/components/sandbox/TestDrawer.vue frontend/console/tests/test-drawer.test.ts
git commit -m "feat(frontend): connect test drawer to V2 sandbox"
```

## Task 6: Integrate Real Release and Runtime Events

**Files:**
- Create: `frontend/console/src/adapters/runtime-events.ts`
- Modify: `frontend/console/src/components/workflow/WorkflowPanel.vue`
- Modify: `frontend/console/src/components/assets/ApplicationRunRecords.vue`
- Modify: `frontend/console/src/pages/RunRecordsPage.vue`
- Test: `frontend/console/tests/runtime-events.test.ts`
- Test: `frontend/console/tests/release-runtime.test.ts`

**Interfaces:**
- Consumes: `WorkflowReleaseView`, `WorkflowRunV2`, and `WorkflowRunEventV2`.
- Produces: `appendRunEvent(run, event): WorkflowRunV2` with sequence deduplication.
- Produces: release dialog and current real-run detail in the prototype workflow/run-record visual language.

- [ ] **Step 1: Write failing event deduplication and release-gating tests**

```ts
it('deduplicates runtime events by sequence', () => {
  const once = appendRunEvent(emptyRun, event1)
  const twice = appendRunEvent(once, event1)
  expect(twice.events).toHaveLength(1)
})

it('only shows release after a successful sandbox', () => {
  const wrapper = mount(WorkflowPanel, { props: { draft, sandboxStatus: 'FAILED' } })
  expect(wrapper.find('[data-testid="release-workflow"]').exists()).toBe(false)
})
```

- [ ] **Step 2: Run tests and verify they fail**

Run: `cd frontend/console && npm test -- --run tests/runtime-events.test.ts tests/release-runtime.test.ts`

Expected: FAIL because the event adapter and release controls do not exist.

- [ ] **Step 3: Implement runtime event projection**

Append only unseen sequences, sort ascending, update run status from the newest event, and preserve output/error from the latest full run refresh.

- [ ] **Step 4: Connect release, run and human-resume controls**

Use the store actions from Task 2. Display immutable version and hashes after release. Render a current-run summary in the creation workspace and project the same real run into the run-record view. For `WAITING_USER`, submit parsed JSON to `resumeRun`.

- [ ] **Step 5: Run tests and typecheck**

Run: `cd frontend/console && npm test -- --run tests/runtime-events.test.ts tests/release-runtime.test.ts && npm run typecheck`

Expected: PASS.

- [ ] **Step 6: Commit release and runtime integration**

```bash
git add frontend/console/src/adapters/runtime-events.ts frontend/console/src/components/workflow/WorkflowPanel.vue frontend/console/src/components/assets/ApplicationRunRecords.vue frontend/console/src/pages/RunRecordsPage.vue frontend/console/tests/runtime-events.test.ts frontend/console/tests/release-runtime.test.ts
git commit -m "feat(frontend): integrate V2 release and runtime events"
```

## Task 7: Switch the Root App and Remove the Legacy V2 UI

**Files:**
- Create: `frontend/console/src/App.vue`
- Modify: `frontend/console/src/main.ts`
- Delete: `frontend/console/src/AgentCreationApp.vue`
- Delete: `frontend/console/src/components/AgentPlanReview.vue`
- Delete: `frontend/console/src/components/WorkflowDraftCanvas.vue`
- Test: `frontend/console/tests/app-shell.test.ts`
- Modify: `frontend/console/tests/e2e/workflow.spec.ts`

**Interfaces:**
- Consumes: all stores, pages and components from Tasks 1-6.
- Produces: the single production frontend entry point.

- [ ] **Step 1: Write failing root-shell tests**

```ts
it('opens the prototype welcome page by default', () => {
  const wrapper = mount(App, { global: { plugins: [testPinia] } })
  expect(wrapper.text()).toContain('今天想创建什么？')
})

it('opens every migrated management page', async () => {
  const wrapper = mount(App, { global: { plugins: [testPinia] } })
  for (const section of ['my-agents', 'projects', 'templates', 'capabilities']) {
    await wrapper.get(`[data-section="${section}"]`).trigger('click')
    expect(wrapper.get(`[data-page="${section}"]`).exists()).toBe(true)
  }
})
```

- [ ] **Step 2: Run the root tests and verify they fail**

Run: `cd frontend/console && npm test -- --run tests/app-shell.test.ts`

Expected: FAIL because the root still mounts `AgentCreationApp`.

- [ ] **Step 3: Implement the single prototype App shell**

Keep prototype navigation semantics but render the typed pages. `AgentCreationPage` owns only the creation workspace; `App.vue` owns page selection and the test drawer. Do not preserve a legacy route.

- [ ] **Step 4: Delete old V2 presentation files and update main.ts**

Mount `App.vue`, preserve Pinia bootstrap, and import only the new prototype global style. Verify there are no imports of the deleted files.

- [ ] **Step 5: Update the end-to-end workflow**

The E2E test must assert welcome copy, stream a session response, answer one decision, confirm the plan, verify the real graph panel, open the sandbox drawer, release, and observe a runtime event. Network routes use the existing V2 endpoint shapes.

- [ ] **Step 6: Run the complete frontend suite and production build**

Run: `cd frontend/console && npm test -- --run && npm run typecheck && npm run build`

Expected: all tests and production build PASS.

- [ ] **Step 7: Commit the frontend cutover**

```bash
git add frontend/console/src frontend/console/tests frontend/console/package.json frontend/console/package-lock.json
git commit -m "feat(frontend): replace V2 console with PAMI workspace"
```

## Task 8: Validate the Production Container

**Files:**
- Verify only: `docker-compose.yml`
- Verify only: `frontend/console/vite.config.ts`
- Verify only: `frontend/console/package.json`

**Interfaces:**
- Consumes: completed production frontend.
- Produces: healthy Web container serving the migrated shell through the existing control proxy.

- [ ] **Step 1: Verify no backend or algorithm source changed during migration**

Run: `git diff --name-only b657118..HEAD | rg '^(backend|algorithm|contracts)/'`

Expected: no output from commits created by this migration.

- [ ] **Step 2: Rebuild only the Web service**

Run: `sg docker -c 'docker compose up -d --build web'`

Expected: Web container is recreated without rebuilding algorithm or control services.

- [ ] **Step 3: Check container and HTTP health**

Run: `sg docker -c 'docker compose ps web control-api algorithm-api'`

Expected: Web is running; control-api and algorithm-api remain healthy.

Run: `curl -fsS http://127.0.0.1:17700/ | rg 'id="app"'`

Expected: HTML contains the Vue application mount point.

- [ ] **Step 4: Run a real SSE smoke test through the Web proxy**

Authenticate through `/control/api/v2/auth/local-token`, submit a new message through `/control/api/v2/agent-session-turn-streams`, and assert the final event is `session.completed` with a `plan_review`.

- [ ] **Step 5: Record final verification**

Run: `git status --short frontend/console docs/superpowers`

Expected: no uncommitted migration files. Report unit, typecheck, build, container and SSE evidence to the user.
