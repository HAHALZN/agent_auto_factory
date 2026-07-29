<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'

import { api, newIdempotencyKey, post, postEventStream, subscribeEventStream } from './api'
import {
  capabilityPresentation,
  capabilityPresentationFor,
  stateFieldName,
  type CapabilityDisplayLocale,
  type CapabilityPresentation,
} from './capability-presentation'
import { capabilityDetailNavigation } from './capability-detail-navigation'
import { designMessagesAfterHandoff } from './conversation-handoff'
import {
  blueprintCanvasBusinessTitle,
  blueprintCandidateDisplayName,
  conciseBlueprintGoal,
  conciseRequirementGoal,
  resolveBlueprintNavigation,
} from './blueprint-navigation'
import ManifestDag from './components/ManifestDag.vue'
import BlueprintDag from './components/BlueprintDag.vue'
import { effectiveBlueprintBlockAccess } from './blueprint-access'
import {
  configurationFieldName,
  nodeEditability,
} from './node-editability'
import { useSessionStore } from './stores/session'
import type {
  AgentAnswer,
  AgentAdvisorFocus,
  BusinessBlockDetail,
  BlockGraphProposal,
  BlueprintBlock,
  BlueprintProposal,
  BuildView,
  BusinessTaskView,
  CapabilityAnswer,
  CapabilityManifest,
  ConversationRouteResponse,
  ConversationStreamEvent,
  RequirementAgentMode,
  ConversationSuggestedAction,
  DesignMessageView,
  DesignSessionView,
  DesignTurnAccepted,
  DesignTurnResult,
  DeploymentView,
  GraphCommand,
  GraphLayout,
  NextNodeCandidate,
  PlanCandidate,
  ModelRuntimeStatus,
  RequirementReadinessReport,
  SmartDeleteAnalysis,
  SmartDeleteOption,
  SolutionManifest,
  SolutionBlueprint,
} from './types'

type ProposalState = DesignTurnResult['proposal'] & { id?: string | null }
type ConstructionAction =
  | { action: 'focus_block'; block_id: string }
  | { action: 'return_parent' }
  | {
      action: 'select_candidate'
      candidate_id: string
      placement: 'after' | 'branch' | 'parallel'
      source_node_ids: string[]
      branch_paths: Array<{
        target_node_id: string
        condition: { operator: 'eq' | 'always'; path?: string; value?: unknown; operands: never[] }
        is_default: boolean
      }>
      parallel_branch_node_ids: string[]
      parallel_join_target_id: string | null
    }
  | { action: 'reject_candidate'; candidate_id: string }
  | { action: 'finish_block'; block_id: string }
  | { action: 'undo' }

type ConstructionWizardStep = 'candidate' | 'placement' | 'connection' | 'review'
type AutoBuildStatus = 'idle' | 'running' | 'waiting_decision' | 'paused' | 'completed'

type AutoBuildDecision = {
  kind: 'risk' | 'interaction' | 'structure'
  title: string
  question: string
  candidate: NextNodeCandidate
  reason: string
}

type SandboxMessage = {
  id: string
  role: 'user' | 'assistant'
  content: string
  status?: 'running' | 'succeeded' | 'failed' | 'cancelled'
  task?: BusinessTaskView
  events?: ConversationStreamEvent[]
}

type UploadedArtifact = {
  id: string
  filename: string
  content_type: string
}

type GeneralConversationMessage = {
  id: string
  role: 'user' | 'assistant'
  content: string
  contextHint?: string | null
  suggestedActions?: ConversationSuggestedAction[]
  capabilities?: CapabilityManifest[]
  streaming?: boolean
}

type RequirementConversationTab = {
  id: string
  title: string
  draft: string
  messages: GeneralConversationMessage[]
  pendingBuildMessage: string
  mode: RequirementAgentMode
  facts: Record<string, unknown>
  missingFacts: string[]
}

type PlanningStageStatus = 'pending' | 'running' | 'succeeded' | 'failed' | 'waiting_user'
type PlanningProgressMode = 'understanding' | 'workflow'

type PlanningStage = {
  id: string
  label: string
  status: PlanningStageStatus
  summary: string
}

const planningStageDefinitions: Array<Pick<PlanningStage, 'id' | 'label'>> = [
  { id: 'requirement_understanding', label: '理解需求' },
  { id: 'capability_retrieval', label: '检索流程与能力' },
  { id: 'goal_decomposition', label: '拆解业务目标' },
  { id: 'candidate_synthesis', label: '生成候选流程' },
  { id: 'graph_validation', label: '校验候选流程' },
  { id: 'candidate_ready', label: '候选流程就绪' },
]

function newPlanningStages(mode: PlanningProgressMode = 'understanding'): PlanningStage[] {
  const definitions = mode === 'workflow'
    ? planningStageDefinitions
    : planningStageDefinitions.slice(0, 1)
  return definitions.map((stage) => ({
    ...stage,
    status: 'pending',
    summary: '等待开始',
  }))
}

const auth = useSessionStore()
const busy = ref(false)
const processingLabel = ref('')
const lastProcessingLabel = ref('等待业务需求')
const processingElapsedSeconds = ref(0)
const error = ref('')
const notice = ref('')
const turnMessage = ref('')
const designSession = ref<DesignSessionView | null>(null)
const messages = ref<DesignMessageView[]>([])
const build = ref<BuildView | null>(null)
const proposal = ref<ProposalState | null>(null)
const proposalDetailsOpen = ref(false)
const blueprintProposal = ref<BlueprintProposal | null>(null)
const alternativeBlueprints = ref<BlueprintProposal[]>([])
const previewedBlueprintProposal = ref<BlueprintProposal | null>(null)
const blockProposal = ref<BlockGraphProposal | null>(null)
const nextNodeCandidates = ref<NextNodeCandidate[]>([])
const candidatePlacement = ref<Record<string, 'after' | 'branch' | 'parallel'>>({})
const candidateForkNode = ref<Record<string, string>>({})
const candidatePeerNode = ref<Record<string, string>>({})
const candidateJoinNode = ref<Record<string, string>>({})
const candidateConditionField = ref<Record<string, string>>({})
const candidateConditionValue = ref<Record<string, string>>({})
const constructionWizardStep = ref<ConstructionWizardStep>('candidate')
const constructionWizardCandidate = ref<NextNodeCandidate | null>(null)
const constructionWizardQuestionOpen = ref(false)
const constructionWizardQuestion = ref('')
const autoBuildStatus = ref<AutoBuildStatus>('idle')
const autoBuildDecision = ref<AutoBuildDecision | null>(null)
const autoBuildStepCount = ref(0)
const autoBuildSummary = ref('确认计划后，系统会默认按串行方式自动构建。')
const autoBuildReviewedRuleBlocks = ref<string[]>([])
const selectedBlueprintBlockId = ref<string | null>(null)
const recommendedPlan = ref<PlanCandidate | null>(null)
const alternativePlans = ref<PlanCandidate[]>([])
const selectedPlan = ref<PlanCandidate | null>(null)
const readiness = ref<RequirementReadinessReport | null>(null)
const capabilityAnswer = ref<CapabilityAnswer | null>(null)
const agentAnswer = ref<AgentAnswer | null>(null)
const smartDeleteAnalysis = ref<SmartDeleteAnalysis | null>(null)
const selectedDeleteOption = ref<SmartDeleteOption | null>(null)
const capabilities = ref<CapabilityManifest[]>([])
const modelRuntimeStatus = ref<ModelRuntimeStatus | null>(null)
const capabilityDisplayLocale = ref<CapabilityDisplayLocale>('en')
const inspectedCapability = ref<CapabilityManifest | null>(null)
const selectedBusinessBlock = ref<BusinessBlockDetail | null>(null)
const capabilityDetailReturnBlock = ref<BusinessBlockDetail | null>(null)
const selectedNodeIds = ref<string[]>([])
const agentAdvisorFocus = ref<AgentAdvisorFocus | null>(null)
const advisorProposalFocus = ref<AgentAdvisorFocus | null>(null)
const pendingCommands = ref<GraphCommand[]>([])
const pendingLayout = ref<GraphLayout>({ nodes: [] })
const sandboxMessage = ref('')
const sandboxTask = ref<BusinessTaskView | null>(null)
const sandboxMessages = ref<SandboxMessage[]>([])
const sandboxEntrypoint = ref('')
const sandboxPaperFilename = ref('sandbox-paper.txt')
const sandboxPaperText = ref('')
const sandboxFile = ref<File | null>(null)
const sandboxExpectedNodeIds = ref<string[]>([])
const sandboxExecutedNodeIds = ref<string[]>([])
const planningStages = ref<PlanningStage[]>(newPlanningStages())
const planningProgressMode = ref<PlanningProgressMode>('understanding')
const planningProgressStarted = ref(false)
const activeBusinessTaskId = ref<string | null>(null)
const chatMessagesElement = ref<HTMLElement | null>(null)
let requirementConversationSequence = 0
let chatScrollFrame: number | null = null
let autoBuildTimer: number | null = null

function createRequirementConversationTab(): RequirementConversationTab {
  requirementConversationSequence += 1
  return {
    id: `requirement-${newIdempotencyKey()}`,
    title: `对话 ${requirementConversationSequence}`,
    draft: '',
    messages: [],
    pendingBuildMessage: '',
    mode: 'general',
    facts: {},
    missingFacts: [],
  }
}

const initialRequirementConversation = createRequirementConversationTab()
const requirementConversationTabs = ref<RequirementConversationTab[]>([
  initialRequirementConversation,
])
const activeRequirementConversationId = ref(initialRequirementConversation.id)
const activeRequirementConversation = computed(() => {
  return (
    requirementConversationTabs.value.find(
      (item) => item.id === activeRequirementConversationId.value,
    ) ?? requirementConversationTabs.value[0]
  )
})
const goal = computed<string>({
  get: () => activeRequirementConversation.value.draft,
  set: (value) => {
    activeRequirementConversation.value.draft = value
  },
})
const generalMessages = computed(() => activeRequirementConversation.value.messages)
const displayedDesignMessages = computed(() =>
  designMessagesAfterHandoff(generalMessages.value, messages.value),
)

function scheduleChatScrollToBottom(): void {
  void nextTick(() => {
    if (chatScrollFrame !== null) window.cancelAnimationFrame(chatScrollFrame)
    chatScrollFrame = window.requestAnimationFrame(() => {
      const container = chatMessagesElement.value
      if (container) {
        container.scrollTo({ top: container.scrollHeight, behavior: 'smooth' })
      }
      chatScrollFrame = null
    })
  })
}

watch(
  () => [
    generalMessages.value.map((message) => `${message.id}:${message.content}:${message.streaming}`).join('|'),
    displayedDesignMessages.value.map((message) => `${message.id}:${message.content}`).join('|'),
  ],
  scheduleChatScrollToBottom,
  { flush: 'post' },
)
const pendingBuildMessage = computed<string>({
  get: () => activeRequirementConversation.value.pendingBuildMessage,
  set: (value) => {
    activeRequirementConversation.value.pendingBuildMessage = value
  },
})
const requirementFacts = computed<Record<string, unknown>>({
  get: () => activeRequirementConversation.value.facts,
  set: (value) => {
    activeRequirementConversation.value.facts = value
  },
})
const deployments = ref<DeploymentView[]>([])
const deploymentName = ref('')
let processingStartedAt = 0
let processingTimer: number | null = null
let activeOperationToken = 0
const activeTaskStreamClosers = new Set<() => void>()
let activeConversationAbort: AbortController | null = null

const currentManifest = computed(() => build.value?.manifest ?? designSession.value?.manifest ?? null)
const candidateManifest = computed(
  () => selectedPlan.value?.manifest ?? proposal.value?.manifest ?? selectedDeleteOption.value?.manifest ?? null,
)
const canvasManifest = computed(() => currentManifest.value ?? candidateManifest.value)
const activeBlueprint = computed<SolutionBlueprint | null>(
  () => previewedBlueprintProposal.value?.candidate
    ?? blueprintProposal.value?.candidate
    ?? designSession.value?.blueprint
    ?? build.value?.blueprint
    ?? null,
)
const activeBlueprintCanvasTitle = computed(() => activeBlueprint.value
  ? blueprintCanvasBusinessTitle(
      activeBlueprint.value,
      designSession.value?.requirement.business_goal,
    )
  : '')
const blueprintNavigation = computed(() => resolveBlueprintNavigation(
  activeBlueprint.value,
  selectedBlueprintBlockId.value,
  designSession.value?.construction_state.focused_block_id ?? null,
))
const selectedBlueprintBlock = computed(() => blueprintNavigation.value.selectedBlock)
const focusedBlueprintBlock = computed(() => blueprintNavigation.value.focusedBlock)
const blueprintBlockAccess = computed(() => activeBlueprint.value
  ? effectiveBlueprintBlockAccess(
      activeBlueprint.value,
      designSession.value?.construction_state.block_access,
      designSession.value?.construction_state.focused_block_id ?? null,
    )
  : [])
