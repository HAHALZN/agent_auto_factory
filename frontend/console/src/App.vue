<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import { api, newIdempotencyKey, post } from './api'
import ManifestDag from './components/ManifestDag.vue'
import { useSessionStore } from './stores/session'
import type {
  BuildView,
  BusinessTaskView,
  CapabilityManifest,
  ClarificationQuestion,
  CustomizationRequestView,
  DesignMessageView,
  DesignSessionView,
  DesignTurnAccepted,
  DesignTurnResult,
  ExecutionPlan,
  GraphCommand,
  GraphLayout,
  RequirementReadinessReport,
  SolutionManifest,
} from './types'

type ProposalState = DesignTurnResult['proposal'] & { id?: string | null }

const auth = useSessionStore()
const busy = ref(false)
const error = ref('')
const notice = ref('')
const goal = ref('读取客户投诉并分类；高风险投诉转人工，普通投诉生成回复草稿')
const turnMessage = ref('')
const designSession = ref<DesignSessionView | null>(null)
const messages = ref<DesignMessageView[]>([])
const build = ref<BuildView | null>(null)
const proposal = ref<ProposalState | null>(null)
const readiness = ref<RequirementReadinessReport | null>(null)
const questions = ref<ClarificationQuestion[]>([])
const executionPlan = ref<ExecutionPlan | null>(null)
const capabilities = ref<CapabilityManifest[]>([])
const capabilityQuery = ref('')
const selectedNodeIds = ref<string[]>([])
const pendingCommands = ref<GraphCommand[]>([])
const pendingLayout = ref<GraphLayout>({ nodes: [] })
const sandboxInput = ref('{"message":"订单延误且用户情绪激动，要求立即退款。"}')
const sandboxTask = ref<BusinessTaskView | null>(null)
const selectedBlockIds = ref<string[]>([])
const customizationInstruction = ref(
  '针对特定论文类型使用客户专属提取规则，并在提取置信度低于 65% 时进入人工复核。',
)
const customizationAcceptance = ref('低置信度结果必须标记 review_required；每条知识不超过 3 条证据')
const customizationClassifications = ref('{"paper_type":"customer-specific"}')
const customizationTerms = ref('{"human_review":"人工复核"}')
const customization = ref<CustomizationRequestView | null>(null)
const customConfigValues = ref<Record<string, string | number>>({
  confidence_threshold: 0.65,
  depth: 'standard',
  language: 'en',
})

