<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'

import { api, newIdempotencyKey, post } from './api'
import ManifestDag from './components/ManifestDag.vue'
import { useSessionStore } from './stores/session'
import type {
  BuildView,
  RequirementView,
  ReviewView,
  RunView,
  SolutionManifest,
  TimelineEvent,
} from './types'

const session = useSessionStore()
const active = ref<'builder' | 'runtime'>('builder')
const busy = ref(false)
const error = ref('')
const notice = ref('')

const goal = ref('构建 MRONJ 风险评估与会诊建议 Agent')
const audience = ref('口腔科医生')
const requirement = ref<RequirementView | null>(null)
const build = ref<BuildView | null>(null)
const solutionVersion = ref(`1.0.${Math.floor(Date.now() / 1000)}`)
const editInstruction = ref('将 response_compose 超时设置为 90 秒')
const editProposal = ref<Record<string, unknown> | null>(null)
const timeline = ref<TimelineEvent[]>([])
const evaluation = ref<Record<string, unknown> | null>(null)
const review = ref<ReviewView | null>(null)
const published = ref<Record<string, unknown> | null>(null)
const capabilityQuery = ref('document')
const capabilities = ref<Array<Record<string, unknown>>>([])

const catalog = ref<Array<Record<string, unknown>>>([])
const selectedSolution = ref('mronj.consultation')
const selectedVersion = ref('1.0.0')
const selectedEntrypoint = ref('consult_text')
const runtimeMessage = ref('患者使用地舒单抗，近期拔牙后创口不愈。')
const runtimeFile = ref<File | null>(null)
const run = ref<RunView | null>(null)
const runEvents = ref<Array<Record<string, unknown>>>([])
let eventSource: EventSource | null = null

const manifest = computed<SolutionManifest | null>(() => build.value?.manifest ?? null)
const canEvaluate = computed(() => build.value?.status === 'GENERATED' && !busy.value)
const canSubmitReview = computed(
  () => build.value?.status === 'READY_FOR_REVIEW' && evaluation.value !== null && !busy.value,
)
const canApproveAndPublish = computed(
  () => build.value?.status === 'IN_REVIEW' && review.value !== null && !busy.value,
)

async function waitForBuild(buildId: string, pendingStatus: string): Promise<BuildView> {
  const deadline = Date.now() + 30_000
  while (Date.now() < deadline) {
    const current = await api<BuildView>(`/builder/api/v1/builds/${buildId}`)
    if (current.status !== pendingStatus) return current
    await new Promise<void>((resolve) => window.setTimeout(resolve, 250))
  }
  throw new Error(`Build ${buildId} 长时间停留在 ${pendingStatus}`)
}

async function perform(action: () => Promise<void>): Promise<void> {
  busy.value = true
  error.value = ''
  notice.value = ''
  try {
    await action()
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : String(reason)
  } finally {
    busy.value = false
  }
}

async function login(subject = 'designer@example.test'): Promise<void> {
  await perform(async () => {
    await session.login(subject)
    notice.value = `已使用 ${subject} 建立仅内存会话`
  })
}

async function createRequirement(): Promise<void> {
  await perform(async () => {
    requirement.value = await post<RequirementView>(
      `/builder/api/v1/workspaces/${session.workspaceId}/requirements`,
      {
        spec: {
          business_goal: goal.value,
          audience_roles: audience.value.split(',').map((item) => item.trim()).filter(Boolean),
          input_schema: { type: 'object', required: ['message'] },
          output_schema: { type: 'object', required: ['risk_assessment'] },
          business_rules: ['确定性风险评分不可由模型覆盖', '输出必须包含免责声明'],
          approval_requirements: ['临床 Reviewer 签署'],
          data_sensitivity: 'restricted',
          acceptance_criteria: [
            { id: 'core', description: '核心与安全样例 100% 通过', required: true },
          ],
        },
      },
      { 'Idempotency-Key': newIdempotencyKey() },
    )
    notice.value = 'Requirement 草稿已创建'
  })
}