const selectedBlueprintBlockAccess = computed(() => blueprintBlockAccess.value.find(
  (item) => item.block_id === selectedBlueprintBlock.value?.id,
) ?? null)
const focusedBlockDraft = computed(() => {
  const blockId = focusedBlueprintBlock.value?.id
  if (!blockId) return null
  if (blockProposal.value?.block_id === blockId) return blockProposal.value.candidate
  return designSession.value?.block_subgraphs.find((draft) => draft.block_id === blockId) ?? null
})
const focusedBlockManifest = computed<SolutionManifest | null>(() => {
  const blueprint = activeBlueprint.value
  const block = focusedBlueprintBlock.value
  if (!blueprint || !block) return null
  const draft = focusedBlockDraft.value
  return {
    id: `${blueprint.id}.${block.id}`,
    version: blueprint.version,
    name: block.display_name,
    description: block.description,
    nodes: draft?.nodes ?? [],
    edges: draft?.edges ?? [],
    entrypoints: [{
      name: 'block',
      input_schema_ref: 'schemas/generic-structured-input.v1.json',
      output_schema_ref: 'schemas/generic-structured-output.v1.json',
      start_nodes: draft?.start_nodes ?? [],
    }],
    business_blocks: [],
  }
})
const showConstructionCanvas = computed(
  () => Boolean(activeBlueprint.value)
    && designSession.value?.construction_state.phase !== 'MANIFEST_COMPILED',
)
const constructionWizardActive = computed(
  () => showConstructionCanvas.value && Boolean(focusedBlueprintBlock.value),
)
const constructionWizardCandidates = computed(() => nextNodeCandidates.value.slice(0, 4))
const constructionPreviewCandidates = computed(() => {
  if (blockProposal.value) return []
  if (constructionWizardCandidate.value) return [constructionWizardCandidate.value]
  return constructionWizardCandidates.value
})
const constructionWizardPlacement = computed<'after' | 'branch' | 'parallel'>(() => {
  const candidate = constructionWizardCandidate.value
  return candidate
    ? candidatePlacement.value[candidate.candidate_id] ?? 'after'
    : 'after'
})
const constructionWizardStepIndex = computed(() => {
  const indexes: Record<ConstructionWizardStep, number> = {
    candidate: 1,
    placement: 2,
    connection: 3,
    review: 4,
  }
  return indexes[constructionWizardStep.value]
})
const constructionWizardCanContinue = computed(() => {
  const candidate = constructionWizardCandidate.value
  if (!candidate) return false
  const candidateId = candidate.candidate_id
  const source = candidateForkNode.value[candidateId] ?? ''
  const peer = candidatePeerNode.value[candidateId] ?? ''
  if (constructionWizardPlacement.value === 'branch') {
    return Boolean(source && peer && candidateConditionField.value[candidateId]?.trim())
  }
  if (constructionWizardPlacement.value === 'parallel') {
    return Boolean(source && peer && candidateJoinNode.value[candidateId])
  }
  return true
})
const autoBuildActive = computed(
  () => autoBuildStatus.value === 'running' || autoBuildStatus.value === 'waiting_decision',
)
const smartDeleteUnavailableReason = computed(() => {
  if (proposal.value || selectedDeleteOption.value) {
    return '当前候选流程尚未应用，请先点击“应用为新版本”，再进行智能删除或关联流程分析。'
  }
  if (!build.value?.current_manifest_revision) {
    return '当前流程尚无已应用版本，请先生成候选流程并点击“应用为新版本”。'
  }
  return ''
})
const activeSandboxEntrypoint = computed(() => {
  const entrypoints = build.value?.manifest?.entrypoints ?? []
  return entrypoints.find((item) => item.name === sandboxEntrypoint.value) ?? entrypoints[0] ?? null
})
const sandboxInputMode = computed<'message' | 'paper' | 'artifact'>(() => {
  const schema = activeSandboxEntrypoint.value?.input_schema_ref?.toLowerCase() ?? ''
  if (schema.includes('paper')) return 'paper'
  if (schema.includes('artifact') || schema.includes('file')) return 'artifact'
  return 'message'
})
const sandboxInputReady = computed(() => {
  if (!activeSandboxEntrypoint.value) return false
  if (sandboxInputMode.value === 'message') return Boolean(sandboxMessage.value.trim())
  return Boolean(
    sandboxPaperFilename.value.trim() && (sandboxFile.value || sandboxPaperText.value.trim()),
  )
})
const selectedAgentNodeIds = computed(() => {
  const manifest = candidateManifest.value ?? currentManifest.value
  if (!manifest) return []
  return selectedNodeIds.value.filter((nodeId) => {
    const node = manifest.nodes.find((item) => item.id === nodeId)
    if (!node) return false
    const capability = capabilities.value.find(
      (item) =>
        item.id === node.capability.id && item.version === node.capability.version,
    )
    return capability?.kind === 'agent' || node.capability.id === 'control.dynamic-agent'
  })
})
const selectedDynamicAgent = computed(() => {
  if (selectedNodeIds.value.length !== 1 || !canvasManifest.value) return null
  const node = canvasManifest.value.nodes.find(
    (item) => item.id === selectedNodeIds.value[0],
  )
  return node?.capability.id === 'control.dynamic-agent' ? node : null
})
const agentAdvisorQuestion = computed(() => {
  if (!selectedDynamicAgent.value || !agentAdvisorFocus.value) return null
  return {
    goal: '你希望这个 Agent 最终负责什么业务目标？请直接用业务语言描述。',
    budget: '为了控制执行成本，它最多可以执行多少步，或最多运行多久？',
    capabilities: '它只允许调用哪些原子能力？直接写业务名称即可。',
  }[agentAdvisorFocus.value]
})
const agentAdvisorStepName = computed(() => {
  if (!agentAdvisorFocus.value) return ''
  return {
    goal: '职责范围',
    budget: '执行预算',
    capabilities: '能力范围',
  }[agentAdvisorFocus.value]
})
const displayedProcessingLabel = computed(
  () => processingLabel.value || lastProcessingLabel.value,
)
const displayedProcessingStatus = computed(() => {
  if (busy.value) return `正在分析 · 已处理 ${formatElapsed(processingElapsedSeconds.value)}`
  if (planningProgressMode.value === 'understanding') {
    return '本轮需求理解已结束；你可以继续提问或开始构建流程。'
  }
  return '本轮流程构建已结束；你可以继续调整流程。'
})
const isWorkflowPlanning = computed(() => planningProgressMode.value === 'workflow')
const showPlanningBanner = computed(() => busy.value || planningProgressStarted.value)
const inspectedCapabilityPresentation = computed<CapabilityPresentation | null>(() =>
  inspectedCapability.value
    ? capabilityPresentationFor(inspectedCapability.value, capabilityDisplayLocale.value)
    : null,
)
const inspectedCapabilityNavigation = computed(() =>
  capabilityDetailNavigation(capabilityDetailReturnBlock.value),
)
const selectedNodePermission = computed(() => {
  if (selectedNodeIds.value.length !== 1 || !canvasManifest.value) return null
  const node = canvasManifest.value.nodes.find(
    (item) => item.id === selectedNodeIds.value[0],
  )
  if (!node) return null
  return nodeEditability(node, canvasManifest.value, capabilities.value)
})

function startProcessing(
  label: string,
  mode: PlanningProgressMode = 'understanding',
): void {
  if (processingTimer !== null) window.clearInterval(processingTimer)
  processingLabel.value = label
  lastProcessingLabel.value = label
  processingElapsedSeconds.value = 0
  planningProgressMode.value = mode
  planningProgressStarted.value = true
  planningStages.value = newPlanningStages(mode)
  processingStartedAt = Date.now()
  processingTimer = window.setInterval(() => {
    processingElapsedSeconds.value = Math.floor(
      (Date.now() - processingStartedAt) / 1000,
    )
  }, 250)
}

function stopProcessing(): void {
  if (processingLabel.value) lastProcessingLabel.value = processingLabel.value
  if (processingTimer !== null) window.clearInterval(processingTimer)
  processingTimer = null
  processingLabel.value = ''
}

function formatElapsed(seconds: number): string {
  const minutes = Math.floor(seconds / 60)
  const remainder = seconds % 60
  return `${String(minutes).padStart(2, '0')}:${String(remainder).padStart(2, '0')}`
}

async function perform(
  action: () => Promise<void>,
  label = '正在处理请求',
  progressMode: PlanningProgressMode = 'understanding',
): Promise<void> {
  const operationToken = ++activeOperationToken
  busy.value = true
  startProcessing(label, progressMode)
  error.value = ''
  notice.value = ''
  try {
    await action()
  } catch (reason) {
    if (operationToken !== activeOperationToken) return
    error.value = reason instanceof Error ? reason.message : String(reason)
  } finally {
    if (operationToken !== activeOperationToken) return
    busy.value = false
    stopProcessing()
  }
}

async function stopCurrentOperation(): Promise<void> {
  if (!busy.value) return
  const taskId = activeBusinessTaskId.value
  const activeStage = planningStages.value.find((stage) => stage.status === 'running')
  if (activeStage) {
    activeStage.status = 'waiting_user'
    activeStage.summary = '已暂停，等待新的操作。'
  }
  activeOperationToken += 1
  activeConversationAbort?.abort()
  activeConversationAbort = null
  closeTaskStreams()
  busy.value = false
  stopProcessing()
  if (!taskId) {
    notice.value = '已暂停当前分析。'
    return
  }
  try {
    await post<BusinessTaskView>(
      `/tasks/api/v1/business-tasks/${taskId}/cancel`,
      { reason: '用户暂停当前分析' },
      { 'Idempotency-Key': newIdempotencyKey() },
    )
    notice.value = '已暂停当前分析，并已请求取消后台任务。'
  } catch {
    notice.value = '已暂停页面等待；后台任务的取消请求未完成。'
  }
}

function handleInitialComposerEnter(): void {
  if (busy.value) {
    void stopCurrentOperation()
    return
  }
  void routeInitialMessage()
}

function handleDesignComposerEnter(): void {
  if (busy.value) {
    void stopCurrentOperation()
    return
  }
  void sendDesignTurn()
}

async function ensureLogin(): Promise<void> {
  if (!auth.authenticated) await auth.login('designer@example.test')
}

async function waitForTask(taskId: string): Promise<BusinessTaskView> {
  activeBusinessTaskId.value = taskId
  try {
    return await waitForTaskStream(taskId, (event) => {
      processingLabel.value = event.display.summary || event.display.title
      updatePlanningProgress(event)
    })
  } finally {
    if (activeBusinessTaskId.value === taskId) activeBusinessTaskId.value = null
  }
}

function updatePlanningProgress(event: ConversationStreamEvent): void {
  const stageId = event.payload.stage
  const status = event.payload.status
  if (typeof stageId !== 'string' || typeof status !== 'string') return
  if (!['pending', 'running', 'succeeded', 'failed', 'waiting_user'].includes(status)) return
  setPlanningStage(
    stageId,
    status as PlanningStageStatus,
    event.display.summary || event.display.title,
  )
}

function setPlanningStage(
  stageId: string,
  status: PlanningStageStatus,
  summary: string,
): void {
  const stage = planningStages.value.find((item) => item.id === stageId)
  if (!stage) return
  stage.status = status
  stage.summary = summary
}

function waitForTaskStream(
  taskId: string,
  onEvent: (event: ConversationStreamEvent) => void,
): Promise<BusinessTaskView> {
  return new Promise((resolve, reject) => {
    let settled = false
    let close: () => void = () => {}
    let timeout: number | null = null
    const cleanup = () => {
      if (timeout !== null) window.clearTimeout(timeout)
      close()
      activeTaskStreamClosers.delete(cancel)
    }
    const cancel = () => {
      if (settled) return
      settled = true
      cleanup()
      reject(new Error('已停止当前操作'))
    }
    close = subscribeEventStream(
      `/tasks/api/v1/business-tasks/${taskId}/events/stream`,
      (event) => {
        onEvent(event)
        const status = event.payload.task_status
        if (
          typeof status === 'string' &&
          ['SUCCEEDED', 'FAILED', 'CANCELLED'].includes(status) &&
          !settled
        ) {
          settled = true
          cleanup()
          void api<BusinessTaskView>(`/tasks/api/v1/business-tasks/${taskId}`)
            .then(resolve)
            .catch(reject)
        }
      },
    )
    timeout = window.setTimeout(() => {
      if (settled) return
      settled = true
      cleanup()
      reject(new Error('算法任务执行超时'))
    }, 5 * 60_000)
    activeTaskStreamClosers.add(cancel)
  })
}

function closeTaskStreams(): void {
  for (const close of activeTaskStreamClosers) close()
  activeTaskStreamClosers.clear()
}

function consumeDesignResult(task: BusinessTaskView): void {
  if (task.status !== 'SUCCEEDED' || !task.result) {
    throw new Error(String(task.error?.message ?? '对话设计失败'))
  }
  const result = task.result as unknown as DesignTurnResult
  readiness.value = result.readiness
  capabilityAnswer.value = result.capability_answer ?? null
  agentAnswer.value = result.agent_answer ?? null
  smartDeleteAnalysis.value = result.smart_delete_analysis ?? null
  recommendedPlan.value = result.recommended_plan ?? null
  alternativePlans.value = result.alternative_plans ?? []
  blueprintProposal.value = result.blueprint_proposal ?? null
  alternativeBlueprints.value = result.alternative_blueprints ?? []
  previewedBlueprintProposal.value = result.blueprint_proposal ?? null
  blockProposal.value = result.block_proposal ?? null
  const resultCandidates = result.next_node_candidates ?? []
  nextNodeCandidates.value = resultCandidates
  candidatePlacement.value = Object.fromEntries(
    resultCandidates.map((candidate) => [
      candidate.candidate_id,
      candidatePlacement.value[candidate.candidate_id] ?? candidate.placement ?? 'after',
    ]),
  )
  if (result.block_proposal) {
    constructionWizardStep.value = 'review'
  } else if (resultCandidates.length) {
    const selectedCandidateId = constructionWizardCandidate.value?.candidate_id
    const stillEligible = resultCandidates.some(
      (candidate) => candidate.candidate_id === selectedCandidateId,
    )
    if (!stillEligible) resetConstructionWizard()
  } else if (!result.construction_state?.focused_block_id) {
    resetConstructionWizard()
  }
  selectedBlueprintBlockId.value =
    result.construction_state?.focused_block_id ?? selectedBlueprintBlockId.value
  if (autoBuildStatus.value === 'running') scheduleAutomaticConstruction()
  selectedPlan.value = recommendedPlan.value
  selectedDeleteOption.value =
    result.smart_delete_analysis?.options.find((item) => item.recommended) ??
    result.smart_delete_analysis?.options[0] ??
    null
  if (result.response_kind === 'SMART_DELETE_ANALYSIS') {
    proposal.value = null
    proposalDetailsOpen.value = false
  }
  if (
    result.response_kind === 'CAPABILITY_ANSWER' ||
    result.response_kind === 'AGENT_ANSWER' ||
    result.response_kind === 'SMART_DELETE_ANALYSIS'
  ) return
  proposal.value = result.proposal
    ? { ...result.proposal, id: result.proposal_id }
    : null
  proposalDetailsOpen.value = false
}

function resetConstructionWizard(): void {
  constructionWizardStep.value = 'candidate'
  constructionWizardCandidate.value = null
  constructionWizardQuestionOpen.value = false
  constructionWizardQuestion.value = ''
}

function selectConstructionWizardCandidate(candidate: NextNodeCandidate): void {
  if (busy.value || blockProposal.value) return
  constructionWizardCandidate.value = candidate
  candidatePlacement.value[candidate.candidate_id] =
    candidatePlacement.value[candidate.candidate_id] ?? 'after'
  constructionWizardStep.value = 'placement'
  notice.value = `已选择“${candidate.display_name}”。请决定它在当前业务块中的运行方式。`
}

function selectConstructionWizardPlacement(
  placement: 'after' | 'branch' | 'parallel',
): void {
  const candidate = constructionWizardCandidate.value
  if (!candidate || busy.value || blockProposal.value) return
  candidatePlacement.value[candidate.candidate_id] = placement
  constructionWizardStep.value = placement === 'after' ? 'review' : 'connection'
}

function previousConstructionWizardStep(): void {
  if (busy.value) return
  if (constructionWizardStep.value === 'placement') {
    constructionWizardStep.value = 'candidate'
    constructionWizardCandidate.value = null
    return
  }
  if (constructionWizardStep.value === 'connection') {
    constructionWizardStep.value = 'placement'
    return
  }
  if (constructionWizardStep.value === 'review' && !blockProposal.value) {
    constructionWizardStep.value = constructionWizardPlacement.value === 'after'
      ? 'placement'
      : 'connection'
  }
}

function continueConstructionWizard(): void {
  if (!constructionWizardCanContinue.value) return
  constructionWizardStep.value = 'review'
}

async function askConstructionWizard(): Promise<void> {
  const question = constructionWizardQuestion.value.trim()
  if (!question || !designSession.value || busy.value) return
  resetConstructionWizard()
  await submitDesignTurn(question, null)
}

