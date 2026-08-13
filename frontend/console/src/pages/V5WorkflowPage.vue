<script setup lang="ts">
import { storeToRefs } from 'pinia'
import { ref } from 'vue'

import BuildReviewPanel from '../components/v5/BuildReviewPanel.vue'
import ConversationPanel from '../components/v5/ConversationPanel.vue'
import LearningGovernancePanel from '../components/v5/LearningGovernancePanel.vue'
import PatchDiffPanel from '../components/v5/PatchDiffPanel.vue'
import RuntimeDebugger from '../components/v5/RuntimeDebugger.vue'
import StageCanvas from '../components/v5/StageCanvas.vue'
import StageInspector from '../components/v5/StageInspector.vue'
import { useV5AuthoringStore } from '../stores/v5-authoring'
import { useV5AuthoringSessionStore } from '../stores/v5-authoring-session'
import { useV5BuildStore } from '../stores/v5-build'
import { useV5DebuggerStore } from '../stores/v5-debugger'

const authoring = useV5AuthoringStore()
const authoringSession = useV5AuthoringSessionStore()
const build = useV5BuildStore()
const runtime = useV5DebuggerStore()
const { revision, candidate, selectedStageId, selectedActionId, selectedStage, canConfirmCandidate, stale, busy: authoringBusy, error: authoringError } = storeToRefs(authoring)
const { candidate: sessionCandidate, revision: sessionRevision, canConfirmCandidate: sessionCanConfirm, busy: sessionBusy, stale: sessionStale } = storeToRefs(authoringSession)
const { candidate: buildCandidate, review, release, runView, canConfirm: canConfirmBuild, busy: buildBusy, error: buildError } = storeToRefs(build)
const { view: debuggerView, busy: runtimeBusy, error: runtimeError } = storeToRefs(runtime)
const tab = ref<'design' | 'release' | 'runtime' | 'learning'>('design')
const workflowId = ref('')
const revisionNumber = ref(1)
const candidateId = ref('')
const releaseVersion = ref(1)
const runId = ref('')
const runInput = ref('{}')
const inputError = ref('')

async function loadRevision(): Promise<void> {
  if (!workflowId.value) return
  await authoring.loadRevision(workflowId.value, revisionNumber.value).catch(() => undefined)
}

async function loadCandidate(): Promise<void> {
  if (!workflowId.value) return
  await authoring.loadCandidate(workflowId.value).catch(() => undefined)
}

async function createBuild(): Promise<void> {
  if (!revision.value) return
  await build.create(revision.value).catch(() => undefined)
  if (buildCandidate.value) candidateId.value = buildCandidate.value.id
  tab.value = 'release'
}

async function loadBuild(): Promise<void> {
  if (!candidateId.value) return
  await build.load(candidateId.value).catch(() => undefined)
}

async function compile(): Promise<void> {
  await build.compile(releaseVersion.value).catch(() => undefined)
}

async function startRun(): Promise<void> {
  try {
    const value = JSON.parse(runInput.value) as unknown
    if (!value || Array.isArray(value) || typeof value !== 'object') throw new Error('Run 输入必须是 JSON 对象')
    inputError.value = ''
    await build.startRun(value as Record<string, unknown>)
    if (runView.value) runId.value = runView.value.id
    tab.value = 'runtime'
  } catch (cause) {
    inputError.value = cause instanceof Error ? cause.message : 'Run 输入无效'
  }
}

async function loadDebugger(): Promise<void> {
  if (!runId.value) return
  await runtime.attach(runId.value).catch(() => undefined)
}
</script>

