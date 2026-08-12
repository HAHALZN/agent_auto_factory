<script setup lang="ts">
import { storeToRefs } from 'pinia'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import RuntimePanel from './components/runtime/RuntimePanel.vue'
import TestDrawer from './components/sandbox/TestDrawer.vue'
import ConversationSidebar from './components/shell/ConversationSidebar.vue'
import GraphWorkspace from './components/workflow/GraphWorkspace.vue'
import type { ActivityAsset, AgentAsset, AgentTemplateAsset, ProjectAsset } from './mock/assets'
import AgentCreationPage from './pages/AgentCreationPage.vue'
import CapabilitiesPage from './pages/CapabilitiesPage.vue'
import MyAgentsPage from './pages/MyAgentsPage.vue'
import ProjectsPage from './pages/ProjectsPage.vue'
import HumanTasksPage from './pages/HumanTasksPage.vue'
import RunRecordsPage from './pages/RunRecordsPage.vue'
import TemplatesPage from './pages/TemplatesPage.vue'
import VersionsPage from './pages/VersionsPage.vue'
import { useAgentCreationStore } from './stores/agent-creation'
import { useMockAssetsStore } from './stores/mock-assets'
import { useRuntimeDebuggerStore } from './stores/runtime-debugger'
import { useSessionStore } from './stores/session'

type Section = 'chat' | 'my-agents' | 'templates' | 'capabilities' | 'human-tasks' | 'projects' | 'versions' | 'records' | 'settings'

const auth = useSessionStore()
const creation = useAgentCreationStore()
const assets = useMockAssetsStore()
const runtimeDebugger = useRuntimeDebuggerStore()
const { session, sandboxInput, releaseVersion, productionInput, humanDecision, productionRun, busy } = storeToRefs(creation)
const { agents, projects, templates, recentActivities } = storeToRefs(assets)
const { run: debugRun } = storeToRefs(runtimeDebugger)

const activeSection = ref<Section>('chat')
const activeAgentId = ref<string | null>(null)
const selectedRecordApp = ref<AgentAsset | null>(null)
const selectedVersionAgent = ref<AgentAsset | null>(null)
const selectedRunId = ref<string | null>(null)
const testOpen = ref(false)
const runtimeOpen = ref(false)

const activeName = computed(() => session.value?.solution?.name ?? '新建 Agent')

onMounted(async () => {
  try {
    await auth.login()
  } catch (cause) {
    creation.error = cause instanceof Error ? cause.message : '登录失败'
  }
})
onBeforeUnmount(() => {
  creation.dispose()
  runtimeDebugger.dispose()
})

watch(() => productionRun.value, () => {
  if (productionRun.value) void runtimeDebugger.attach(productionRun.value)
})

watch(() => session.value?.release?.id, (releaseId) => {
  const release = session.value?.release
  if (!releaseId || !release) return
  assets.addV2Projection({
    id: release.id,
    source: 'v2',
    name: session.value?.solution?.name ?? release.graph_id,
    description: session.value?.solution?.goal ?? '由 V2 创建会话发布的可执行 Agent。',
    projectId: 'v2-workspace',
    projectName: '当前工作区',
    version: `v${release.version}`,
    status: 'running',
    appStatus: '已发布',
    updatedAt: '刚刚发布',
  })
})

function closePanels(): void {
  testOpen.value = false
  runtimeOpen.value = false
}

function startNewConversation(prefill = ''): void {
  creation.resetSession()
  creation.composerDraft = prefill
  activeSection.value = 'chat'
  activeAgentId.value = null
  closePanels()
}

function navigate(section: string): void {
  activeSection.value = section as Section
  closePanels()
}

function openAgent(agent: AgentAsset): void {
  startNewConversation(`基于「${agent.name}」创建一个新的 Agent，并保留其业务目标。`)
  activeAgentId.value = agent.id
}

function editAgent(agent: AgentAsset | null): void {
  if (agent) openAgent(agent)
  else startNewConversation()
}

function chatFromRecord(agent: Pick<AgentAsset, 'name'>): void {
  startNewConversation(`基于「${agent.name}」创建一个新的 Agent。`)
}