function cancelBlockProposal(): void {
  blockProposal.value = null
  constructionWizardStep.value = 'review'
}

function candidateRequiresAutoBuildDecision(candidate: NextNodeCandidate): AutoBuildDecision | null {
  const capability = capabilities.value.find(
    (item) => item.id === candidate.capability.id && item.version === candidate.capability.version,
  )
  if (candidate.warnings.length) {
    return {
      kind: 'risk',
      title: '需要确认高风险能力',
      question: `“${candidate.display_name}”${candidate.warnings.join('，')}。是否仍按默认串行方式加入流程？`,
      candidate,
      reason: candidate.warnings.join('；'),
    }
  }
  if (capability?.execution_profile?.requires_interaction) {
    return {
      kind: 'interaction',
      title: '需要确认交互步骤',
      question: `“${candidate.display_name}”需要运行时交互。是否将它作为串行步骤加入并在运行时等待处理？`,
      candidate,
      reason: '能力声明需要交互',
    }
  }
  const requirementText = JSON.stringify(designSession.value?.requirement ?? {})
  const blockId = focusedBlueprintBlock.value?.id
  if (
    blockId
    && !autoBuildReviewedRuleBlocks.value.includes(blockId)
    && /(如果|条件|分支|失败|异常|否则|并行|审批|人工|写入|支付|删除)/.test(requirementText)
  ) {
    return {
      kind: 'structure',
      title: '需求中存在特殊处理规则',
      question: `当前需求包含条件、异常或审批描述。是否先按默认串行方式加入“${candidate.display_name}”，并把特殊规则留待下一步确认？`,
      candidate,
      reason: '检测到条件、异常、并行或审批相关业务规则',
    }
  }
  return null
}

function pauseAutomaticConstruction(summary = '已暂停自动构建，可改为手动选择后续能力。'): void {
  autoBuildStatus.value = 'paused'
  autoBuildDecision.value = null
  autoBuildSummary.value = summary
  if (autoBuildTimer !== null) window.clearTimeout(autoBuildTimer)
  autoBuildTimer = null
}

function resumeAutomaticConstruction(): void {
  if (busy.value || autoBuildStatus.value === 'completed') return
  autoBuildDecision.value = null
  autoBuildStatus.value = 'running'
  autoBuildSummary.value = '继续按默认串行路径自动构建。'
  scheduleAutomaticConstruction()
}

function scheduleAutomaticConstruction(): void {
  if (autoBuildStatus.value !== 'running' || autoBuildTimer !== null) return
  autoBuildTimer = window.setTimeout(() => {
    autoBuildTimer = null
    if (busy.value) {
      scheduleAutomaticConstruction()
      return
    }
    void continueAutomaticConstruction()
  }, 100)
}

async function continueAutomaticConstruction(): Promise<void> {
  if (busy.value || autoBuildStatus.value !== 'running') return
  if (autoBuildStepCount.value >= 30) {
    pauseAutomaticConstruction('已达到单个流程 30 个原子能力的限制，请人工确认后续设计。')
    return
  }
  try {
    if (blockProposal.value) {
      if (!blockProposal.value.validation.valid) {
        pauseAutomaticConstruction('自动生成的局部提案未通过校验，请查看并人工处理。')
        return
      }
      autoBuildSummary.value = '局部提案校验通过，正在写入当前业务块。'
      await applyBlockProposal()
      return
    }

    if (!focusedBlueprintBlock.value) {
      const nextBlock = activeBlueprint.value?.blocks.find((block) => {
        const access = blueprintBlockAccess.value.find((item) => item.block_id === block.id)
        return block.status !== 'CONFIRMED' && Boolean(access?.allowed)
      })
      if (!nextBlock) {
        autoBuildStatus.value = 'completed'
        autoBuildSummary.value = '所有业务块均已完成自动构建，正在等待最终编译结果。'
        return
      }
      autoBuildSummary.value = `正在构建业务块“${nextBlock.display_name}”。`
      await focusBlueprintBlock(nextBlock)
      return
    }

    if (nextNodeCandidates.value.length) {
      const candidate = nextNodeCandidates.value[0]!
      const decision = candidateRequiresAutoBuildDecision(candidate)
      if (decision) {
        autoBuildDecision.value = decision
        autoBuildStatus.value = 'waiting_decision'
        autoBuildSummary.value = '自动构建已暂停，等待关键业务决策。'
        return
      }
      constructionWizardCandidate.value = candidate
      candidatePlacement.value[candidate.candidate_id] = 'after'
      constructionWizardStep.value = 'review'
      autoBuildStepCount.value += 1
      autoBuildSummary.value = `正在按默认串行方式加入“${candidate.display_name}”。`
      await chooseNextCandidate(candidate)
      return
    }

    autoBuildSummary.value = `正在校验业务块“${focusedBlueprintBlock.value.display_name}”是否完成。`
    await finishFocusedBlock()
  } catch (reason) {
    pauseAutomaticConstruction(
      `自动构建已暂停：${reason instanceof Error ? reason.message : String(reason)}`,
    )
  }
}

function startAutomaticConstruction(): void {
  autoBuildStepCount.value = 0
  autoBuildDecision.value = null
  autoBuildReviewedRuleBlocks.value = []
  autoBuildStatus.value = 'running'
  autoBuildSummary.value = '计划已确认，正在按默认串行路径自动构建。'
  scheduleAutomaticConstruction()
}

async function acceptAutoBuildDecision(): Promise<void> {
  const decision = autoBuildDecision.value
  if (!decision || busy.value) return
  autoBuildDecision.value = null
  if (
    decision.kind === 'structure'
    && focusedBlueprintBlock.value
    && !autoBuildReviewedRuleBlocks.value.includes(focusedBlueprintBlock.value.id)
  ) {
    autoBuildReviewedRuleBlocks.value = [
      ...autoBuildReviewedRuleBlocks.value,
      focusedBlueprintBlock.value.id,
    ]
  }
  autoBuildStatus.value = 'running'
  constructionWizardCandidate.value = decision.candidate
  candidatePlacement.value[decision.candidate.candidate_id] = 'after'
  constructionWizardStep.value = 'review'
  autoBuildStepCount.value += 1
  autoBuildSummary.value = `已采用默认串行策略，正在加入“${decision.candidate.display_name}”。`
  await chooseNextCandidate(decision.candidate)
}

function previewPlan(candidate: PlanCandidate): void {
  selectedPlan.value = candidate
  proposalDetailsOpen.value = true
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
  selectedBlueprintBlockId.value = designSession.value.construction_state.focused_block_id
  await loadDeployments()
}

async function loadDeployments(): Promise<void> {
  if (!build.value?.id) {
    deployments.value = []
    return
  }
  deployments.value = await api<DeploymentView[]>(
    `/builder/api/v1/deployments?build_id=${build.value.id}`,
  )
}

async function deployPublishedAgent(): Promise<void> {
  if (!build.value?.id || !deploymentName.value.trim()) return
  await perform(async () => {
    await ensureLogin()
    const deployment = await post<DeploymentView>(
      `/builder/api/v1/builds/${build.value?.id}/deployments`,
      {
        name: deploymentName.value.trim(),
        exposure: 'private',
        replicas: 1,
        max_concurrency: 10,
        auth_policy: 'jwt_required',
      },
      { 'Idempotency-Key': newIdempotencyKey() },
    )
    deployments.value = [deployment, ...deployments.value.filter((item) => item.id !== deployment.id)]
    notice.value = deployment.status === 'READY'
      ? 'Agent 已部署，可复制调用地址。'
      : `部署未就绪：${deployment.failure_detail ?? deployment.status}`
  }, '正在构建并启动 Agent 服务')
}

async function stopDeployment(deployment: DeploymentView): Promise<void> {
  await perform(async () => {
    const updated = await post<DeploymentView>(
      `/builder/api/v1/deployments/${deployment.id}/stop`,
      undefined,
      { 'Idempotency-Key': newIdempotencyKey() },
    )
    deployments.value = deployments.value.map((item) => item.id === updated.id ? updated : item)
  }, '正在停止 Agent 服务')
}

function addRequirementConversation(): void {
  if (designSession.value) return
  const conversation = createRequirementConversationTab()
  requirementConversationTabs.value.push(conversation)
  activeRequirementConversationId.value = conversation.id
}

function selectRequirementConversation(conversationId: string): void {
  if (busy.value || designSession.value) return
  activeRequirementConversationId.value = conversationId
}

function closeRequirementConversation(conversationId: string): void {
  if (
    busy.value
    || designSession.value
    || requirementConversationTabs.value.length === 1
  ) return
  const index = requirementConversationTabs.value.findIndex(
    (item) => item.id === conversationId,
  )
  if (index < 0) return
  requirementConversationTabs.value.splice(index, 1)
  if (activeRequirementConversationId.value === conversationId) {
    const nextIndex = Math.min(index, requirementConversationTabs.value.length - 1)
    activeRequirementConversationId.value = requirementConversationTabs.value[nextIndex].id
  }
}

function requirementConversationTitle(message: string): string {
  const normalized = message.replace(/\s+/g, ' ').trim()
  const characters = [...normalized]
  return characters.length > 12
    ? `${characters.slice(0, 12).join('')}…`
    : normalized
}

async function createDesignSession(message = goal.value.trim()): Promise<void> {
  if (!message) return
  if (goal.value.trim() === message) goal.value = ''
  await perform(async () => {
    await ensureLogin()
    const accepted = await post<DesignTurnAccepted>(
      `/builder/api/v1/workspaces/${auth.workspaceId}/design-sessions`,
      {
        message,
        confirmed_facts: requirementFacts.value,
        solution_version: '1.0.0',
      },
      { 'Idempotency-Key': newIdempotencyKey() },
    )
    const task = await waitForTask(accepted.business_task_id)
    consumeDesignResult(task)
    await refreshSession(accepted.build_id)
    pendingBuildMessage.value = ''
    notice.value = proposal.value
      ? '候选流程已生成，确认后才会成为 Manifest Revision 1'
      : '需求已记录，请继续回答澄清问题'
  }, '正在理解需求并生成候选流程', 'workflow')
}

async function sendDesignTurn(): Promise<void> {
  if (busy.value || !designSession.value || !turnMessage.value.trim()) return
  const message = turnMessage.value.trim()
  const activeAdvisorFocus = selectedDynamicAgent.value ? agentAdvisorFocus.value : null
  turnMessage.value = ''
  if (!activeAdvisorFocus) {
    const route = await routeConversation(message, true)
    if (!route) return
    if (route.intent === 'GENERAL_QA' || route.intent === 'CAPABILITY_QA') return
  }
  await submitDesignTurn(message, activeAdvisorFocus)
}

async function submitDesignTurn(
  message: string,
  activeAdvisorFocus: AgentAdvisorFocus | null,
  constructionAction: ConstructionAction | null = null,
): Promise<void> {
  await perform(async () => {
    const accepted = await post<DesignTurnAccepted>(
      `/builder/api/v1/design-sessions/${designSession.value?.build_id}/turns`,
      {
        message,
        requirement_base_version: designSession.value?.requirement_version,
        manifest_base_revision: designSession.value?.manifest_revision ?? 0,
        blueprint_base_revision: designSession.value?.blueprint_revision ?? 0,
        selected_node_ids: selectedNodeIds.value,
        selected_block_ids: selectedBlueprintBlockId.value
          ? [selectedBlueprintBlockId.value]
          : [],
        agent_advisor_focus: activeAdvisorFocus,
        proposal_id: proposal.value?.id ?? null,
        construction_action: constructionAction,
      },
      { 'Idempotency-Key': newIdempotencyKey() },
    )
    await refreshSession(accepted.build_id)
    const task = await waitForTask(accepted.business_task_id)
    consumeDesignResult(task)
    if (proposal.value && activeAdvisorFocus) {
      advisorProposalFocus.value = activeAdvisorFocus
    }
    await refreshSession(accepted.build_id)
  }, '正在理解对话并计算流程修改', 'workflow')
}

async function confirmBlueprint(
  candidate: BlueprintProposal,
  automatic = false,
): Promise<void> {
  if (!designSession.value) return
  await perform(async () => {
    await post(
      `/builder/api/v1/design-sessions/${designSession.value?.build_id}/construction-proposals/${candidate.proposal_id}/apply`,
      undefined,
      { 'Idempotency-Key': newIdempotencyKey() },
    )
    blueprintProposal.value = null
    alternativeBlueprints.value = []
    previewedBlueprintProposal.value = null
    await refreshSession(designSession.value!.build_id)
    notice.value = '父业务流程已整体确认。双击业务块，开始逐步选择内部原子能力。'
  }, '正在确认父业务流程')
  if (automatic && !error.value) startAutomaticConstruction()
}

function previewBlueprint(candidate: BlueprintProposal): void {
  if (busy.value) return
  previewedBlueprintProposal.value = candidate
  selectedBlueprintBlockId.value = null
  notice.value = `画布正在预览“${blueprintCandidateDisplayName(
    candidate.candidate.name,
    candidate.candidate.blocks,
  )}”`
}

async function focusBlueprintBlock(block: BlueprintBlock): Promise<void> {
  if (!designSession.value || busy.value) return
  if (blueprintProposal.value) {
    notice.value = '请先整体确认父业务流程，再进入业务块选择原子能力。'
    return
  }
  const access = blueprintBlockAccess.value.find((item) => item.block_id === block.id)
  if (access && !access.allowed) {
    notice.value = access.reason
    return
  }
  selectedBlueprintBlockId.value = block.id
  resetConstructionWizard()
  blockProposal.value = null
  await submitDesignTurn(
    `进入“${block.display_name}”并推荐下一个原子能力`,
    null,
    { action: 'focus_block', block_id: block.id },
  )
}

function selectBlueprintBlock(block: BlueprintBlock): void {
  selectedBlueprintBlockId.value = block.id
}

function prepareBlueprintBlockAdjustment(block: BlueprintBlock): void {
  turnMessage.value = `请调整“${block.display_name}”业务块：`
  notice.value = '已在业务需求对话框中填入调整模板，请补充后发送。'
}

async function returnToBlueprint(): Promise<void> {
  if (!designSession.value) return
  if (autoBuildActive.value) pauseAutomaticConstruction('已停止自动构建并返回父业务流程。')
  await submitDesignTurn('返回父业务流程', null, { action: 'return_parent' })
  selectedBlueprintBlockId.value = null
  blockProposal.value = null
  nextNodeCandidates.value = []
  resetConstructionWizard()
}

async function undoConstructionStep(): Promise<void> {
  if (!designSession.value) return
  if (autoBuildActive.value) pauseAutomaticConstruction('已停止自动构建，正在撤销上一步局部修改。')
  await submitDesignTurn('撤销上一步局部修改', null, { action: 'undo' })
  blockProposal.value = null
  resetConstructionWizard()
}