<template>
  <section class="v5-workflow-page" data-page="v5-workflow">
    <header><div><p>TOP-DOWN HUMAN-FIRST</p><h1>V5 Workflow Console</h1><span>从不可变 Revision，经 Human-first Build/Release，启动可暂停恢复的 Run。</span></div><nav><button :class="{ active: tab === 'design' }" @click="tab = 'design'">业务设计</button><button :class="{ active: tab === 'release' }" @click="tab = 'release'">发布审查</button><button :class="{ active: tab === 'runtime' }" @click="tab = 'runtime'">运行调试</button><button :class="{ active: tab === 'learning' }" @click="tab = 'learning'">学习治理</button></nav></header>

    <template v-if="tab === 'design'">
      <div class="toolbar"><input v-model="workflowId" placeholder="workflow id" aria-label="Workflow ID" /><input v-model.number="revisionNumber" type="number" min="1" aria-label="Revision" /><button :disabled="authoringBusy" @click="loadRevision">加载 Revision</button><button :disabled="authoringBusy || !workflowId" @click="loadCandidate">加载候选 Patch</button><button :disabled="!revision || buildBusy" @click="createBuild">创建 Human-first Build</button></div>
      <p v-if="authoringError" class="v5-error">{{ authoringError }}</p>
      <div class="v5-workspace">
        <ConversationPanel />
        <main>
          <template v-if="sessionCandidate">
            <div class="revision-bar"><strong>候选图：{{ sessionCandidate.candidate_graph.name }}</strong><span>base r{{ sessionCandidate.pending_patch.base_revision }} · {{ sessionCandidate.content_hash.slice(0, 12) }}</span></div>
            <StageCanvas :graph="sessionCandidate.candidate_graph" />
            <PatchDiffPanel :candidate="sessionCandidate" :can-confirm="sessionCanConfirm" :busy="sessionBusy" :stale="sessionStale" @confirm="authoringSession.confirm" />
          </template>
          <template v-else-if="sessionRevision">
            <div class="revision-bar"><strong>{{ sessionRevision.graph.name }}</strong><span>Revision {{ sessionRevision.revision }} · {{ sessionRevision.content_hash.slice(0, 12) }}</span></div>
            <StageCanvas :graph="sessionRevision.graph" :selected-stage-id="selectedStageId" @select-stage="authoring.selectStage" />
          </template>
          <template v-else-if="revision">
            <div class="revision-bar"><strong>{{ revision.graph.name }}</strong><span>Revision {{ revision.revision }} · {{ revision.content_hash.slice(0, 12) }}</span></div>
            <StageCanvas :graph="revision.graph" :selected-stage-id="selectedStageId" @select-stage="authoring.selectStage" />
            <PatchDiffPanel v-if="candidate" :candidate="candidate" :can-confirm="canConfirmCandidate" :stale="stale" :busy="authoringBusy" @confirm="authoring.confirmCandidate" />
          </template>
          <div v-else class="v5-empty"><strong>自然语言对话建图，或加载已确认的 V5 Revision</strong><p>左侧发起对话式建图；候选 Patch 只有在 hash-bound 确认后才产生新 Revision。</p></div>
        </main>
        <StageInspector v-if="selectedStage && !sessionCandidate && !sessionRevision" :stage="selectedStage" :selected-action-id="selectedActionId" @select-action="authoring.selectAction" />
      </div>
    </template>

    <template v-else-if="tab === 'release'">
      <div class="toolbar"><input v-model="candidateId" placeholder="build candidate id" aria-label="Build Candidate ID" /><button :disabled="buildBusy || !candidateId" @click="loadBuild">加载 Build Review</button><input v-model.number="releaseVersion" type="number" min="1" aria-label="Release Version" /></div>
      <p v-if="buildError" class="v5-error">{{ buildError }}</p>
      <main v-if="review && buildCandidate" class="release-workspace">
        <BuildReviewPanel :review="review" :candidate-status="buildCandidate.status" :busy="buildBusy" @confirm="build.confirm" />
        <section class="release-actions"><button v-if="buildCandidate.status === 'CONFIRMED' && !release" :disabled="buildBusy" @click="compile">编译不可变 Release</button><template v-if="release"><p>Release {{ release.id }} · Snapshot {{ release.snapshot_ref.id }} · {{ release.compiler_version }}</p><textarea v-model="runInput" rows="6" aria-label="Run input JSON" /><p v-if="inputError" class="v5-error">{{ inputError }}</p><button :disabled="buildBusy" @click="startRun">启动 Human-first Run</button></template></section>
      </main>
      <div v-else class="v5-empty"><strong>审查 Action 级 Execution Binding</strong><p>HUMAN_PRIMARY 是正式覆盖；HUMAN_GATE 只负责业务分支决策。</p></div>
    </template>

    <template v-else-if="tab === 'runtime'">
      <div class="toolbar"><input v-model="runId" placeholder="run id" aria-label="Run ID" /><button :disabled="runtimeBusy || !runId" @click="loadDebugger">加载 Debugger</button></div>
      <p v-if="runtimeError" class="v5-error">{{ runtimeError }}</p>
      <main v-if="debuggerView" class="debug-workspace"><RuntimeDebugger :debugger-view="debuggerView" /></main>
      <div v-else class="v5-empty"><strong>加载 Snapshot-bound Runtime Debugger</strong><p>以 ActionExecution 为主投影，显示 Human Task、治理、Checkpoint 与有序事件。</p></div>
    </template>
    <LearningGovernancePanel v-else />
  </section>
</template>

<style scoped>
.v5-workflow-page{height:100%;display:flex;flex-direction:column;background:#f7f7f5}.v5-workflow-page>header{min-height:82px;display:flex;align-items:center;justify-content:space-between;gap:20px;padding:14px 24px;border-bottom:1px solid var(--line);background:#fff}.v5-workflow-page>header p{font-size:9px;color:var(--blue);font-weight:700}.v5-workflow-page>header span{font-size:10px;color:var(--muted)}.v5-workflow-page>header nav,.toolbar{display:flex;gap:6px}.v5-workflow-page button,.v5-workflow-page input,.v5-workflow-page textarea{padding:8px;border:1px solid var(--line);border-radius:8px;background:#fff}.v5-workflow-page>header nav button.active{color:#1768c5;border-color:#8ebae7;background:#edf6ff}.toolbar{padding:10px 20px;border-bottom:1px solid var(--line);background:#fcfcfb}.toolbar input:first-child{min-width:250px}.v5-workspace{flex:1;min-height:0;display:grid;grid-template-columns:320px minmax(0,1fr) 440px}.v5-workspace>main{overflow:auto}.revision-bar{display:flex;justify-content:space-between;padding:14px 20px}.revision-bar span,.v5-empty p,.release-actions p{font-size:10px;color:var(--muted)}.v5-empty{flex:1;display:grid;place-content:center;text-align:center;gap:8px}.v5-error{padding:8px 20px;color:#a43d35;background:#fff0ee}.release-workspace,.debug-workspace{overflow:auto;padding:22px}.release-workspace{display:grid;grid-template-columns:minmax(0,2fr) minmax(280px,1fr);gap:18px}.release-actions{display:grid;align-content:start;gap:10px;padding:14px;border:1px solid var(--line);border-radius:10px;background:#fff}.release-actions button{color:#fff;border:0;background:#1768c5}@media(max-width:800px){.v5-workflow-page>header{align-items:flex-start;flex-direction:column}.toolbar{overflow:auto}.v5-workspace,.release-workspace{display:block;overflow:auto}.v5-workspace>main{min-height:280px}}
</style>