function copyAgent(agent: AgentAsset): void {
  assets.agents.unshift({ ...agent, id: `mock-copy-${Date.now()}`, source: 'mock', name: `${agent.name} 副本`, version: 'v0.1', status: 'draft', appStatus: '草稿', updatedAt: '刚刚创建' })
}

function viewVersions(agent: AgentAsset): void {
  selectedVersionAgent.value = agent
  activeSection.value = 'versions'
}

function viewRunRecords(agent: AgentAsset, runId: string | null = null): void {
  selectedRecordApp.value = agent
  selectedRunId.value = runId
  activeSection.value = 'records'
}

function createFromTemplate(template: AgentTemplateAsset): void {
  startNewConversation(`基于「${template.name}」模板创建一个新的 Agent。我会继续补充业务规则与输出方式。`)
}

function createInProject(project: ProjectAsset): void {
  startNewConversation(`为「${project.name}」创建一个新的 Agent。`)
}

function openActivity(activity: ActivityAsset): void {
  startNewConversation(`基于历史记录「${activity.title}」创建或调整一个 Agent：${activity.summary}`)
  if (activity.type === 'task') activity.read = true
}

async function publishDraft(): Promise<void> {
  await creation.release()
}
</script>

<template>
  <main class="app-shell">
    <ConversationSidebar
      :active-section="activeSection"
      :recent-activities="recentActivities"
      :projects="projects"
      :agents="agents"
      :active-agent-id="activeAgentId"
      @new="startNewConversation()"
      @navigate="navigate"
      @open-activity="openActivity"
      @open-agent="openAgent"
      @new-in-project="createInProject"
    />

    <AgentCreationPage v-if="activeSection === 'chat'">
      <template #workflow>
        <GraphWorkspace
          v-if="session?.draft || session?.graph_candidate"
          :draft="session.draft"
          :candidate="session.graph_candidate"
          :busy="busy"
          :can-release="session.phase === 'READY_TO_RELEASE'"
          :released="Boolean(session.release)"
          v-model:version="releaseVersion"
          @test="testOpen = true"
          @release="publishDraft"
          @run="runtimeOpen = true"
        />
      </template>
    </AgentCreationPage>

    <MyAgentsPage v-else-if="activeSection === 'my-agents'" :agents="agents" @chat="openAgent" @edit="editAgent" @copy="copyAgent" @versions="viewVersions" @records="viewRunRecords" />
    <TemplatesPage v-else-if="activeSection === 'templates'" :templates="templates" @create="createFromTemplate" />
    <CapabilitiesPage v-else-if="activeSection === 'capabilities'" />
    <HumanTasksPage v-else-if="activeSection === 'human-tasks'" />
    <ProjectsPage v-else-if="activeSection === 'projects'" :projects="projects" :agents="agents" />
    <VersionsPage v-else-if="activeSection === 'versions'" :agent="selectedVersionAgent" @back="navigate('my-agents')" @chat="openAgent" />
    <RunRecordsPage v-else-if="activeSection === 'records'" :app="selectedRecordApp" :initial-run-id="selectedRunId" @back="navigate('my-agents')" @chat="chatFromRecord" />
    <section v-else class="content-page settings-page" data-page="settings">
      <header class="content-page-header"><div><p class="eyebrow">工作区</p><h1>设置</h1><p>一期保留原型设置入口，模型、环境与成员治理后续接入。</p></div></header>
      <div class="settings-card"><h2>产品工作区</h2><p>Agent 创建与发布沿用 V2 业务合同；生产 Graph 运行和调试使用 V3 API。</p></div>
    </section>

    <TestDrawer
      v-if="session?.draft"
      v-model="sandboxInput"
      :open="testOpen"
      :draft="session.draft"
      :run="session.sandbox_run"
      :busy="busy"
      @close="testOpen = false"
      @run="creation.runSandbox"
    />
    <RuntimePanel
      v-if="session?.release"
      v-model:input="productionInput"
      v-model:decision="humanDecision"
      :open="runtimeOpen"
      :release="session.release"
      :run="debugRun || productionRun"
      :input-schema="session.draft?.graph.entrypoints[0]?.input_schema ?? {}"
      :input-ui-schema="session.draft?.graph.entrypoints[0]?.input_ui_schema ?? {}"
      :busy="busy"
      @close="runtimeOpen = false"
      @start="creation.startRun"
      @resume="creation.resumeRun"
    />
  </main>
</template>