async function chooseNextCandidate(candidate: NextNodeCandidate): Promise<void> {
  if (!designSession.value) return
  const placement = candidatePlacement.value[candidate.candidate_id] ?? 'after'
  const fallbackSource = designSession.value.construction_state.focused_node_ids[0] ?? ''
  const source = candidateForkNode.value[candidate.candidate_id] || fallbackSource
  const peer = candidatePeerNode.value[candidate.candidate_id] || ''
  const join = candidateJoinNode.value[candidate.candidate_id] || ''
  const conditionField = candidateConditionField.value[candidate.candidate_id] || ''
  if (placement === 'branch' && (!source || !peer || !conditionField)) {
    error.value = '条件分支需要选择分叉节点、默认路径节点，并填写条件字段。'
    return
  }
  if (placement === 'parallel' && (!source || !peer || !join)) {
    error.value = '并行放置需要选择分叉节点、另一个并行节点和 AND 汇聚节点。'
    return
  }
  await submitDesignTurn(
    `选择原子能力“${candidate.display_name}”`,
    null,
    {
      action: 'select_candidate',
      candidate_id: candidate.candidate_id,
      placement,
      source_node_ids: source ? [source] : [],
      branch_paths:
        placement === 'branch'
          ? [
              {
                target_node_id: '$candidate',
                condition: {
                  operator: 'eq',
                  path: conditionField,
                  value: candidateConditionValue.value[candidate.candidate_id] ?? '',
                  operands: [],
                },
                is_default: false,
              },
              {
                target_node_id: peer,
                condition: { operator: 'always', operands: [] },
                is_default: true,
              },
            ]
          : [],
      parallel_branch_node_ids: placement === 'parallel' ? [peer] : [],
      parallel_join_target_id: placement === 'parallel' ? join : null,
    },
  )
}

async function applyBlockProposal(): Promise<void> {
  if (!designSession.value || !blockProposal.value) return
  const blockId = blockProposal.value.block_id
  await perform(async () => {
    await post(
      `/builder/api/v1/design-sessions/${designSession.value?.build_id}/construction-proposals/${blockProposal.value?.proposal_id}/apply`,
      undefined,
      { 'Idempotency-Key': newIdempotencyKey() },
    )
    blockProposal.value = null
    await refreshSession(designSession.value!.build_id)
  }, '正在应用业务块局部提案')
  const block = activeBlueprint.value?.blocks.find((item) => item.id === blockId)
  if (block) await focusBlueprintBlock(block)
}

async function finishFocusedBlock(): Promise<void> {
  if (!focusedBlueprintBlock.value) return
  await submitDesignTurn(
    `完成并校验“${focusedBlueprintBlock.value.display_name}”`,
    null,
    { action: 'finish_block', block_id: focusedBlueprintBlock.value.id },
  )
}

async function routeInitialMessage(): Promise<void> {
  if (busy.value) return
  const conversation = activeRequirementConversation.value
  const message = goal.value.trim()
  if (!message) return
  goal.value = ''
  if (!conversation.messages.length) {
    conversation.title = requirementConversationTitle(message)
  }
  const route = await routeConversation(message, false)
  if (!route) return
  const canStartBuild =
    route.intent === 'WORKFLOW_BUILD'
    && route.mode === 'build_confirmation'
    && route.build_ready
  conversation.pendingBuildMessage = canStartBuild ? message : ''
  const assistant = conversation.messages.at(-1)
  if (assistant?.role === 'assistant' && canStartBuild) {
    assistant.contextHint = '需求信息已达到候选流程构建条件；系统正在自动生成候选图，确认后才会创建新版本。'
  }
  if (canStartBuild) {
    await createDesignSession(message)
  }
}

async function routeConversation(
  message: string,
  hasActiveDesign: boolean,
): Promise<ConversationRouteResponse | null> {
  await ensureLogin()
  busy.value = true
  startProcessing(hasActiveDesign ? '平台助手正在理解当前流程调整' : '平台助手正在理解业务需求')
  setPlanningStage('requirement_understanding', 'running', '正在理解本轮业务描述。')
  error.value = ''
  notice.value = ''
  const conversation = activeRequirementConversation.value
  let controller: AbortController | null = null
  let stagedMessageIds: string[] = []
  try {
    const userMessage: GeneralConversationMessage = {
      id: `user-${newIdempotencyKey()}`,
      role: 'user',
      content: message,
    }
    const assistantMessage: GeneralConversationMessage = {
      id: `assistant-${newIdempotencyKey()}`,
      role: 'assistant',
      content: '',
      streaming: true,
    }
    conversation.messages.push(userMessage, assistantMessage)
    stagedMessageIds = [userMessage.id, assistantMessage.id]
    let route: ConversationRouteResponse | null = null
    let streamError = ''
    controller = new AbortController()
    activeConversationAbort = controller
    await postEventStream('/builder/api/v1/conversation/route/stream', {
      message,
      client_session_id: conversation.id,
      build_id: build.value?.id ?? null,
      manifest_revision: build.value?.current_manifest_revision ?? null,
      has_active_design: hasActiveDesign,
      has_pending_proposal: Boolean(proposal.value || selectedDeleteOption.value),
      selected_node_ids: selectedNodeIds.value,
    }, (event) => {
      if (event.event_type === 'assistant.delta') {
        const delta = event.payload.delta
        if (typeof delta === 'string') assistantMessage.content += delta
        return
      }
      if (event.event_type === 'operation.error') {
        streamError = event.display.summary || '需求理解 Agent 不可用。'
        return
      }
      if (event.event_type === 'assistant.completed') {
        const response = event.payload.response
        if (response && typeof response === 'object' && !Array.isArray(response)) {
          route = response as ConversationRouteResponse
        }
      }
    }, controller.signal)
    if (streamError) throw new Error(streamError)
    const finalRoute = route as ConversationRouteResponse | null
    if (!finalRoute) throw new Error('需求理解 Agent 未返回最终结果')
    assistantMessage.streaming = false
    assistantMessage.content = finalRoute.reply
    setPlanningStage('requirement_understanding', 'succeeded', '已完成本轮需求理解与回复。')
    conversation.mode = finalRoute.mode
    conversation.facts = finalRoute.confirmed_facts
    conversation.missingFacts = finalRoute.missing_facts
    if (finalRoute.intent === 'GENERAL_QA' || finalRoute.intent === 'CAPABILITY_QA') {
      assistantMessage.contextHint = finalRoute.context_hint
      assistantMessage.suggestedActions = finalRoute.suggested_actions
      assistantMessage.capabilities = finalRoute.capabilities
      if (finalRoute.capabilities.length) {
        capabilities.value = mergeCapabilities(capabilities.value, finalRoute.capabilities)
      }
    } else if (hasActiveDesign) {
      conversation.messages = conversation.messages.filter(
        (item) => item.id !== userMessage.id && item.id !== assistantMessage.id,
      )
    }
    return finalRoute
  } catch (reason) {
    setPlanningStage('requirement_understanding', 'failed', '本轮需求理解未完成。')
    if (controller?.signal.aborted) {
      conversation.messages = conversation.messages.filter(
        (item) => !stagedMessageIds.includes(item.id),
      )
      return null
    }
    error.value = reason instanceof Error ? reason.message : String(reason)
    throw reason
  } finally {
    if (activeConversationAbort === controller) activeConversationAbort = null
    busy.value = false
    stopProcessing()
  }
}

function mergeCapabilities(
  current: CapabilityManifest[],
  incoming: CapabilityManifest[],
): CapabilityManifest[] {
  const byKey = new Map(current.map((item) => [`${item.id}@${item.version}`, item]))
  for (const item of incoming) byKey.set(`${item.id}@${item.version}`, item)
  return [...byKey.values()]
}

async function applyConversationAction(action: ConversationSuggestedAction): Promise<void> {
  if (busy.value) return
  if (action.action === 'fill_conversation_draft') {
    goal.value = action.message
    notice.value = '已填入对话模板，请补充具体内容后发送。'
    return
  }
  if (action.action === 'inspect_capability') {
    const capability = capabilities.value.find(
      (item) => item.display_name === action.message || item.id === action.message,
    )
    if (capability) inspectCapability(capability)
    else goal.value = action.message
    return
  }
  goal.value = action.message
  if (!designSession.value) await createDesignSession(action.message)
}

async function loadCapabilities(): Promise<void> {
  await ensureLogin()
  const response = await api<{ capabilities: CapabilityManifest[] }>(
    '/builder/api/v1/capabilities',
  )
  capabilities.value = response.capabilities
}

async function loadModelRuntimeStatus(): Promise<void> {
  modelRuntimeStatus.value = await api<ModelRuntimeStatus>(
    '/builder/api/v1/model-status',
  )
}

function inspectCapability(
  capability: CapabilityManifest,
  returnBlock: BusinessBlockDetail | null = null,
): void {
  capabilityDetailReturnBlock.value = returnBlock
  selectedBusinessBlock.value = null
  inspectedCapability.value = capability
}

function selectCanvasNodes(nodeIds: string[]): void {
  selectedNodeIds.value = nodeIds
  selectedBusinessBlock.value = null
  capabilityDetailReturnBlock.value = null
  if (!nodeIds.length) inspectedCapability.value = null
  capabilityAnswer.value = null
  agentAnswer.value = null
  agentAdvisorFocus.value = null
  advisorProposalFocus.value = null
  const selected = canvasManifest.value?.nodes.find((item) => item.id === nodeIds[0])
  if (nodeIds.length === 1 && selected?.capability.id === 'control.dynamic-agent') {
    agentAdvisorFocus.value = 'goal'
  }
}

function closeInspectedCapability(): void {
  const returnBlock = inspectedCapabilityNavigation.value.returnBlock
  inspectedCapability.value = null
  capabilityDetailReturnBlock.value = null
  if (returnBlock) {
    selectedNodeIds.value = []
    selectedBusinessBlock.value = returnBlock
  }
}

function selectBusinessBlock(block: BusinessBlockDetail): void {
  selectedBusinessBlock.value = block
  capabilityDetailReturnBlock.value = null
  selectedNodeIds.value = []
  inspectedCapability.value = null
  capabilityAnswer.value = null
  agentAnswer.value = null
  agentAdvisorFocus.value = null
  advisorProposalFocus.value = null
}

const selectedBusinessBlockNodes = computed(() => {
  if (!selectedBusinessBlock.value || !canvasManifest.value) return []
  const wanted = new Set(selectedBusinessBlock.value.nodeIds)
  return canvasManifest.value.nodes.filter((node) => wanted.has(node.id))
})

function inspectBusinessBlockNode(nodeId: string): void {
  const node = canvasManifest.value?.nodes.find((item) => item.id === nodeId)
  if (!node) return
  const returnBlock = selectedBusinessBlock.value
  selectedNodeIds.value = [nodeId]
  inspectCapabilityReference(node.capability.id, node.capability.version, returnBlock)
}

function nodeBusinessName(nodeId: string): string {
  const node =
    currentManifest.value?.nodes.find((item) => item.id === nodeId) ??
    candidateManifest.value?.nodes.find((item) => item.id === nodeId)
  if (!node) return nodeId
  const capability = capabilities.value.find(
    (item) => item.id === node.capability.id && item.version === node.capability.version,
  )
  return capability
    ? capabilityPresentationFor(capability, capabilityDisplayLocale.value).name
    : capabilityPresentation(node.capability.id, capabilityDisplayLocale.value).name
}

function capabilityDisplayName(capabilityId: string, version?: string): string {
  const capability = capabilities.value.find(
    (item) =>
      item.id === capabilityId &&
      (version === undefined || item.version === version),
  )
  return capability
    ? capabilityPresentationFor(capability, capabilityDisplayLocale.value).name
    : capabilityPresentation(capabilityId, capabilityDisplayLocale.value).name
}

function inspectCapabilityReference(
  capabilityId: string,
  version: string,
  returnBlock: BusinessBlockDetail | null = null,
): void {
  const capability = capabilities.value.find(
    (item) => item.id === capabilityId && item.version === version,
  )
  if (capability) {
    inspectCapability(capability, returnBlock)
    return
  }
  const presentation = capabilityPresentation(capabilityId, capabilityDisplayLocale.value)
  inspectCapability(
    {
      id: capabilityId,
      version,
      display_name: presentation.name,
      description: presentation.summary,
      tags: [],
      requires: [],
      provides: [],
      kind: 'task',
      business_examples: presentation.businessUses,
    },
    returnBlock,
  )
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
    consumeRevisionProposal(task)
  })
}

function consumeRevisionProposal(task: BusinessTaskView): void {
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
  proposalDetailsOpen.value = false
}

async function requestSmartDelete(nodeIds: string[]): Promise<void> {
  if (!designSession.value || !nodeIds.length) return
  if (smartDeleteUnavailableReason.value) {
    notice.value = ''
    error.value = smartDeleteUnavailableReason.value
    return
  }
  selectedNodeIds.value = nodeIds
  const names = nodeIds.map(nodeBusinessName).join('、')
  await perform(async () => {
    const accepted = await post<DesignTurnAccepted>(
      `/builder/api/v1/design-sessions/${designSession.value?.build_id}/turns`,
      {
        message: `请智能删除选中的“${names}”节点，并提示相关流程调整方案`,
        requirement_base_version: designSession.value?.requirement_version,
        manifest_base_revision: designSession.value?.manifest_revision ?? 0,
        blueprint_base_revision: designSession.value?.blueprint_revision ?? 0,
        selected_node_ids: nodeIds,
        proposal_id: null,
      },
      { 'Idempotency-Key': newIdempotencyKey() },
    )
    const task = await waitForTask(accepted.business_task_id)
    consumeDesignResult(task)
    await refreshSession(accepted.build_id)
  })
}

function previewDeleteOption(option: SmartDeleteOption): void {
  selectedDeleteOption.value = option
}

function closeSmartDelete(): void {
  smartDeleteAnalysis.value = null
  selectedDeleteOption.value = null
}

async function chooseDeleteOption(option: SmartDeleteOption): Promise<void> {
  if (!build.value?.current_manifest_revision) return
  selectedDeleteOption.value = option
  await perform(async () => {
    const accepted = await post<BusinessTaskView>(
      `/builder/api/v1/builds/${build.value?.id}/edit-proposals`,
      {
        kind: 'graph_commands',
        base_revision: build.value?.current_manifest_revision,
        commands: option.commands,
      },
      { 'Idempotency-Key': newIdempotencyKey() },
    )
    const task = await waitForTask(accepted.business_task_id)
    consumeRevisionProposal(task)
    smartDeleteAnalysis.value = null
    selectedDeleteOption.value = null
  })
}

function deleteStrategyName(strategy: SmartDeleteOption['strategy']): string {
  return {
    BYPASS: '自动重连',
    REPLACE: '能力替换',
    CASCADE_REMOVE: '级联裁剪',
    RELAX_OUTPUT: '轻量降级',
  }[strategy]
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
    proposalDetailsOpen.value = false
    pendingCommands.value = []
    inspectedCapability.value = null
    capabilityDetailReturnBlock.value = null
    await refreshSession(build.value.id)
    if (advisorProposalFocus.value) {
      agentAdvisorFocus.value = nextAdvisorFocus(advisorProposalFocus.value)
      advisorProposalFocus.value = null
    }
    notice.value = `候选修改已保存为 Manifest Revision ${build.value.current_manifest_revision}`
  })
}