async function requirementAction(action: 'analyze' | 'confirm'): Promise<void> {
  if (!requirement.value) return
  await perform(async () => {
    requirement.value = await post<RequirementView>(
      `/builder/api/v1/requirements/${requirement.value?.id}/${action}`,
      undefined,
      { 'Idempotency-Key': newIdempotencyKey() },
    )
  })
}

async function createBuild(): Promise<void> {
  if (!requirement.value) return
  await perform(async () => {
    build.value = await post<BuildView>(
      '/builder/api/v1/builds',
      {
        requirement_id: requirement.value?.id,
        requirement_version: requirement.value?.current_version,
        solution_version: solutionVersion.value,
      },
      { 'Idempotency-Key': newIdempotencyKey() },
    )
    if (build.value.status === 'PLANNING') {
      build.value = await waitForBuild(build.value.id, 'PLANNING')
    }
    await refreshTimeline()
  })
}

async function proposeNaturalEdit(): Promise<void> {
  if (!build.value?.current_manifest_revision) return
  await perform(async () => {
    editProposal.value = await post<Record<string, unknown>>(
      `/builder/api/v1/builds/${build.value?.id}/edit-proposals`,
      {
        kind: 'natural_language',
        base_revision: build.value?.current_manifest_revision,
        instruction: editInstruction.value,
      },
      { 'Idempotency-Key': newIdempotencyKey() },
    )
  })
}

async function proposeTimeout(index: number, value: number): Promise<void> {
  if (!build.value?.current_manifest_revision) return
  await perform(async () => {
    editProposal.value = await post<Record<string, unknown>>(
      `/builder/api/v1/builds/${build.value?.id}/edit-proposals`,
      {
        kind: 'graph_patch',
        base_revision: build.value?.current_manifest_revision,
        patch: [{ op: 'replace', path: `/nodes/${index}/timeout_seconds`, value }],
      },
      { 'Idempotency-Key': newIdempotencyKey() },
    )
    notice.value = 'DAG 修改已转为待确认 Patch，尚未覆盖 Manifest'
  })
}

async function applyProposal(): Promise<void> {
  if (!build.value || !editProposal.value) return
  await perform(async () => {
    build.value = await post<BuildView>(
      `/builder/api/v1/builds/${build.value?.id}/edit-proposals/${String(editProposal.value?.id)}/apply`,
      undefined,
      { 'Idempotency-Key': newIdempotencyKey() },
    )
    editProposal.value = null
    evaluation.value = null
    review.value = null
    await refreshTimeline()
  })
}

async function evaluateBuild(): Promise<void> {
  if (!build.value) return
  const buildId = build.value.id
  await perform(async () => {
    const response = await post<Record<string, unknown>>(
      `/builder/api/v1/builds/${buildId}/evaluate`,
      undefined,
      { 'Idempotency-Key': newIdempotencyKey() },
    )
    if (response.status === 'EVALUATING') {
      build.value = await waitForBuild(buildId, 'EVALUATING')
      if (build.value.status !== 'READY_FOR_REVIEW') {
        throw new Error(`评测未通过：${build.value.status}`)
      }
      evaluation.value = await api<Record<string, unknown>>(
        `/builder/api/v1/builds/${build.value.id}/evaluation`,
      )
    } else {
      evaluation.value = response
      build.value = await api<BuildView>(`/builder/api/v1/builds/${buildId}`)
    }
    await refreshTimeline()
  })
}

async function submitReview(): Promise<void> {
  if (!build.value) return
  await perform(async () => {
    review.value = await post<ReviewView>(
      `/builder/api/v1/builds/${build.value?.id}/submit-review`,
      undefined,
      { 'Idempotency-Key': newIdempotencyKey() },
    )
    build.value = await api<BuildView>(`/builder/api/v1/builds/${build.value?.id}`)
    await refreshTimeline()
  })
}