const currentManifest = computed(() => build.value?.manifest ?? designSession.value?.manifest ?? null)
const candidateManifest = computed(() => proposal.value?.manifest ?? null)
const canvasManifest = computed(() => currentManifest.value ?? candidateManifest.value)
const sandboxOutput = computed(() => sandboxTask.value?.result ?? sandboxTask.value?.error ?? null)
const sandboxSteps = computed(() => {
  const steps = sandboxTask.value?.result?.steps
  return Array.isArray(steps) ? (steps as Array<Record<string, unknown>>) : []
})
const businessBlocks = computed(() => currentManifest.value?.business_blocks ?? [])
const customizationSchemaFields = computed(() => {
  const selectedNodes = new Set(
    businessBlocks.value
      .filter((block) => selectedBlockIds.value.includes(block.id))
      .flatMap((block) => block.node_ids),
  )
  const fields = new Map<
    string,
    { name: string; type: string; enum?: string[]; minimum?: number; maximum?: number }
  >()
  for (const node of currentManifest.value?.nodes ?? []) {
    if (selectedNodes.size && !selectedNodes.has(node.id)) continue
    const capability = capabilities.value.find(
      (item) =>
        item.id === node.capability.id && item.version === node.capability.version,
    )
    const properties = capability?.config_schema?.properties
    if (!properties || typeof properties !== 'object') continue
    for (const pointer of capability?.customer_overridable_fields ?? []) {
      const name = pointer.replace(/^\//, '')
      const schema = (properties as Record<string, Record<string, unknown>>)[name]
      if (!schema || fields.has(name)) continue
      fields.set(name, {
        name,
        type: String(schema.type ?? 'string'),
        enum: Array.isArray(schema.enum) ? schema.enum.map(String) : undefined,
        minimum: typeof schema.minimum === 'number' ? schema.minimum : undefined,
        maximum: typeof schema.maximum === 'number' ? schema.maximum : undefined,
      })
    }
  }
  return [...fields.values()]
})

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

async function ensureLogin(): Promise<void> {
  if (!auth.authenticated) await auth.login('designer@example.test')
}

async function waitForTask(taskId: string): Promise<BusinessTaskView> {
  const deadline = Date.now() + 5 * 60_000
  while (Date.now() < deadline) {
    const task = await api<BusinessTaskView>(`/tasks/api/v1/business-tasks/${taskId}`)
    if (['SUCCEEDED', 'FAILED', 'CANCELLED'].includes(task.status)) return task
    await new Promise<void>((resolve) => window.setTimeout(resolve, 500))
  }
  throw new Error('算法任务执行超时')
}

function consumeDesignResult(task: BusinessTaskView): void {
  if (task.status !== 'SUCCEEDED' || !task.result) {
    throw new Error(String(task.error?.message ?? '对话设计失败'))
  }
  const result = task.result as unknown as DesignTurnResult
  readiness.value = result.readiness
  questions.value = result.questions ?? []
  executionPlan.value = result.execution_plan
  proposal.value = result.proposal
    ? { ...result.proposal, id: result.proposal_id }
    : null
}

async function refreshSession(buildId: string): Promise<void> {
  designSession.value = await api<DesignSessionView>(
    `/builder/api/v1/design-sessions/${buildId}`,
  )
  messages.value = await api<DesignMessageView[]>(
    `/builder/api/v1/design-sessions/${buildId}/messages`,
  )
  build.value = await api<BuildView>(`/builder/api/v1/builds/${buildId}`)
  pendingLayout.value = build.value.layout ?? { nodes: [] }
  readiness.value = readiness.value ?? designSession.value.latest_readiness
  executionPlan.value = executionPlan.value ?? designSession.value.latest_execution_plan
}

async function createDesignSession(): Promise<void> {
  await perform(async () => {
    await ensureLogin()
    const accepted = await post<DesignTurnAccepted>(
      `/builder/api/v1/workspaces/${auth.workspaceId}/design-sessions`,
      { message: goal.value, solution_version: '1.0.0' },
      { 'Idempotency-Key': newIdempotencyKey() },
    )
    const task = await waitForTask(accepted.business_task_id)
    consumeDesignResult(task)
    await refreshSession(accepted.build_id)
    notice.value = proposal.value
      ? '候选流程已生成，确认后才会成为 Manifest Revision 1'
      : '需求已记录，请继续回答澄清问题'
  })
}

async function sendDesignTurn(): Promise<void> {
  if (!designSession.value || !turnMessage.value.trim()) return
  const message = turnMessage.value.trim()
  turnMessage.value = ''
  await perform(async () => {
    const accepted = await post<DesignTurnAccepted>(
      `/builder/api/v1/design-sessions/${designSession.value?.build_id}/turns`,
      {
        message,
        requirement_base_version: designSession.value?.requirement_version,
        manifest_base_revision: designSession.value?.manifest_revision ?? 0,
        selected_node_ids: selectedNodeIds.value,
      },
      { 'Idempotency-Key': newIdempotencyKey() },
    )
    await refreshSession(accepted.build_id)
    const task = await waitForTask(accepted.business_task_id)
    consumeDesignResult(task)
    await refreshSession(accepted.build_id)
  })
}

async function loadCapabilities(): Promise<void> {
  await ensureLogin()
  const response = await api<{ capabilities: CapabilityManifest[] }>(
    `/builder/api/v1/capabilities?query=${encodeURIComponent(capabilityQuery.value)}`,
  )
  capabilities.value = response.capabilities
}

function startCapabilityDrag(event: DragEvent, capability: CapabilityManifest): void {
  event.dataTransfer?.setData('application/agent-capability', JSON.stringify(capability))
  if (event.dataTransfer) event.dataTransfer.effectAllowed = 'copy'
}

function queueTimeout(index: number, value: number): void {
  const node = currentManifest.value?.nodes[index]
  if (!node) return
  pendingCommands.value = [
    ...pendingCommands.value.filter(
      (command) => !(command.command === 'update_node_config' && command.node_id === node.id),
    ),
    {
      command: 'update_node_config',
      node_id: node.id,
      config: node.config,
      timeout_seconds: value,
    },
  ]
}

async function saveCanvasCommands(): Promise<void> {
  if (!build.value?.current_manifest_revision || !pendingCommands.value.length) return
  await perform(async () => {
    const accepted = await post<BusinessTaskView>(
      `/builder/api/v1/builds/${build.value?.id}/edit-proposals`,
      {
        kind: 'graph_commands',
        base_revision: build.value?.current_manifest_revision,
        commands: pendingCommands.value,
      },
      { 'Idempotency-Key': newIdempotencyKey() },
    )
    const task = await waitForTask(accepted.business_task_id)
    if (task.status !== 'SUCCEEDED' || !task.result) {
      throw new Error(String(task.error?.message ?? '画布修改校验失败'))
    }
    proposal.value = {
      base_revision: Number(task.result.base_revision),
      commands: (task.result.commands ?? []) as GraphCommand[],
      patch: (task.result.patch ?? []) as Array<Record<string, unknown>>,
      manifest: task.result.manifest as unknown as SolutionManifest,
      affected_nodes: (task.result.affected_nodes ?? []) as string[],
      change_summary: (task.result.change_summary ?? []) as string[],
      validation: task.result.validation as ProposalState['validation'],
      id: String(task.result.proposal_id),
    }
  })
}

async function applyProposal(): Promise<void> {
  if (!build.value || !proposal.value?.id) return
  await perform(async () => {
    build.value = await post<BuildView>(
      `/builder/api/v1/builds/${build.value?.id}/edit-proposals/${proposal.value?.id}/apply`,
      undefined,
      { 'Idempotency-Key': newIdempotencyKey() },
    )
    proposal.value = null
    pendingCommands.value = []
    await refreshSession(build.value.id)
    notice.value = `候选修改已保存为 Manifest Revision ${build.value.current_manifest_revision}`
  })
}

async function saveLayout(): Promise<void> {
  if (!build.value?.current_manifest_revision) return
  await perform(async () => {
    build.value = await api<BuildView>(
      `/builder/api/v1/builds/${build.value?.id}/layout`,
      {
        method: 'PUT',
        body: JSON.stringify(pendingLayout.value),
        headers: { 'Idempotency-Key': newIdempotencyKey() },
      },
    )
    notice.value = '画布位置已保存'
  })
}

async function runSandbox(): Promise<void> {
  if (!build.value?.manifest) return
  await perform(async () => {
    let input: Record<string, unknown>
    try {
      input = JSON.parse(sandboxInput.value) as Record<string, unknown>
    } catch {
      throw new Error('测试输入必须是合法 JSON')
    }
    const accepted = await post<BusinessTaskView>(
      `/builder/api/v1/builds/${build.value?.id}/sandbox-runs`,
      {
        entrypoint: build.value?.manifest?.entrypoints[0]?.name ?? 'main',
        input,
      },
      { 'Idempotency-Key': newIdempotencyKey() },
    )
    sandboxTask.value = await waitForTask(accepted.business_task_id)
    if (sandboxTask.value.status !== 'SUCCEEDED') {
      throw new Error(String(sandboxTask.value.error?.message ?? '沙箱运行失败'))
    }
  })
}

function toggleBlock(blockId: string): void {
  selectedBlockIds.value = selectedBlockIds.value.includes(blockId)
    ? selectedBlockIds.value.filter((item) => item !== blockId)
    : [...selectedBlockIds.value, blockId]
}

async function submitCustomization(scopeConfirmed = false): Promise<void> {
  if (!build.value?.current_manifest_revision) return
  await perform(async () => {
    let classifications: Record<string, unknown>
    let businessTerms: Record<string, unknown>
    try {
      classifications = JSON.parse(customizationClassifications.value) as Record<string, unknown>
      businessTerms = JSON.parse(customizationTerms.value) as Record<string, unknown>
    } catch {
      throw new Error('分类体系和业务术语必须是合法 JSON')
    }
    const acceptanceCriteria = customizationAcceptance.value
      .split(/[；;\n]/)
      .map((item) => item.trim())
      .filter(Boolean)
    const explicitConfiguration = Object.entries(customConfigValues.value)
      .filter(([name]) => customizationSchemaFields.value.some((field) => field.name === name))
      .map(([name, value]) => `${name}=${value}`)
      .join('，')
    customization.value = await post<CustomizationRequestView>(
      `/builder/api/v1/builds/${build.value?.id}/customization-requests`,
      {
        base_revision: build.value?.current_manifest_revision,
        instruction: [
          customizationInstruction.value,
          explicitConfiguration ? `配置：${explicitConfiguration}` : '',
        ]
          .filter(Boolean)
          .join(' '),
        acceptance_criteria: acceptanceCriteria,
        selected_block_ids: selectedBlockIds.value,
        selected_node_ids: selectedNodeIds.value,
        classifications,
        business_terms: businessTerms,
        scope_expansion_confirmed: scopeConfirmed,
      },
      { 'Idempotency-Key': newIdempotencyKey() },
    )
    if (customization.value.business_task_id) {
      await waitForTask(customization.value.business_task_id)
      customization.value = await api<CustomizationRequestView>(
        `/builder/api/v1/builds/${build.value?.id}/customization-requests/${customization.value.id}`,
      )
    }
    if (customization.value.proposal) {
      proposal.value = {
        ...customization.value.proposal,
        id: customization.value.proposal_id,
      }
    }
  })
}

async function decideResourceDraft(draftId: string, action: 'approve' | 'reject'): Promise<void> {
  if (!build.value || !customization.value) return
  await perform(async () => {
    await post(
      `/builder/api/v1/builds/${build.value?.id}/resource-drafts/${draftId}/approve`,
      { action, comment: 'Maintainer decision from customization panel' },
      { 'Idempotency-Key': newIdempotencyKey() },
    )
    customization.value = await api<CustomizationRequestView>(
      `/builder/api/v1/builds/${build.value?.id}/customization-requests/${customization.value?.id}`,
    )
  })
}

onMounted(() => {
  void ensureLogin().then(loadCapabilities).catch((reason) => {
    error.value = reason instanceof Error ? reason.message : String(reason)
  })
})
</script>

<template>
  <main class="factory-page">
    <header class="factory-header">
      <div>
        <span class="eyebrow">CONVERSATIONAL AGENT BUILDER</span>
        <h1>对话式 Agent 自动工厂</h1>
      </div>
      <span class="session-chip">{{ auth.subject || '正在登录…' }}</span>
    </header>

    <p v-if="error" class="message error">{{ error }}</p>
    <p v-if="notice" class="message success">{{ notice }}</p>

    <section class="design-grid">
      <aside class="chat-panel">
        <div class="panel-heading">
          <div>
            <h2>业务需求对话</h2>
            <span v-if="designSession">
              Requirement v{{ designSession.requirement_version }}
            </span>
          </div>
        </div>

        <div v-if="messages.length" class="chat-messages">
          <article
            v-for="message in messages"
            :key="message.id"
            :class="['chat-message', message.role]"
          >
            <small>{{ message.role === 'user' ? '业务人员' : '设计助手' }}</small>
            <p>{{ message.content }}</p>
          </article>
        </div>
        <div v-else class="chat-intro">
          <strong>描述你想构建的业务流程</strong>
          <p>系统会提取事实、提出澄清问题，并只使用已注册的原子能力生成候选图。</p>
        </div>

        <div v-if="!designSession" class="chat-composer">
          <textarea v-model="goal" rows="7" placeholder="例如：读取投诉并分类……" />
          <button
            class="primary"
            :disabled="busy || !goal.trim()"
            @click="createDesignSession"
          >
            开始设计
          </button>
        </div>
        <div v-else class="chat-composer">
          <p v-if="selectedNodeIds.length" class="selection-note">
            当前选中：{{ selectedNodeIds.join(', ') }}
          </p>
          <textarea
            v-model="turnMessage"
            rows="4"
            placeholder="回答问题，或用自然语言继续调整流程"
            @keydown.ctrl.enter="sendDesignTurn"
          />
          <button
            class="primary"
            :disabled="busy || !turnMessage.trim()"
            @click="sendDesignTurn"
          >
            发送（Ctrl + Enter）
          </button>
        </div>
      </aside>

      <section class="canvas-panel">
        <div class="panel-heading">
          <div>
            <h2>{{ canvasManifest?.name || '候选任务图' }}</h2>
            <span>
              当前 Revision {{ build?.current_manifest_revision ?? 0 }}
              <template v-if="proposal"> · 正在预览候选修改</template>
            </span>
          </div>
          <div class="actions">
            <button
              :disabled="!pendingCommands.length || busy || !currentManifest"
              @click="saveCanvasCommands"
            >
              校验画布修改（{{ pendingCommands.length }}）
            </button>
            <button
              :disabled="busy || !build?.current_manifest_revision"
              @click="saveLayout"
            >
              保存排版
            </button>
          </div>
        </div>

        <details class="capability-shelf">
          <summary>原子能力目录（可拖入画布）</summary>
          <div class="search-row">
            <input
              v-model="capabilityQuery"
              placeholder="搜索能力"
              @keyup.enter="loadCapabilities"
            />
            <button @click="loadCapabilities">搜索</button>
          </div>
          <div class="capability-list horizontal">
            <article
              v-for="capability in capabilities"
              :key="`${capability.id}@${capability.version}`"
              class="capability-item"
              draggable="true"
              @dragstart="startCapabilityDrag($event, capability)"
            >
              <strong>{{ capability.display_name || capability.id }}</strong>
              <span>{{ capability.id }}@{{ capability.version }}</span>
            </article>
          </div>
        </details>

        <ManifestDag
          v-if="canvasManifest"
          :manifest="currentManifest ?? canvasManifest"
          :candidate="currentManifest ? candidateManifest : null"
          :layout="build?.layout"
          @commands="pendingCommands = $event"
          @layout="pendingLayout = $event"
          @selection="selectedNodeIds = $event"
          @timeout="queueTimeout"
        />
        <div v-else class="canvas-empty">
          <strong>等待候选流程</strong>
          <p>左侧开始对话后，这里会展示算法生成且通过确定性校验的任务图。</p>
        </div>
      </section>

      <aside class="readiness-panel">
        <section>
          <h2>需求完整度</h2>
          <div class="readiness-levels">
            <span :class="{ ready: readiness?.ready_for_draft }">可生成草稿</span>
            <span :class="{ ready: readiness?.ready_for_test }">可沙箱测试</span>
            <span :class="{ ready: readiness?.ready_for_release }">可确认发布</span>
          </div>
          <div v-if="readiness" class="gap-list">
            <p
              v-for="gap in [
                ...readiness.draft_gaps,
                ...readiness.test_gaps,
                ...readiness.release_gaps,
              ]"
              :key="gap"
            >
              {{ gap }}
            </p>
          </div>
        </section>

        <section v-if="questions.length">
          <h2>待确认问题</h2>
          <article v-for="question in questions" :key="question.id" class="question-card">
            <strong>{{ question.question }}</strong>
            <small>{{ question.blocking_level }} 阶段阻断</small>
            <button
              v-for="answer in question.suggested_answers"
              :key="answer"
              class="suggestion"
              @click="turnMessage = answer"
            >
              {{ answer }}
            </button>
          </article>
        </section>

        <section v-if="proposal" class="proposal-card">
          <h2>候选修改</h2>
          <p>{{ proposal.change_summary.join('；') }}</p>
          <p>影响节点：{{ proposal.affected_nodes.join(', ') || '无' }}</p>
          <p v-if="proposal.validation.errors.length" class="validation-error">
            {{ proposal.validation.errors.join('；') }}
          </p>
          <div class="actions">
            <button
              class="primary"
              :disabled="busy || !proposal.id || !proposal.validation.valid"
              @click="applyProposal"
            >
              确认应用
            </button>
            <button @click="proposal = null">继续调整</button>
          </div>
        </section>

        <section v-if="executionPlan">
          <h2>执行方式</h2>
          <article
            v-for="segment in executionPlan.segments"
            :key="segment.id"
            class="execution-segment"
          >
            <strong>
              {{ segment.target === 'LANGGRAPH' ? '对话内执行' : '后台执行' }}
            </strong>
            <span>{{ segment.node_ids.join(' → ') }}</span>
            <small>预计 p95 {{ segment.estimated_p95_seconds }} 秒</small>
          </article>
        </section>

        <section v-if="build?.manifest?.business_blocks?.length" class="customization-panel">
          <h2>客户定制</h2>
          <p class="panel-note">
            先限定业务块，算法只会生成候选命令；资源版本需要维护者批准后才能应用。
          </p>
          <div class="block-selector">
            <button
              v-for="block in businessBlocks"
              :key="block.id"
              :class="{ selected: selectedBlockIds.includes(block.id) }"
              :disabled="!block.customer_configurable"
              @click="toggleBlock(block.id)"
            >
              {{ block.display_name }}
              <small>{{ block.execution_mode }}</small>
            </button>
          </div>
          <label>
            客户要求与验收语义
            <textarea v-model="customizationInstruction" rows="4" />
          </label>
          <label>
            验收条件（用分号分隔）
            <textarea v-model="customizationAcceptance" rows="3" />
          </label>
          <div v-if="customizationSchemaFields.length" class="generated-config">
            <strong>能力 Schema 开放配置</strong>
            <label v-for="field in customizationSchemaFields" :key="field.name">
              {{ field.name }}
              <select
                v-if="field.enum"
                v-model="customConfigValues[field.name]"
              >
                <option v-for="option in field.enum" :key="option" :value="option">
                  {{ option }}
                </option>
              </select>
              <input
                v-else-if="field.type === 'number' || field.type === 'integer'"
                v-model.number="customConfigValues[field.name]"
                type="number"
                :min="field.minimum"
                :max="field.maximum"
                step="0.05"
              />
              <input v-else v-model="customConfigValues[field.name]" />
            </label>
          </div>
          <details>
            <summary>分类体系与业务术语</summary>
            <label>
              分类 JSON
              <textarea v-model="customizationClassifications" rows="2" class="code-input" />
            </label>
            <label>
              术语 JSON
              <textarea v-model="customizationTerms" rows="2" class="code-input" />
            </label>
          </details>
          <button
            class="primary"
            :disabled="busy || !customizationInstruction.trim()"
            @click="submitCustomization(false)"
          >
            生成定制候选
          </button>
          <article v-if="customization" class="customization-result">
            <strong>{{ customization.status }}</strong>
            <span v-if="customization.proposal?.mode">
              {{ customization.proposal.mode }}
            </span>
            <p v-if="customization.proposal?.scope_expansion?.required">
              跨块修改：{{ customization.proposal.scope_expansion.reason }}
              <button @click="submitCustomization(true)">二次确认并重新生成</button>
            </p>
            <p v-if="customization.proposal?.capability_gap" class="validation-error">
              {{ customization.proposal.capability_gap.description }}
            </p>
            <article
              v-for="draft in customization.proposal?.resource_drafts ?? []"
              :key="draft.id"
              class="resource-draft"
            >
              <strong>{{ draft.resource_id }}@{{ draft.proposed_version }}</strong>
              <small>{{ draft.status }} · {{ draft.target_node_id }}/{{ draft.target_slot }}</small>
              <div v-if="draft.status === 'PENDING_APPROVAL'" class="actions">
                <button @click="decideResourceDraft(draft.id, 'approve')">维护者批准</button>
                <button @click="decideResourceDraft(draft.id, 'reject')">拒绝</button>
              </div>
            </article>
          </article>
        </section>

        <section>
          <h2>沙箱测试</h2>
          <textarea v-model="sandboxInput" rows="5" class="code-input" />
          <button
            :disabled="busy || !build?.manifest || !readiness?.ready_for_test"
            @click="runSandbox"
          >
            运行当前 Revision
          </button>
          <pre v-if="sandboxTask">{{ JSON.stringify(sandboxOutput, null, 2) }}</pre>
          <ol v-if="sandboxSteps.length" class="execution-steps">
            <li v-for="step in sandboxSteps" :key="String(step.node_id)">
              <strong>{{ step.sequence }}. {{ step.node_id }}</strong>
              <span :class="['step-status', String(step.status).toLowerCase()]">
                {{ step.status }}
              </span>
              <small>{{ step.capability_id }}@{{ step.capability_version }}</small>
            </li>
          </ol>
        </section>
      </aside>
    </section>
  </main>
</template>
  CustomizationRequestView,