function nextAdvisorFocus(focus: AgentAdvisorFocus): AgentAdvisorFocus | null {
  const next: Record<AgentAdvisorFocus, AgentAdvisorFocus | null> = {
    goal: 'budget',
    budget: 'capabilities',
    capabilities: null,
  }
  return next[focus]
}

async function discardProposal(): Promise<void> {
  const proposalToReject = proposal.value
  const shouldRecordRejection = Boolean(recommendedPlan.value && build.value && proposalToReject?.id)
  proposal.value = null
  proposalDetailsOpen.value = false
  pendingCommands.value = []
  selectedDeleteOption.value = null
  smartDeleteAnalysis.value = null
  advisorProposalFocus.value = null
  recommendedPlan.value = null
  alternativePlans.value = []
  selectedPlan.value = null
  if (shouldRecordRejection && build.value && proposalToReject?.id) {
    try {
      await post(
        `/builder/api/v1/builds/${build.value.id}/edit-proposals/${proposalToReject.id}/reject`,
        undefined,
        { 'Idempotency-Key': newIdempotencyKey() },
      )
    } catch {
      notice.value = '候选已在本地放弃；反馈记录暂未写入，请稍后重试。'
      return
    }
  }
  notice.value = '已放弃候选修改，当前 Manifest Revision 保持不变'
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

function asRecord(value: unknown): Record<string, unknown> | null {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null
}

function taskOutput(task: BusinessTaskView): unknown {
  const result = asRecord(task.result)
  return result?.output ?? task.result ?? task.error
}

function taskSteps(task: BusinessTaskView): Array<Record<string, unknown>> {
  const result = asRecord(task.result)
  return Array.isArray(result?.steps) ? (result.steps as Array<Record<string, unknown>>) : []
}

function sandboxResultSummary(task: BusinessTaskView): string {
  if (task.status === 'FAILED') {
    return String(task.error?.message ?? '沙箱运行失败。请展开执行详情查看错误信息。')
  }
  if (task.status === 'CANCELLED') return '本次沙箱运行已取消。'

  const output = asRecord(taskOutput(task))
  const finalResult = asRecord(output?.result) ?? output
  const riskAssessment = asRecord(finalResult?.risk_assessment)
  const riskLevel = riskAssessment?.overall_risk_level
  if (typeof riskLevel === 'string') {
    return `已完成当前 Revision 的沙箱运行。风险评估结果：${riskLevel}。`
  }

  const answer = finalResult?.answer ?? finalResult?.message ?? finalResult?.summary
  if (typeof answer === 'string' && answer.trim()) return answer
  return '已完成当前 Revision 的沙箱运行。请展开执行详情查看结构化结果和节点轨迹。'
}

function sandboxRequestInput(): Record<string, unknown> {
  if (sandboxInputMode.value === 'paper') {
    return {
      paper_source: {
        filename: sandboxPaperFilename.value.trim(),
        content_type: 'text/plain',
        text: sandboxPaperText.value.trim(),
      },
    }
  }
  if (sandboxInputMode.value === 'artifact') {
    return {
      artifact_payload: {
        filename: sandboxPaperFilename.value.trim(),
        content_type: 'text/plain',
        text: sandboxPaperText.value.trim(),
      },
    }
  }
  return { message: sandboxMessage.value.trim() }
}

function sandboxFileSelected(event: Event): void {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0] ?? null
  sandboxFile.value = file
  if (file) {
    sandboxPaperFilename.value = file.name
    sandboxPaperText.value = ''
  }
}

async function uploadSandboxArtifact(): Promise<UploadedArtifact | null> {
  const file = sandboxFile.value
  if (!file) return null
  const form = new FormData()
  form.set('file', file)
  return api<UploadedArtifact>('/runtime/api/v1/artifacts', {
    method: 'POST',
    body: form,
  })
}

function sandboxArtifactInput(artifact: UploadedArtifact): Record<string, unknown> {
  const source = {
    artifact_id: artifact.id,
    filename: artifact.filename,
    content_type: artifact.content_type,
  }
  return sandboxInputMode.value === 'paper'
    ? { paper_source: source }
    : { artifact_payload: source }
}

function sandboxDisplayInput(): string {
  if (sandboxInputMode.value === 'message') return sandboxMessage.value.trim()
  return `${sandboxInputMode.value === 'paper' ? '论文' : '文件'}输入：${sandboxPaperFilename.value.trim()}`
}

function flowHitSummary(task: BusinessTaskView): string {
  const executed = new Set(
    taskSteps(task)
      .map((step) => step.node_id)
      .filter((nodeId): nodeId is string => typeof nodeId === 'string'),
  )
  sandboxExecutedNodeIds.value = [...executed]
  if (!sandboxExpectedNodeIds.value.length) {
    return `实际命中 ${executed.size} 个节点，已在流程图中以绿色标记。`
  }
  const missed = sandboxExpectedNodeIds.value.filter((nodeId) => !executed.has(nodeId))
  return missed.length
    ? `流程未完全命中：缺少 ${missed.map(nodeBusinessName).join('、')}。实际命中 ${executed.size} 个节点。`
    : `流程命中成功：预期的 ${sandboxExpectedNodeIds.value.map(nodeBusinessName).join('、')} 均已执行。`
}

function setSandboxMessage(id: string, update: Partial<SandboxMessage>): void {
  const message = sandboxMessages.value.find((item) => item.id === id)
  if (message) Object.assign(message, update)
}

async function waitForSandboxTask(taskId: string, messageId: string): Promise<BusinessTaskView> {
  return waitForTaskStream(taskId, (event) => {
    const message = sandboxMessages.value.find((item) => item.id === messageId)
    if (message) {
      message.events ??= []
      if (!message.events.some((item) => item.event_id === event.event_id)) {
        message.events.push(event)
      }
    }
    if (event.display.node_id && !sandboxExecutedNodeIds.value.includes(event.display.node_id)) {
      sandboxExecutedNodeIds.value = [...sandboxExecutedNodeIds.value, event.display.node_id]
    }
    setSandboxMessage(messageId, {
      status: 'running',
      content: event.display.summary || event.display.title,
    })
  }).then((task) => {
    sandboxTask.value = task
    return task
  })
}

async function runSandbox(): Promise<void> {
  if (!build.value?.manifest || !sandboxInputReady.value || !activeSandboxEntrypoint.value) return
  const input = sandboxDisplayInput()
  const assistantMessageId = newIdempotencyKey()
  sandboxMessages.value.push({
    id: newIdempotencyKey(),
    role: 'user',
    content: input,
  })
  sandboxMessages.value.push({
    id: assistantMessageId,
    role: 'assistant',
    content: '正在提交沙箱任务…',
    status: 'running',
  })
  if (sandboxInputMode.value === 'message') sandboxMessage.value = ''
  sandboxExecutedNodeIds.value = []
  busy.value = true
  error.value = ''
  notice.value = ''
  try {
    const uploadedArtifact = await uploadSandboxArtifact()
    const requestInput = uploadedArtifact
      ? sandboxArtifactInput(uploadedArtifact)
      : sandboxRequestInput()
    const accepted = await post<BusinessTaskView>(
      `/builder/api/v1/builds/${build.value.id}/sandbox-runs`,
      {
        entrypoint: activeSandboxEntrypoint.value.name,
        input: requestInput,
        artifact_refs: uploadedArtifact ? [uploadedArtifact.id] : [],
      },
      { 'Idempotency-Key': newIdempotencyKey() },
    )
    sandboxTask.value = accepted
    const task = await waitForSandboxTask(accepted.business_task_id, assistantMessageId)
    setSandboxMessage(assistantMessageId, {
      task,
      status:
        task.status === 'SUCCEEDED'
          ? 'succeeded'
          : task.status === 'CANCELLED'
            ? 'cancelled'
            : 'failed',
      content: `${flowHitSummary(task)}\n${sandboxResultSummary(task)}`,
    })
  } catch (reason) {
    const message = reason instanceof Error ? reason.message : String(reason)
    setSandboxMessage(assistantMessageId, {
      status: 'failed',
      content: message,
    })
    error.value = message
  } finally {
    busy.value = false
  }
}

onMounted(() => {
  void ensureLogin()
    .then(() => Promise.all([loadCapabilities(), loadModelRuntimeStatus()]))
    .catch((reason) => {
      error.value = reason instanceof Error ? reason.message : String(reason)
    })
})

onUnmounted(() => {
  closeTaskStreams()
  stopProcessing()
  if (chatScrollFrame !== null) window.cancelAnimationFrame(chatScrollFrame)
  if (autoBuildTimer !== null) window.clearTimeout(autoBuildTimer)
})
</script>