async function approveAndPublish(): Promise<void> {
  if (!review.value || !build.value) return
  await perform(async () => {
    await session.login('reviewer@example.test')
    review.value = await post<ReviewView>(
      `/builder/api/v1/reviews/${review.value?.id}/decision`,
      { decision: 'approve', comment: '临床规则、证据与免责声明已审阅', clinical_signoff: true },
      { 'Idempotency-Key': newIdempotencyKey() },
    )
    published.value = await post<Record<string, unknown>>(
      `/builder/api/v1/builds/${build.value?.id}/publish`,
      undefined,
      { 'Idempotency-Key': newIdempotencyKey() },
    )
    build.value = await api<BuildView>(`/builder/api/v1/builds/${build.value?.id}`)
    notice.value = '独立 Reviewer 已批准并发布不可变版本'
    await loadCatalog()
  })
}

async function refreshTimeline(): Promise<void> {
  if (!build.value) return
  const response = await api<{ events: TimelineEvent[] }>(
    `/builder/api/v1/builds/${build.value.id}/events`,
  )
  timeline.value = response.events
}

async function searchCapabilities(): Promise<void> {
  await perform(async () => {
    const response = await post<{ capabilities: Array<Record<string, unknown>> }>(
      '/builder/api/v1/capabilities/search',
      { query: capabilityQuery.value },
      { 'Idempotency-Key': newIdempotencyKey() },
    )
    capabilities.value = response.capabilities
  })
}

async function loadCatalog(): Promise<void> {
  const response = await api<{ solutions: Array<Record<string, unknown>> }>(
    '/runtime/api/v1/runtime/catalog',
  )
  catalog.value = response.solutions
  const first = response.solutions[0]
  if (first) {
    selectedSolution.value = String(first.solution_id)
    selectedVersion.value = String(first.version)
    const entrypoints = first.entrypoints as string[]
    selectedEntrypoint.value = entrypoints[0] ?? 'consult_text'
  }
}

async function startRun(): Promise<void> {
  await perform(async () => {
    if (session.subject !== 'designer@example.test') await session.login('designer@example.test')
    const thread = await post<{ id: string }>(
      '/runtime/api/v1/threads',
      { title: `Console 调试 ${new Date().toLocaleString()}` },
      { 'Idempotency-Key': newIdempotencyKey() },
    )
    const artifactRefs: string[] = []
    if (runtimeFile.value) {
      const form = new FormData()
      form.append('file', runtimeFile.value)
      form.append('sensitivity', 'restricted')
      const artifact = await api<{ id: string }>('/runtime/api/v1/artifacts', {
        method: 'POST',
        body: form,
        headers: { 'Idempotency-Key': newIdempotencyKey() },
      })
      artifactRefs.push(artifact.id)
      selectedEntrypoint.value = 'consult_record'
    }
    run.value = await post<RunView>(
      '/runtime/api/v1/runs',
      {
        thread_id: thread.id,
        solution_id: selectedSolution.value,
        solution_version: selectedVersion.value,
        entrypoint: selectedEntrypoint.value,
        input: { message: runtimeMessage.value, locale: 'zh-CN' },
        artifact_refs: artifactRefs,
      },
      { 'Idempotency-Key': newIdempotencyKey() },
    )
    runEvents.value = []
    subscribeRun(run.value.id)
  })
}

function subscribeRun(runId: string): void {
  eventSource?.close()
  eventSource = new EventSource(`/runtime/api/v1/runs/${runId}/events?after_seq=0`, {
    withCredentials: true,
  })
  eventSource.onmessage = (event) => {
    runEvents.value.push(JSON.parse(event.data) as Record<string, unknown>)
  }
  const terminal = ['run.succeeded', 'run.failed', 'run.cancelled', 'run.timed_out']
  for (const type of terminal) {
    eventSource.addEventListener(type, async (event) => {
      runEvents.value.push(JSON.parse((event as MessageEvent<string>).data) as Record<string, unknown>)
      run.value = await api<RunView>(`/runtime/api/v1/runs/${runId}`)
      eventSource?.close()
    })
  }
}