<template>
  <main class="factory-page">
    <header class="factory-header">
      <div>
        <span class="eyebrow">CONVERSATIONAL AGENT BUILDER</span>
        <h1>对话式 Agent 自动工厂</h1>
      </div>
      <div class="header-statuses">
        <label class="capability-language-selector">
          <span>能力语言</span>
          <select v-model="capabilityDisplayLocale" aria-label="原子能力展示语言">
            <option value="en">English</option>
            <option value="zh-CN">中文</option>
          </select>
        </label>
        <span
          v-if="modelRuntimeStatus"
          class="model-runtime-chip"
          :class="{ configured: modelRuntimeStatus.configured }"
        >
          {{
            modelRuntimeStatus.configured
              ? 'LLM 已配置'
              : 'LLM 未配置'
          }}
        </span>
        <span class="session-chip">{{ auth.subject || '正在登录…' }}</span>
      </div>
    </header>

    <p v-if="error" class="message error">{{ error }}</p>
    <p v-if="notice" class="message success">{{ notice }}</p>
    <p
      v-if="modelRuntimeStatus && !modelRuntimeStatus.configured"
      class="message warning model-runtime-warning"
    >
      当前未配置模型 API，系统正在使用关键词规则和确定性规划；自然语言理解能力会受到限制。
      请在服务端环境中配置 LLM_BASE_URL、LLM_MODEL 和 LLM_API_KEY。
    </p>
    <div
      v-if="showPlanningBanner"
      class="processing-banner"
      :class="{ active: busy, compact: !isWorkflowPlanning }"
      role="status"
      aria-live="polite"
    >
      <span class="processing-spinner" aria-hidden="true"></span>
      <div>
        <strong>
          {{ isWorkflowPlanning ? '流程构建进程' : '需求理解进程' }} · {{ displayedProcessingLabel }}
        </strong>
        <small>{{ displayedProcessingStatus }}</small>
        <ol
          class="planning-progress"
          :aria-label="isWorkflowPlanning ? '候选流程构建进度' : '需求理解进度'"
        >
          <li
            v-for="stage in planningStages"
            :key="stage.id"
            :class="['planning-progress-stage', stage.status]"
          >
            <span class="planning-progress-marker" aria-hidden="true"></span>
            <strong>{{ stage.label }}</strong>
            <small>{{ stage.summary }}</small>
          </li>
        </ol>
      </div>
    </div>

    <section class="design-grid">
      <aside
        class="chat-panel"
        :class="{ 'has-blueprint-proposals': Boolean(blueprintProposal) }"
      >
        <div class="panel-heading">
          <div>
            <h2>业务需求对话</h2>
            <span v-if="designSession">
              Requirement v{{ designSession.requirement_version }}
            </span>
          </div>
        </div>

        <nav class="requirement-conversation-tabs" aria-label="业务需求对话列表">
          <div
            v-for="conversation in requirementConversationTabs"
            :key="conversation.id"
            class="requirement-conversation-tab"
            :class="{ active: conversation.id === activeRequirementConversationId }"
          >
            <button
              type="button"
              class="requirement-conversation-select"
              :aria-current="
                conversation.id === activeRequirementConversationId ? 'page' : undefined
              "
              :disabled="busy || Boolean(designSession)"
              @click="selectRequirementConversation(conversation.id)"
            >
              {{ conversation.title }}
            </button>
            <button
              v-if="requirementConversationTabs.length > 1"
              type="button"
              class="requirement-conversation-close"
              :disabled="busy || Boolean(designSession)"
              :aria-label="`关闭${conversation.title}`"
              @click.stop="closeRequirementConversation(conversation.id)"
            >
              ×
            </button>
          </div>
          <button
            type="button"
            class="requirement-conversation-add"
            :disabled="busy || Boolean(designSession)"
            @click="addRequirementConversation"
          >
            ＋ 新对话
          </button>
        </nav>

        <div
          v-if="generalMessages.length || messages.length"
          ref="chatMessagesElement"
          class="chat-messages"
        >
          <article
            v-for="message in generalMessages"
            :key="message.id"
            :class="['chat-message', message.role]"
          >
            <small>{{ message.role === 'user' ? '业务人员' : '平台助手' }}</small>
            <p v-if="message.content">{{ message.content }}</p>
            <p v-else-if="message.streaming" class="streaming-placeholder">正在组织回复…</p>
            <small v-if="message.contextHint" class="conversation-context-hint">
              {{ message.contextHint }}
            </small>
            <div v-if="message.capabilities?.length" class="conversation-capabilities">
              <button
                v-for="capability in message.capabilities"
                :key="`${capability.id}@${capability.version}`"
                type="button"
                :disabled="busy"
                @click="inspectCapability(capability)"
              >
                {{ capabilityPresentationFor(capability, capabilityDisplayLocale).name }}
              </button>
            </div>
            <div v-if="message.suggestedActions?.length" class="conversation-actions">
              <button
                v-for="action in message.suggestedActions"
                :key="`${action.action}-${action.label}`"
                type="button"
                :disabled="busy"
                @click="applyConversationAction(action)"
              >
                {{ action.label }}
              </button>
            </div>
          </article>
          <article
            v-for="message in displayedDesignMessages"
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

        <section
          v-if="showConstructionCanvas && selectedBlueprintBlock && !focusedBlueprintBlock"
          class="blueprint-selection-guide"
          role="status"
        >
          <div class="blueprint-selection-heading">
            <small>当前选择</small>
            <strong>{{ selectedBlueprintBlock.display_name }}</strong>
          </div>
          <p class="blueprint-selection-goal">
            {{ conciseBlueprintGoal(selectedBlueprintBlock) }}
          </p>
          <div class="conversation-actions">
            <button
              type="button"
              class="primary"
              :disabled="busy || Boolean(blueprintProposal) || selectedBlueprintBlockAccess?.allowed === false"
              @click="focusBlueprintBlock(selectedBlueprintBlock)"
            >
              {{
                selectedBlueprintBlock.child_graph_revision
                  ? '进入并继续细化'
                  : '进入并选择原子能力'
              }}
            </button>
            <button
              type="button"
              :disabled="busy || Boolean(blueprintProposal)"
              @click="prepareBlueprintBlockAdjustment(selectedBlueprintBlock)"
            >
              调整业务块
            </button>
          </div>
          <small v-if="blueprintProposal">请先整体确认父流程，确认后才能进入业务块。</small>
          <small v-else-if="selectedBlueprintBlockAccess?.allowed === false" class="blocked-hint">
            {{ selectedBlueprintBlockAccess.reason }}
          </small>
          <small v-else>也可以双击画布中的业务块进入原子能力子图。</small>
        </section>

        <section v-if="blueprintProposal" class="construction-card blueprint-proposals">
          <strong>构建计划</strong>
          <p>请核对业务块、顺序和目标；确认后系统默认按安全的串行路径自动构建。</p>
          <article
            v-for="(candidate, index) in [blueprintProposal, ...alternativeBlueprints]"
            :key="candidate.proposal_id"
            :class="[
              'construction-option',
              {
                recommended: index === 0,
                previewing:
                  previewedBlueprintProposal?.proposal_id === candidate.proposal_id,
              },
            ]"
            tabindex="0"
            role="button"
            :aria-pressed="previewedBlueprintProposal?.proposal_id === candidate.proposal_id"
            @click="previewBlueprint(candidate)"
            @keydown.enter.prevent="previewBlueprint(candidate)"
            @keydown.space.prevent="previewBlueprint(candidate)"
          >
            <div>
              <strong>
                {{
                  blueprintCandidateDisplayName(
                    candidate.candidate.name,
                    candidate.candidate.blocks,
                  )
                }}
              </strong>
              <span class="blueprint-candidate-meta">
                <b v-if="index === 0" class="recommended-label">推荐</b>
                <b
                  v-if="previewedBlueprintProposal?.proposal_id === candidate.proposal_id"
                  class="preview-label"
                >
                  当前预览
                </b>
                <em>{{ candidate.candidate.blocks.length }} 个业务块</em>
              </span>
            </div>
            <p class="blueprint-candidate-goal">
              业务目标：{{ conciseRequirementGoal(designSession?.requirement.business_goal) }}
            </p>
            <p>{{ candidate.candidate.blocks.map((block) => block.display_name).join(' → ') }}</p>
            <small>{{ candidate.reason }} · 评分 {{ candidate.score.toFixed(2) }}</small>
            <p v-if="candidate.validation.errors.length" class="validation-error">
              {{ candidate.validation.errors.join('；') }}
            </p>
            <div class="actions">
              <button
                :disabled="busy || !candidate.validation.valid"
                @click.stop="confirmBlueprint(candidate)"
              >
                仅确认计划，手动构建
              </button>
              <button
                class="primary"
                :disabled="busy || !candidate.validation.valid"
                @click.stop="confirmBlueprint(candidate, true)"
              >
                确认计划并自动构建
              </button>
            </div>
          </article>
        </section>

        <section
          v-if="showConstructionCanvas && !blueprintProposal && autoBuildStatus !== 'idle'"
          class="auto-build-plan"
          aria-label="自动构建计划"
        >
          <header>
            <div>
              <small>构建计划</small>
              <strong>
                {{
                  autoBuildStatus === 'running'
                    ? '正在自动构建'
                    : autoBuildStatus === 'waiting_decision'
                      ? '等待关键确认'
                      : autoBuildStatus === 'completed'
                        ? '自动构建完成'
                        : '自动构建已暂停'
                }}
              </strong>
            </div>
            <span>{{ autoBuildStepCount }} 个原子能力已自动规划</span>
          </header>
          <p>{{ autoBuildSummary }}</p>
          <ol>
            <li
              v-for="block in activeBlueprint?.blocks ?? []"
              :key="block.id"
              :class="{
                active: block.id === focusedBlueprintBlock?.id,
                done: block.status === 'CONFIRMED',
                blocked: blueprintBlockAccess.find((item) => item.block_id === block.id)?.state === 'LOCKED',
              }"
            >
              <span>
                {{ block.status === 'CONFIRMED' ? '✓' : block.id === focusedBlueprintBlock?.id ? '●' : '○' }}
              </span>
              {{ block.display_name }}
            </li>
          </ol>
          <div class="actions" v-if="autoBuildStatus === 'running'">
            <button :disabled="busy" @click="pauseAutomaticConstruction()">暂停自动构建</button>
          </div>
          <div class="actions" v-else-if="autoBuildStatus === 'paused'">
            <button
              class="primary"
              :disabled="busy"
              @click="resumeAutomaticConstruction"
            >
              继续自动构建
            </button>
          </div>
        </section>

        <section v-if="autoBuildDecision" class="auto-build-decision" aria-label="需要确认的构建决策">
          <small>需要你确认</small>
          <strong>{{ autoBuildDecision.title }}</strong>
          <p>{{ autoBuildDecision.question }}</p>
          <span>原因：{{ autoBuildDecision.reason }}</span>
          <div class="actions">
            <button :disabled="busy" @click="pauseAutomaticConstruction('已切换为手动构建，请选择后续能力和运行方式。')">
              改为手动选择
            </button>
            <button class="primary" :disabled="busy" @click="acceptAutoBuildDecision">
              按默认串行继续
            </button>
          </div>
        </section>

        <section
          v-if="constructionWizardActive && !autoBuildActive"
          class="construction-wizard"
          aria-label="原子能力构建向导"
        >
          <header class="construction-wizard-header">
            <div>
              <small>当前业务块</small>
              <strong>{{ focusedBlueprintBlock?.display_name }}</strong>
            </div>
            <div class="construction-wizard-header-actions">
              <button
                v-if="constructionWizardStepIndex > 1 && !blockProposal"
                type="button"
                :disabled="busy"
                @click="previousConstructionWizardStep"
              >
                ‹ 上一步
              </button>
              <span>{{ constructionWizardStepIndex }} / 4</span>
              <button
                type="button"
                :disabled="busy"
                aria-label="退出当前业务块构建"
                @click="returnToBlueprint"
              >
                ×
              </button>
            </div>
          </header>

          <ol class="construction-wizard-steps" aria-label="构建进度">
            <li :class="{ done: constructionWizardStepIndex > 1, active: constructionWizardStep === 'candidate' }">
              <span>1</span>选择能力
            </li>
            <li :class="{ done: constructionWizardStepIndex > 2, active: constructionWizardStep === 'placement' }">
              <span>2</span>选择运行方式
            </li>
            <li :class="{ done: constructionWizardStepIndex > 3, active: constructionWizardStep === 'connection' }">
              <span>3</span>补全连接规则
            </li>
            <li :class="{ active: constructionWizardStep === 'review' }">
              <span>4</span>确认局部变更
            </li>
          </ol>

          <div v-if="constructionWizardStep === 'candidate'" class="construction-wizard-page">
            <div class="construction-wizard-question">
              <strong>下一步要加入哪项原子能力？</strong>
              <p>请选择一个候选。画布会先以虚线展示四种可能的路径，不会修改当前流程。</p>
            </div>
            <div v-if="constructionWizardCandidates.length" class="construction-wizard-candidates" role="radiogroup">
              <button
                v-for="(candidate, index) in constructionWizardCandidates"
                :key="candidate.candidate_id"
                type="button"
                class="construction-wizard-candidate"
                :class="{ selected: constructionWizardCandidate?.candidate_id === candidate.candidate_id }"
                :aria-checked="constructionWizardCandidate?.candidate_id === candidate.candidate_id"
                role="radio"
                :disabled="busy || Boolean(blockProposal)"
                @click="selectConstructionWizardCandidate(candidate)"
              >
                <span class="construction-wizard-candidate-index">{{ index + 1 }}</span>
                <span class="construction-wizard-candidate-copy">
                  <strong>{{ candidate.display_name }}</strong>
                  <small>{{ candidate.reason }}</small>
                  <em>
                    输入：{{ candidate.requires.join('、') || '无' }}；
                    输出：{{ candidate.provides.join('、') || '无' }}
                  </em>
                </span>
                <span v-if="index === 0" class="construction-wizard-recommended">推荐</span>
                <span class="construction-wizard-next">›</span>
              </button>
            </div>
            <p v-else class="construction-wizard-empty">
              {{ busy ? '正在筛选可用的原子能力…' : '当前没有满足输入依赖的候选能力。' }}
            </p>
          </div>

          <div v-else-if="constructionWizardStep === 'placement'" class="construction-wizard-page">
            <div class="construction-wizard-question">
              <strong>“{{ constructionWizardCandidate?.display_name }}”如何运行？</strong>
              <p>选择后，画布会实时变更为对应的连接预览。</p>
            </div>
            <div class="construction-wizard-placement-options">
              <button
                type="button"
                :class="{ selected: constructionWizardPlacement === 'after' }"
                :disabled="busy"
                @click="selectConstructionWizardPlacement('after')"
              >
                <strong>串行执行</strong>
                <small>在当前流程末端依次执行，适合常规处理步骤。</small>
              </button>
              <button
                type="button"
                :class="{ selected: constructionWizardPlacement === 'branch' }"
                :disabled="busy || (focusedBlockDraft?.nodes.length ?? 0) < 2"
                @click="selectConstructionWizardPlacement('branch')"
              >
                <strong>条件分支</strong>
                <small>满足条件时执行该能力；需要配置默认路径。</small>
              </button>
              <button
                type="button"
                :class="{ selected: constructionWizardPlacement === 'parallel' }"
                :disabled="busy || (focusedBlockDraft?.nodes.length ?? 0) < 3"
                @click="selectConstructionWizardPlacement('parallel')"
              >
                <strong>并行执行</strong>
                <small>与现有节点并行处理，并在 AND 汇聚节点合并。</small>
              </button>
            </div>
            <small class="construction-wizard-hint">
              条件分支至少需要两个现有节点；并行执行至少需要三个现有节点。
            </small>
          </div>

          <div v-else-if="constructionWizardStep === 'connection'" class="construction-wizard-page">
            <div class="construction-wizard-question">
              <strong>
                {{ constructionWizardPlacement === 'branch' ? '补全条件分支规则' : '补全并行与汇聚规则' }}
              </strong>
              <p>这些字段决定候选节点如何接入；填写完成后才能生成可校验的局部提案。</p>
            </div>
            <div class="candidate-placement-form construction-wizard-connection">
              <label>
                分叉节点
                <select v-model="candidateForkNode[constructionWizardCandidate!.candidate_id]">
                  <option value="">请选择</option>
                  <option v-for="node in focusedBlockDraft?.nodes ?? []" :key="node.id" :value="node.id">
                    {{ nodeBusinessName(node.id) }}
                  </option>
                </select>
              </label>
              <label>
                {{ constructionWizardPlacement === 'branch' ? '默认路径节点' : '另一并行节点' }}
                <select v-model="candidatePeerNode[constructionWizardCandidate!.candidate_id]">
                  <option value="">请选择</option>
                  <option
                    v-for="node in focusedBlockDraft?.nodes ?? []"
                    :key="node.id"
                    :value="node.id"
                    :disabled="node.id === candidateForkNode[constructionWizardCandidate!.candidate_id]"
                  >
                    {{ nodeBusinessName(node.id) }}
                  </option>
                </select>
              </label>
              <template v-if="constructionWizardPlacement === 'branch'">
                <label>
                  条件字段
                  <input
                    v-model="candidateConditionField[constructionWizardCandidate!.candidate_id]"
                    placeholder="例如 risk_score"
                  />
                </label>
                <label>
                  等于值
                  <input
                    v-model="candidateConditionValue[constructionWizardCandidate!.candidate_id]"
                    placeholder="例如 high"
                  />
                </label>
              </template>
              <label v-else>
                AND 汇聚节点
                <select v-model="candidateJoinNode[constructionWizardCandidate!.candidate_id]">
                  <option value="">请选择</option>
                  <option
                    v-for="node in focusedBlockDraft?.nodes ?? []"
                    :key="node.id"
                    :value="node.id"
                    :disabled="
                      node.id === candidateForkNode[constructionWizardCandidate!.candidate_id]
                      || node.id === candidatePeerNode[constructionWizardCandidate!.candidate_id]
                    "
                  >
                    {{ nodeBusinessName(node.id) }}
                  </option>
                </select>
              </label>
            </div>
            <div class="actions">
              <button :disabled="busy" @click="previousConstructionWizardStep">返回</button>
              <button class="primary" :disabled="busy || !constructionWizardCanContinue" @click="continueConstructionWizard">
                查看局部变更
              </button>
            </div>
          </div>

          <div v-else class="construction-wizard-page">
            <div class="construction-wizard-question">
              <strong>确认本次局部变更</strong>
              <p v-if="constructionWizardCandidate">
                将“{{ constructionWizardCandidate.display_name }}”以
                {{ constructionWizardPlacement === 'after' ? '串行' : constructionWizardPlacement === 'branch' ? '条件分支' : '并行 AND 汇聚' }}
                方式接入当前业务块。
              </p>
            </div>
            <div v-if="blockProposal" class="construction-wizard-proposal-result">
              <strong>提案校验结果</strong>
              <p>{{ blockProposal.change_summary.join('；') }}</p>
              <small>基于子图 r{{ blockProposal.base_revision }}；应用后才会写入当前业务块。</small>
              <p v-if="blockProposal.validation.errors.length" class="validation-error">
                {{ blockProposal.validation.errors.join('；') }}
              </p>
              <div class="actions">
                <button :disabled="busy" @click="cancelBlockProposal">放弃提案</button>
                <button
                  class="primary"
                  :disabled="busy || !blockProposal.validation.valid"
                  @click="applyBlockProposal"
                >
                  应用到流程
                </button>
              </div>
            </div>
            <div v-else class="construction-wizard-proposal-result">
              <span>当前仅为画布预览，尚未修改子图。</span>
              <div class="actions">
                <button :disabled="busy" @click="previousConstructionWizardStep">返回修改</button>
                <button
                  class="primary"
                  :disabled="busy || !constructionWizardCanContinue || !constructionWizardCandidate"
                  @click="constructionWizardCandidate && chooseNextCandidate(constructionWizardCandidate)"
                >
                  生成可校验提案
                </button>
              </div>
            </div>
          </div>

          <footer class="construction-wizard-footer">
            <button
              v-if="!constructionWizardQuestionOpen"
              type="button"
              :disabled="busy"
              @click="constructionWizardQuestionOpen = true"
            >
              还有其他需求？问问助手
            </button>
            <form v-else class="construction-wizard-question-form" @submit.prevent="askConstructionWizard">
              <input
                v-model="constructionWizardQuestion"
                :disabled="busy"
                placeholder="补充目标、限制或排除项；不会直接改图"
              />
              <button type="button" :disabled="busy" @click="constructionWizardQuestionOpen = false">取消</button>
              <button class="primary" type="submit" :disabled="busy || !constructionWizardQuestion.trim()">询问</button>
            </form>
          </footer>
        </section>

        <details v-if="capabilityAnswer" class="capability-answer-card" open>
          <summary>
            {{
              capabilityAnswer.capability_refs
                .map((item) => capabilityDisplayName(item.id, item.version))
                .join('、')
            }}
          </summary>
          <div class="capability-answer-facts">
            <span>
              <strong>输入：</strong>
              {{ capabilityAnswer.required_inputs.map(stateFieldName).join('、') || '无' }}
            </span>
            <span>
              <strong>产出：</strong>
              {{ capabilityAnswer.produced_outputs.map(stateFieldName).join('、') || '无' }}
            </span>
            <span>
              <strong>执行方式：</strong>
              {{
                capabilityAnswer.execution_mode === 'deterministic'
                  ? '确定性执行'
                  : capabilityAnswer.execution_mode === 'model'
                    ? '模型执行'
                    : '混合执行'
              }}
            </span>
          </div>
          <div v-if="capabilityAnswer.removal_impact.length" class="capability-answer-impact">
            <strong>删除影响</strong>
            <p v-for="impact in capabilityAnswer.removal_impact" :key="impact">
              {{ impact }}
            </p>
          </div>
        </details>

        <details v-if="agentAnswer" class="capability-answer-card agent-answer-card" open>
          <summary>
            Agent：{{ agentAnswer.selected_node_ids.map(nodeBusinessName).join('、') }}
          </summary>
          <div class="capability-answer-facts">
            <span>
              <strong>职责：</strong>
              {{ agentAnswer.goals.join('；') }}
            </span>
            <span>
              <strong>能力白名单：</strong>
              {{
                agentAnswer.allowed_capabilities
                  .map((item) => capabilityDisplayName(item.id, item.version))
                  .join('、') || '未配置下级能力'
              }}
            </span>
            <span v-if="agentAnswer.max_steps">
              <strong>预算：</strong>
              最多 {{ agentAnswer.max_steps }} 步 /
              {{ agentAnswer.max_total_seconds }} 秒 /
              {{ agentAnswer.max_model_tokens }} Token
            </span>
          </div>
          <div v-if="agentAnswer.removal_impact.length" class="capability-answer-impact">
            <strong>删除影响</strong>
            <p v-for="impact in agentAnswer.removal_impact" :key="impact">
              {{ impact }}
            </p>
          </div>
          <small>
            {{
              agentAnswer.editable
                ? '可以通过当前对话修改职责、预算和能力白名单'
                : '该 Agent 的内部策略由平台锁定，只能调整其流程位置'
            }}
          </small>
        </details>

        <section v-if="selectedDynamicAgent && agentAdvisorQuestion" class="agent-advisor-card">
          <div class="agent-advisor-heading">
            <div>
              <span>AGENT 配置顾问</span>
              <strong>{{ nodeBusinessName(selectedDynamicAgent.id) }}</strong>
            </div>
            <small>第 {{ agentAdvisorFocus === 'goal' ? 1 : agentAdvisorFocus === 'budget' ? 2 : 3 }} 步 / 3</small>
          </div>
          <p>当前正在确认{{ agentAdvisorStepName }}。{{ agentAdvisorQuestion }}</p>
          <small>你的回答只会生成候选修改，确认“应用为新版本”后才会生效。</small>
        </section>

        <div v-if="!designSession" class="chat-composer">
          <textarea
            v-model="goal"
            rows="7"
            :placeholder="busy ? '问问助手' : '例如：输入是什么，需要完成什么处理，最终希望得到什么结果……'"
            :aria-label="busy ? '问问助手；按 Enter 可暂停分析' : '业务需求输入'"
            @keydown.enter.exact.prevent="handleInitialComposerEnter"
          />
          <div class="composer-actions">
            <button
              :class="{ 'pause-analysis': busy }"
              :disabled="!busy && !goal.trim()"
              @click="busy ? stopCurrentOperation() : routeInitialMessage()"
            >
              {{ busy ? '暂停分析（Enter）' : '发送（Enter）' }}
            </button>
          </div>
        </div>
        <div v-else-if="!constructionWizardActive" class="chat-composer">
          <div
            v-if="selectedNodeIds.length"
            class="composer-selection-context"
            role="status"
          >
            <span>当前对话对象</span>
            <strong>{{ selectedNodeIds.map(nodeBusinessName).join('、') }}</strong>
          </div>
          <textarea
            v-model="turnMessage"
            rows="4"
            :placeholder="busy ? '问问助手' : '回答问题，或描述对当前流程、选中节点及开放配置的调整'"
            :aria-label="busy ? '问问助手；按 Enter 可暂停分析' : '流程调整输入'"
            @keydown.enter.exact.prevent="handleDesignComposerEnter"
          />
          <button
            class="primary"
            :class="{ 'pause-analysis': busy }"
            :disabled="!busy && !turnMessage.trim()"
            @click="busy ? stopCurrentOperation() : sendDesignTurn()"
          >
            {{ busy ? '暂停分析（Enter）' : '发送（Enter）' }}
          </button>
        </div>
      </aside>

      <section class="canvas-panel">
        <div class="panel-heading">
          <div class="canvas-heading-copy">
            <span
              class="canvas-level-badge"
              :class="{ child: showConstructionCanvas && focusedBlueprintBlock }"
            >
              {{
                showConstructionCanvas && focusedBlueprintBlock
                  ? '原子能力子流程画布'
                  : showConstructionCanvas
                    ? '父业务流程画布'
                    : '任务流程画布'
              }}
            </span>
            <h2>
              {{
                showConstructionCanvas
                  ? focusedBlueprintBlock?.display_name
                    || selectedBlueprintBlock?.display_name
                    || activeBlueprintCanvasTitle
                  : canvasManifest?.name || '候选任务图'
              }}
            </h2>
            <span class="canvas-level-path">
              <template v-if="showConstructionCanvas">
                <template v-if="focusedBlueprintBlock">
                  {{ activeBlueprint?.name }} → {{ focusedBlueprintBlock.display_name }}
                  · 子图 r{{ focusedBlockDraft?.revision ?? 0 }}
                </template>
                <template v-else>
                  {{ blueprintProposal ? '候选预览' : '已确认父流程' }}
                  · Blueprint r{{ designSession?.blueprint_revision ?? 0 }}
                  <template v-if="selectedBlueprintBlock">
                    · {{
                      selectedBlueprintBlock.child_graph_revision
                        ? `已有子图 r${selectedBlueprintBlock.child_graph_revision}`
                        : '待细化'
                    }}
                  </template>
                </template>
              </template>
              <template v-else>
                当前 Revision {{ build?.current_manifest_revision ?? 0 }}
              </template>
              <template v-if="proposal || selectedDeleteOption">
                · 正在预览候选修改
              </template>
            </span>
          </div>
          <div class="actions canvas-actions">
            <button
              v-if="showConstructionCanvas && focusedBlueprintBlock"
              :disabled="busy"
              @click="returnToBlueprint"
            >
              返回父流程
            </button>
            <button
              v-if="showConstructionCanvas && focusedBlueprintBlock"
              :disabled="busy"
              @click="undoConstructionStep"
            >
              撤销上一步
            </button>
            <button
              v-if="showConstructionCanvas && focusedBlueprintBlock"
              class="primary"
              :disabled="busy || Boolean(blockProposal)"
              @click="finishFocusedBlock"
            >
              完成当前业务块
            </button>
            <template v-if="!showConstructionCanvas">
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
              <template v-if="proposal">
                <span class="proposal-pending-chip">候选修改待处理</span>
                <button @click="proposalDetailsOpen = !proposalDetailsOpen">
                  {{ proposalDetailsOpen ? '收起差异' : '查看差异' }}
                </button>
                <button
                  class="discard-proposal"
                  :disabled="busy"
                  @click="discardProposal"
                >
                  放弃候选
                </button>
                <button
                  class="primary"
                  :disabled="busy || !proposal.id || !proposal.validation.valid"
                  @click="applyProposal"
                >
                  应用为新版本
                </button>
              </template>
            </template>
          </div>
        </div>

        <section
          v-if="showConstructionCanvas && activeBlueprint && !focusedBlueprintBlock"
          class="canvas-blueprint-overview"
          aria-label="父业务流程概要"
        >
          <div>
            <small>候选方案</small>
            <strong>
              {{
                blueprintCandidateDisplayName(
                  activeBlueprint.name,
                  activeBlueprint.blocks,
                )
              }}
            </strong>
          </div>
          <div>
            <small>流程说明</small>
            <span>{{ activeBlueprint.description || '暂无补充说明' }}</span>
          </div>
          <p>
            <small>业务块路径</small>
            <span>{{ activeBlueprint.blocks.map((block) => block.display_name).join(' → ') }}</span>
          </p>
        </section>

        <section
          v-if="showConstructionCanvas && selectedBlueprintBlock && !focusedBlueprintBlock"
          class="canvas-blueprint-context"
          :aria-label="`${selectedBlueprintBlock.display_name}业务块信息`"
        >
          <div class="canvas-blueprint-description">
            <p>
              <strong>完整业务目标</strong>
              <span>{{ selectedBlueprintBlock.goal || '暂未定义' }}</span>
            </p>
            <p>
              <strong>详细说明</strong>
              <span>
                {{
                  selectedBlueprintBlock.description
                  && selectedBlueprintBlock.description !== selectedBlueprintBlock.goal
                    ? selectedBlueprintBlock.description
                    : '暂无补充说明'
                }}
              </span>
            </p>
          </div>
          <dl>
            <div>
              <dt>输入</dt>
              <dd>{{ selectedBlueprintBlock.required_inputs.map(stateFieldName).join('、') || '无' }}</dd>
            </div>
            <div>
              <dt>输出</dt>
              <dd>{{ selectedBlueprintBlock.required_outputs.map(stateFieldName).join('、') || '无' }}</dd>
            </div>
            <div>
              <dt>子图状态</dt>
              <dd>
                {{
                  selectedBlueprintBlock.child_graph_revision
                    ? `子图 r${selectedBlueprintBlock.child_graph_revision}`
                    : '待细化'
                }}
              </dd>
            </div>
          </dl>
          <div class="canvas-blueprint-capabilities">
            <strong>可用原子能力范围（{{ selectedBlueprintBlock.capability_scope.length }} 项）</strong>
            <span>
              {{
                selectedBlueprintBlock.capability_scope
                  .map((capabilityId) => capabilityDisplayName(capabilityId))
                  .join('、') || '未限定'
              }}
            </span>
          </div>
        </section>

        <section
          v-if="proposal && proposalDetailsOpen"
          class="canvas-proposal-details"
        >
          <div>
            <strong>候选修改差异</strong>
            <span>
              应用后将创建 Revision
              {{ (build?.current_manifest_revision ?? 0) + 1 }}
            </span>
          </div>
          <p>{{ proposal.change_summary.join('；') }}</p>
          <p>
            影响节点：
            {{
              proposal.affected_nodes.map(nodeBusinessName).join('、') || '无'
            }}
          </p>
          <p v-if="proposal.validation.errors.length" class="validation-error">
            {{ proposal.validation.errors.join('；') }}
          </p>
          <p v-else class="proposal-valid">已通过算法图校验</p>
          <section v-if="recommendedPlan" class="planning-explanation">
            <strong>规划推荐</strong>
            <p>
              {{ selectedPlan?.id === recommendedPlan.id ? '当前预览：推荐方案' : '当前预览：备选方案' }}
              · 评分 {{ (selectedPlan?.score ?? recommendedPlan.score).toFixed(2) }}
            </p>
            <ul>
              <li
                v-for="item in (selectedPlan ?? recommendedPlan).retrieval_explanations.slice(0, 3)"
                :key="`${item.source_type}-${item.source_id}`"
              >
                {{ item.source_id }}：{{ item.reasons.join('；') || '满足硬约束过滤' }}
              </li>
            </ul>
            <div v-if="alternativePlans.length" class="planning-alternatives">
              <span>备选方案</span>
              <button @click="previewPlan(recommendedPlan)">推荐</button>
              <button
                v-for="candidate in alternativePlans"
                :key="candidate.id"
                @click="previewPlan(candidate)"
              >
                {{ candidate.id }}
              </button>
            </div>
            <small v-if="selectedPlan && selectedPlan.id !== recommendedPlan.id">
              备选方案仅用于比较；确认采用后请在对话中要求生成对应 Proposal。
            </small>
          </section>
        </section>

        <div class="canvas-workspace">
          <BlueprintDag
            v-if="showConstructionCanvas && activeBlueprint && !focusedBlueprintBlock"
            :blueprint="activeBlueprint"
            :selected-block-id="selectedBlueprintBlockId"
            :block-access="blueprintBlockAccess"
            @select="selectBlueprintBlock"
            @enter="focusBlueprintBlock"
          />
          <ManifestDag
            v-else-if="
              showConstructionCanvas
              && focusedBlockManifest
              && (focusedBlockManifest.nodes.length || nextNodeCandidates.length)
            "
            :manifest="focusedBlockManifest"
            :candidate="null"
            :capabilities="capabilities"
            :selected-node-ids="selectedNodeIds"
            :display-locale="capabilityDisplayLocale"
            :flatten-groups="true"
            :preview-candidates="constructionPreviewCandidates"
            :preview-candidate-placements="candidatePlacement"
            :preview-candidate-fork-nodes="candidateForkNode"
            :preview-source-node-ids="designSession?.construction_state.focused_node_ids ?? []"
            @selection="selectCanvasNodes"
            @capability="inspectCapabilityReference"
          />
          <div
            v-else-if="showConstructionCanvas && focusedBlueprintBlock"
            class="construction-canvas-empty"
          >
            <strong>
              {{ busy ? '正在筛选可用原子能力…' : '当前业务块还没有原子能力节点' }}
            </strong>
            <p v-if="nextNodeCandidates.length">
              请从左侧“后续原子能力候选”中选择一项并生成局部提案，候选节点会先在这里预览。
            </p>
            <p v-else-if="!busy">
              当前没有可展示的子图节点。请查看左侧对话提示，或返回父流程调整该业务块的输入输出。
            </p>
          </div>
          <ManifestDag
            v-else-if="canvasManifest"
            :manifest="currentManifest ?? canvasManifest"
            :candidate="currentManifest ? candidateManifest : null"
            :layout="build?.layout"
            :capabilities="capabilities"
            :execution-node-ids="sandboxExecutedNodeIds"
            :selected-node-ids="selectedNodeIds"
            :display-locale="capabilityDisplayLocale"
            @commands="pendingCommands = $event"
            @layout="pendingLayout = $event"
            @selection="selectCanvasNodes"
            @capability="inspectCapabilityReference"
            @business-block="selectBusinessBlock"
            @delete-request="requestSmartDelete"
          />
          <div v-else class="canvas-empty">
            <strong>等待候选流程</strong>
            <p>左侧开始对话后，这里会展示算法生成且通过确定性校验的任务图。</p>
          </div>

          <section
            v-if="selectedBusinessBlock"
            class="capability-detail business-block-detail"
            @click.self="selectedBusinessBlock = null"
          >
            <div class="panel-heading">
              <div>
                <span class="eyebrow">BUSINESS FLOW BLOCK</span>
                <h3>{{ selectedBusinessBlock.title }}</h3>
                <span>
                  {{ selectedBusinessBlock.executionMode === 'dynamic' ? '动态业务流程' : '静态业务流程' }}
                  · {{ selectedBusinessBlockNodes.length }} 个原子能力
                </span>
              </div>
              <button class="ghost" aria-label="关闭流程块说明" @click="selectedBusinessBlock = null">
                关闭
              </button>
            </div>
            <p v-if="selectedBusinessBlock.goal"><strong>目标：</strong>{{ selectedBusinessBlock.goal }}</p>
            <p v-if="selectedBusinessBlock.description">{{ selectedBusinessBlock.description }}</p>
            <div class="business-block-member-list">
              <strong>内部原子能力</strong>
              <button
                v-for="node in selectedBusinessBlockNodes"
                :key="node.id"
                type="button"
                @click="inspectBusinessBlockNode(node.id)"
              >
                <span>{{ nodeBusinessName(node.id) }}</span>
                <small>{{ node.capability.id }}@{{ node.capability.version }}</small>
              </button>
            </div>
            <small>点击任一原子能力，可将当前对话对象切换为该节点并查看详细信息。</small>
            <button
              class="smart-delete-trigger"
              :disabled="busy"
              :title="smartDeleteUnavailableReason || '分析删除整个流程块对关联流程的影响'"
              @click="requestSmartDelete(selectedBusinessBlock.nodeIds)"
            >
              智能删除整个流程块
            </button>
          </section>
          <section
            v-if="inspectedCapability && inspectedCapabilityPresentation"
            class="capability-detail"
            @click.self="closeInspectedCapability"
          >
            <div class="panel-heading">
              <div>
                <h3>{{ inspectedCapabilityPresentation.name }}</h3>
                <span>{{ inspectedCapability.id }}@{{ inspectedCapability.version }}</span>
              </div>
              <button
                class="ghost"
                :aria-label="inspectedCapabilityNavigation.actionAriaLabel"
                @click="closeInspectedCapability"
              >
                {{ inspectedCapabilityNavigation.actionLabel }}
              </button>
            </div>
            <p v-if="selectedNodeIds.length" class="selection-note">
              当前选中{{ selectedAgentNodeIds.length === selectedNodeIds.length ? ' Agent' : '' }}：
              {{ selectedNodeIds.join(', ') }}
              <span v-if="selectedNodeIds.length > 1">（Shift/Ctrl 点击可继续多选）</span>
            </p>
            <div v-if="selectedNodePermission" class="selection-permissions">
              <strong>该节点的修改范围</strong>
              <span>
                配置：
                {{
                  selectedNodePermission.canConfigure
                    ? selectedNodePermission.configurableFields
                        .map(configurationFieldName)
                        .join('、')
                    : '未向业务人员开放'
                }}
              </span>
              <span>
                结构：
                {{ selectedNodePermission.canEditStructure ? '可通过 Proposal 调整' : '平台边界锁定' }}
              </span>
              <span>
                删除：
                {{ selectedNodePermission.canDeleteDirectly ? '可直接提出删除' : '需要同时处理依赖' }}
              </span>
            <small v-if="selectedNodePermission.constraints.length">
              {{ selectedNodePermission.constraints.join('；') }}
            </small>
            <button
              class="smart-delete-trigger"
              :disabled="busy"
              :title="smartDeleteUnavailableReason || '分析删除当前节点对关联流程的影响'"
              @click="requestSmartDelete(selectedNodeIds)"
            >
              智能删除并分析关联流程
            </button>
            <small
              v-if="smartDeleteUnavailableReason"
              class="smart-delete-unavailable-hint"
            >
              {{ smartDeleteUnavailableReason }}
            </small>
          </div>
            <p>{{ inspectedCapabilityPresentation.summary }}</p>
            <div v-if="inspectedCapabilityPresentation.businessUses.length" class="business-use-list">
              <strong>可帮助业务人员完成</strong>
              <span v-for="item in inspectedCapabilityPresentation.businessUses" :key="item">
                {{ item }}
              </span>
            </div>
            <div class="capability-io">
              <span>
                <strong>需要：</strong>
                {{ inspectedCapability.requires.map(stateFieldName).join('、') || '无需前置业务数据' }}
              </span>
              <span>
                <strong>产出：</strong>
                {{ inspectedCapability.provides.map(stateFieldName).join('、') || '由内部决策流程控制' }}
              </span>
            </div>
          </section>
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

        <section v-if="!designSession" class="build-start-card">
          <span>流程构建</span>
          <strong>需求确认后自动生成候选流程</strong>
          <p v-if="pendingBuildMessage">
            已收到构建需求，系统将生成可预览的流程草稿。这里确认的是流程结构；实际论文或其他业务文件
            在候选流程生成后，于沙箱测试或正式调用时上传。
          </p>
          <p v-else>先在左侧发送业务需求；系统识别为流程构建后，会自动生成候选图。</p>
          <button
            class="primary"
            :disabled="busy || !pendingBuildMessage"
            @click="createDesignSession(pendingBuildMessage)"
          >
            {{ busy ? `处理中 ${formatElapsed(processingElapsedSeconds)}` : '重新生成候选流程' }}
          </button>
        </section>

        <section class="sandbox-panel">
          <div class="panel-heading">
            <div>
              <h2>沙箱对话</h2>
              <span>当前 Revision {{ build?.current_manifest_revision ?? 0 }}</span>
            </div>
          </div>
          <p class="panel-note">
            发送一条业务测试消息。系统会以当前流程运行，并保留可追溯的节点执行记录。
          </p>

          <div class="sandbox-messages" role="log" aria-live="polite">
            <div v-if="!sandboxMessages.length" class="sandbox-intro">
              <strong>开始一次沙箱对话</strong>
              <p>测试消息会作为流程入口的 <code>message</code> 字段提交。</p>
            </div>
            <article
              v-for="message in sandboxMessages"
              :key="message.id"
              :class="['sandbox-message', message.role]"
            >
              <div class="sandbox-message-header">
                <small>{{ message.role === 'user' ? '测试输入' : 'Agent 沙箱' }}</small>
                <span
                  v-if="message.status"
                  :class="['sandbox-status', message.status]"
                >
                  {{
                    message.status === 'running'
                      ? '运行中'
                      : message.status === 'succeeded'
                        ? '已完成'
                        : message.status === 'cancelled'
                          ? '已取消'
                          : '失败'
                  }}
                </span>
              </div>
              <p>{{ message.content }}</p>
              <div v-if="message.status === 'running'" class="sandbox-progress-note">
                <span class="processing-spinner" aria-hidden="true"></span>
                <span>任务事件会实时更新，最终结构化结果将在完成后回传。</span>
              </div>
              <ol v-if="message.events?.length" class="stream-event-cards">
                <li v-for="event in message.events" :key="event.event_id">
                  <strong>{{ event.display.title }}</strong>
                  <span v-if="event.display.status" :data-status="event.display.status">
                    {{ event.display.status }}
                  </span>
                  <small>{{ event.display.summary || event.event_type }}</small>
                </li>
              </ol>
              <details
                v-if="message.task && message.status !== 'running'"
                class="sandbox-details"
              >
                <summary>
                  执行详情 · {{ taskSteps(message.task).length }} 个节点
                </summary>
                <pre>{{ JSON.stringify(taskOutput(message.task), null, 2) }}</pre>
                <ol v-if="taskSteps(message.task).length" class="execution-steps">
                  <li
                    v-for="(step, index) in taskSteps(message.task)"
                    :key="`${String(step.sequence ?? index)}-${String(step.node_id ?? index)}`"
                  >
                    <strong>{{ step.sequence }}. {{ step.node_id }}</strong>
                    <span :class="['step-status', String(step.status).toLowerCase()]">
                      {{ step.status }}
                    </span>
                    <small>{{ step.capability_id }}@{{ step.capability_version }}</small>
                  </li>
                </ol>
              </details>
            </article>
          </div>

          <div class="sandbox-composer">
            <label class="sandbox-field">
              <span>流程入口</span>
              <select v-model="sandboxEntrypoint">
                <option
                  v-for="entrypoint in build?.manifest?.entrypoints ?? []"
                  :key="entrypoint.name"
                  :value="entrypoint.name"
                >
                  {{ entrypoint.name }} · {{ entrypoint.input_schema_ref }}
                </option>
              </select>
            </label>
            <template v-if="sandboxInputMode === 'message'">
              <textarea
                v-model="sandboxMessage"
                rows="3"
                placeholder="输入测试消息，例如：患者使用药物后拔牙创口不愈。"
                @keydown.enter.exact.prevent="runSandbox"
              />
              <label class="sandbox-field">
                <span>或上传文件</span>
                <input
                  type="file"
                  accept=".pdf,.docx,.txt,.md,.json"
                  @change="sandboxFileSelected"
                />
              </label>
              <p v-if="sandboxFile" class="sandbox-upload-note">
                已选择 {{ sandboxFile.name }}；执行时将上传并以 ArtifactRef 注入沙箱。
              </p>
            </template>
            <template v-else>
              <label class="sandbox-field">
                <span>{{ sandboxInputMode === 'paper' ? '论文文件名' : '文件名' }}</span>
                <input v-model="sandboxPaperFilename" placeholder="例如 review.txt" />
              </label>
              <textarea
                v-model="sandboxPaperText"
                rows="5"
                :placeholder="sandboxInputMode === 'paper' ? '粘贴论文正文，用于验证论文分析流程。' : '粘贴文件文本内容，用于验证文件处理流程。'"
              />
            </template>
            <fieldset v-if="build?.manifest?.nodes.length" class="sandbox-expectations">
              <legend>预期命中节点（可选）</legend>
              <label v-for="node in build.manifest.nodes" :key="node.id">
                <input v-model="sandboxExpectedNodeIds" type="checkbox" :value="node.id" />
                {{ nodeBusinessName(node.id) }}
              </label>
            </fieldset>
            <p v-if="sandboxExecutedNodeIds.length" class="sandbox-hit-summary">
              本次实际命中：{{ sandboxExecutedNodeIds.map(nodeBusinessName).join('、') }}。绿色节点为执行轨迹。
            </p>
            <button
              class="primary"
              :disabled="busy || !sandboxInputReady || !build?.manifest || !readiness?.ready_for_test"
              @click="runSandbox"
            >
              执行并验证流程命中
            </button>
          </div>
        </section>

        <section v-if="build?.status === 'PUBLISHED' || deployments.length" class="deployment-panel">
          <div class="panel-heading">
            <div>
              <h2>Agent 部署</h2>
              <span>仅从已发布、不可变的交付包创建服务</span>
            </div>
          </div>
          <div v-if="build?.status === 'PUBLISHED'" class="deployment-create">
            <input
              v-model="deploymentName"
              maxlength="63"
              pattern="[a-z0-9-]+"
              placeholder="服务名，例如 document-analyzer"
            />
            <button
              class="primary"
              :disabled="busy || !deploymentName.trim()"
              @click="deployPublishedAgent"
            >
              构建并部署
            </button>
          </div>
          <p v-else class="panel-note">当前版本尚未发布，不能创建对外 Agent 服务。</p>
          <div v-if="deployments.length" class="deployment-list">
            <article v-for="deployment in deployments" :key="deployment.id" class="deployment-item">
              <div>
                <strong>{{ deployment.name }}</strong>
                <span :class="['deployment-status', deployment.status.toLowerCase()]">
                  {{ deployment.status }}
                </span>
              </div>
              <code v-if="deployment.status === 'READY'">{{ deployment.chat_endpoint }}</code>
              <p v-if="deployment.failure_detail" class="deployment-error">{{ deployment.failure_detail }}</p>
              <small>{{ deployment.solution_id }}@{{ deployment.solution_version }} · {{ deployment.release_artifact_sha256.slice(0, 12) }}</small>
              <div class="actions">
                <button
                  v-if="deployment.status === 'READY'"
                  class="ghost"
                  :disabled="busy"
                  @click="stopDeployment(deployment)"
                >
                  停止服务
                </button>
              </div>
            </article>
          </div>
        </section>
      </aside>
    </section>

    <div
      v-if="smartDeleteAnalysis"
      class="smart-delete-backdrop"
      @click.self="closeSmartDelete"
    >
      <section
        class="smart-delete-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="smart-delete-title"
      >
        <div class="panel-heading">
          <div>
            <span class="eyebrow">SMART GRAPH SURGERY</span>
            <h2 id="smart-delete-title">智能删除影响分析</h2>
          </div>
          <button class="ghost" @click="closeSmartDelete">关闭</button>
        </div>

        <div class="delete-impact-summary">
          <strong>
            删除：
            {{
              smartDeleteAnalysis.impact.selected_node_ids
                .map(nodeBusinessName)
                .join('、')
            }}
          </strong>
          <span
            v-for="item in smartDeleteAnalysis.impact.summary"
            :key="item"
          >
            {{ item }}
          </span>
          <template
            v-for="(fields, nodeId) in smartDeleteAnalysis.impact.missing_inputs"
            :key="nodeId"
          >
            <span>
              {{ nodeBusinessName(String(nodeId)) }} 将缺少：
              {{ fields.map(stateFieldName).join('、') }}
            </span>
          </template>
        </div>

        <div
          v-if="smartDeleteAnalysis.impact.protected_reasons.length"
          class="delete-protected"
        >
          <strong>当前不能删除</strong>
          <span
            v-for="reason in smartDeleteAnalysis.impact.protected_reasons"
            :key="reason"
          >
            {{ reason }}
          </span>
        </div>

        <div v-if="smartDeleteAnalysis.options.length" class="delete-options">
          <article
            v-for="option in smartDeleteAnalysis.options"
            :key="option.option_id"
            :class="[
              'delete-option',
              { selected: selectedDeleteOption?.option_id === option.option_id },
            ]"
            @click="previewDeleteOption(option)"
          >
            <div class="delete-option-heading">
              <div>
                <strong>{{ option.title }}</strong>
                <span>{{ deleteStrategyName(option.strategy) }}</span>
              </div>
              <span v-if="option.recommended" class="recommended-chip">
                推荐
              </span>
              <span class="score-chip">{{ option.score }} 分</span>
            </div>
            <p>{{ option.business_summary }}</p>
            <div class="delete-option-facts">
              <span>
                删除 {{ option.removed_nodes.length }} 个节点：
                {{ option.removed_nodes.map(nodeBusinessName).join('、') || '无' }}
              </span>
              <span v-if="option.replacement_nodes.length">
                新增或替换：{{ option.replacement_nodes.join('、') }}
              </span>
              <span>调整 {{ option.changed_edges.length }} 条连线</span>
              <span v-if="option.lost_outputs.length" class="validation-error">
                丢失产出：{{ option.lost_outputs.map(stateFieldName).join('、') }}
              </span>
              <span v-else>原要求的必需产出仍然保留</span>
            </div>
            <button
              class="primary"
              :disabled="busy || !option.validation.valid"
              @click.stop="chooseDeleteOption(option)"
            >
              采用该方案并生成候选修改
            </button>
          </article>
        </div>
        <p v-else-if="!smartDeleteAnalysis.impact.protected_reasons.length">
          没有找到通过完整图校验的安全删除方案，当前 Revision 保持不变。
        </p>
      </section>
    </div>
  </main>
</template>