onBeforeUnmount(() => eventSource?.close())
</script>

<template>
  <div class="app-frame">
    <header class="topbar">
      <div class="brand-block" aria-label="Agent Auto Factory">
        <span class="brand-mark">AAF</span>
        <span class="brand-divider" />
        <div>
          <h1>Agent Auto Factory</h1>
          <span>Manifest-driven agent delivery platform</span>
        </div>
      </div>
      <div class="session-box">
        <label class="workspace-field">
          <span>Workspace</span>
          <input v-model="session.workspaceId" aria-label="Workspace ID" />
        </label>
        <button v-if="!session.authenticated" class="primary" :disabled="busy" @click="login()">
          设计师登录
        </button>
        <button v-else class="ghost" :disabled="busy" @click="session.logout()">退出</button>
      </div>
    </header>

    <nav class="tabs" aria-label="主工作区">
      <button :class="{ active: active === 'builder' }" @click="active = 'builder'">Build Studio</button>
      <button :class="{ active: active === 'runtime' }" @click="active = 'runtime'; loadCatalog()">Runtime Lab</button>
    </nav>

    <p v-if="error" class="banner error" role="alert">{{ error }}</p>
    <p v-if="notice" class="banner success">{{ notice }}</p>

    <main v-if="active === 'builder'" class="workspace">
      <aside class="rail">
        <span v-for="(label, index) in ['需求', '构建', '修订', '评测', '审批', '发布']" :key="label">
          <b>{{ index + 1 }}</b>{{ label }}
        </span>
      </aside>

      <section class="content-stack">
        <article class="panel hero-panel">
          <div>
            <p class="kicker">Requirement Wizard</p>
            <h2>从业务目标生成可审计的执行图</h2>
          </div>
          <span class="status" :data-status="requirement?.status">{{ requirement?.status ?? '未创建' }}</span>
          <label class="wide">业务目标<textarea v-model="goal" rows="3" /></label>
          <label>受众角色<input v-model="audience" /></label>
          <div class="actions">
            <button class="primary" :disabled="busy || !session.authenticated" @click="createRequirement">创建需求</button>
            <button :disabled="busy || !requirement" @click="requirementAction('analyze')">分析</button>
            <button :disabled="busy || requirement?.status !== 'ANALYZED'" @click="requirementAction('confirm')">确认</button>
          </div>
          <details v-if="requirement"><summary>结构化 RequirementSpec</summary><pre>{{ requirement.spec }}</pre></details>
        </article>

        <article class="panel split-panel">
          <div>
            <p class="kicker">Planner & Registry</p>
            <h2>能力匹配与 Gap Report</h2>
            <label>Solution 版本<input v-model="solutionVersion" /></label>
            <button class="primary" :disabled="busy || requirement?.status !== 'CONFIRMED'" @click="createBuild">生成 Manifest</button>
            <p v-if="build?.status === 'NEEDS_CAPABILITY'" class="gap">存在未满足能力，发布被阻断。</p>
            <p v-else class="muted">Planner 会先按 Schema、权限、状态与 Runtime 兼容性硬过滤。</p>
          </div>
          <div>
            <label>检索 Capability<input v-model="capabilityQuery" @keyup.enter="searchCapabilities" /></label>
            <button @click="searchCapabilities">检索</button>
            <ul class="compact-list">
              <li v-for="capability in capabilities" :key="String(capability.id)">
                {{ capability.id }} @ {{ capability.version }}
              </li>
            </ul>
          </div>
        </article>

        <article v-if="manifest" class="panel">
          <div class="panel-heading">
            <div><p class="kicker">Constrained DAG</p><h2>{{ manifest.id }} @ {{ manifest.version }}</h2></div>
            <span class="revision">Revision {{ build?.current_manifest_revision }}</span>
          </div>
          <ManifestDag :manifest="manifest" @timeout="proposeTimeout" />
          <div class="edit-row">
            <input v-model="editInstruction" aria-label="自然语言修改" />
            <button @click="proposeNaturalEdit">生成差异</button>
          </div>
          <div v-if="editProposal" class="diff-card" data-testid="manifest-diff">
            <div><p class="kicker">Manifest Diff · 待确认</p><pre>{{ editProposal.patch }}</pre></div>
            <div><p class="kicker">机器验证</p><pre>{{ editProposal.validation ?? editProposal.valid }}</pre></div>
            <button class="primary" @click="applyProposal">确认并创建新 Revision</button>
          </div>
        </article>

        <div class="two-column">
          <article class="panel">
            <p class="kicker">Build Timeline</p>
            <h2>可追踪证据</h2>
            <button :disabled="!build" @click="refreshTimeline">刷新</button>
            <ol class="timeline">
              <li v-for="event in timeline" :key="event.event_id">
                <span>{{ event.event_type }}</span><time>{{ new Date(event.occurred_at).toLocaleTimeString() }}</time>
              </li>
            </ol>
          </article>
          <article class="panel">
            <p class="kicker">Evaluation Report</p>
            <h2>发布门禁</h2>
            <button class="primary" :disabled="!canEvaluate" @click="evaluateBuild">执行确定性评测</button>
            <pre v-if="evaluation">{{ evaluation }}</pre>
          </article>
        </div>

        <article class="panel release-panel">
          <div><p class="kicker">Review & Release</p><h2>职责分离的发布审批</h2></div>
          <button :disabled="!canSubmitReview" @click="submitReview">提交审批</button>
          <button class="primary" :disabled="!canApproveAndPublish" @click="approveAndPublish">切换独立 Reviewer、批准并发布</button>
          <span class="status">{{ build?.status ?? '等待构建' }}</span>
          <pre v-if="published">{{ published }}</pre>
        </article>
      </section>
    </main>

    <main v-else class="runtime-grid">
      <section class="panel runtime-controls">
        <p class="kicker">Runtime Debugger</p>
        <h2>执行已发布的锁定版本</h2>
        <button :disabled="busy" @click="loadCatalog">刷新 Catalog</button>
        <label>Solution<select v-model="selectedSolution"><option v-for="item in catalog" :key="String(item.solution_id)" :value="item.solution_id">{{ item.solution_id }}</option></select></label>
        <label>版本<input v-model="selectedVersion" /></label>
        <label>入口<select v-model="selectedEntrypoint"><option value="consult_text">consult_text</option><option value="consult_record">consult_record</option></select></label>
        <label class="wide">输入<textarea v-model="runtimeMessage" rows="7" /></label>
        <label>PDF / DOCX / TXT / MD / JSON<input type="file" @change="runtimeFile = ($event.target as HTMLInputElement).files?.[0] ?? null" /></label>
        <button class="primary" :disabled="busy || catalog.length === 0" @click="startRun">创建 Run 并订阅 SSE</button>
      </section>
      <section class="panel event-console">
        <div class="panel-heading"><div><p class="kicker">RunEvent Stream</p><h2>{{ run?.status ?? '尚未执行' }}</h2></div><span>{{ runEvents.length }} events</span></div>
        <ol>
          <li v-for="event in runEvents" :key="String(event.event_id)"><b>#{{ event.seq }}</b><span>{{ event.event_type }}</span><small>{{ event.status }}</small></li>
        </ol>
        <details v-if="run?.result" open><summary>版本化结果</summary><pre>{{ run.result }}</pre></details>
        <details v-if="run?.error" open><summary>结构化错误</summary><pre>{{ run.error }}</pre></details>
      </section>
    </main>
  </div>
</template>
