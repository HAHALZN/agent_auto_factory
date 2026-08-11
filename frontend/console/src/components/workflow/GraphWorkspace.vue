<script setup lang="ts">
import '@vue-flow/core/dist/style.css'
import '@vue-flow/core/dist/theme-default.css'

import { VueFlow, type NodeMouseEvent } from '@vue-flow/core'
import { storeToRefs } from 'pinia'
import { GitBranch, Play, Radio, Rocket } from 'lucide-vue-next'
import { computed, ref, shallowRef, watch } from 'vue'

import { layoutWorkflowGraph, type RuntimeWorkflowFlow } from '../../adapters/runtime-workflow-graph'
import { useRuntimeDebuggerStore } from '../../stores/runtime-debugger'
import type { GraphCandidateViewV4, JsonObject, WorkflowDraftV2, WorkflowNodeV2 } from '../../types'
import RuntimeNodeInspector from './RuntimeNodeInspector.vue'
import RuntimeTimeline from './RuntimeTimeline.vue'
import WorkflowNode from './WorkflowNode.vue'

const props = defineProps<{ draft?: WorkflowDraftV2 | null; candidate?: GraphCandidateViewV4 | null; busy?: boolean; canRelease?: boolean; released?: boolean }>()
const version = defineModel<string>('version', { default: '1.0.0' })
defineEmits<{ test: []; release: []; run: [] }>()

const runtime = useRuntimeDebuggerStore()
const { run, live, connected, selectedCheckpointId, displayNodeStates, displayEdgeStates, events, checkpoints, displayInterrupts, selectedState, stateDiff, stageExecutions } = storeToRefs(runtime)
const baseFlow = shallowRef<RuntimeWorkflowFlow>({ nodes: [], edges: [] })
const layoutError = ref('')
const selectedNode = ref<WorkflowNodeV2 | null>(null)
const graph = computed(() => props.candidate?.candidate_graph ?? props.draft?.graph)

watch(graph, async (currentGraph) => {
  if (!currentGraph) return
  try {
    const changes = new Map((props.candidate?.node_changes ?? []).map((item) => [item.node_id, item.change]))
    baseFlow.value = await layoutWorkflowGraph({
      ...currentGraph,
      nodes: currentGraph.nodes.map((node) => ({
        ...node,
        metadata: { ...node.metadata, candidate_change: changes.get(node.id) },
      })),
    })
    layoutError.value = ''
  } catch (cause) {
    layoutError.value = cause instanceof Error ? cause.message : '图布局失败'
  }
}, { immediate: true, deep: true })

const flow = computed((): RuntimeWorkflowFlow => {
  const nodes = baseFlow.value.nodes.map((node) => ({
    ...node,
    data: { ...node.data!, runtime: displayNodeStates.value[`::${node.id}`] ?? null },
  })) as RuntimeWorkflowFlow['nodes']
  const edges = baseFlow.value.edges.map((edge) => {
    const edgeRuntime = displayEdgeStates.value[edge.id]
    const traversed = edgeRuntime?.status === 'TRAVERSED'
    return {
      ...edge,
      animated: traversed && live.value && run.value?.status === 'RUNNING',
      style: { stroke: traversed ? '#23845d' : '#b5b5b1', strokeWidth: traversed ? 2.2 : 1.2, opacity: traversed ? 1 : run.value ? 0.38 : 1 },
      label: edgeRuntime?.traversal_count && edgeRuntime.traversal_count > 1 ? `${edge.label ?? ''} ×${edgeRuntime.traversal_count}`.trim() : edge.label,
      data: { ...edge.data!, runtime: edgeRuntime ?? null },
    }
  }) as RuntimeWorkflowFlow['edges']
  return { nodes, edges }
})
const selectedRuntime = computed(() => selectedNode.value ? displayNodeStates.value[`::${selectedNode.value.id}`] ?? null : null)
const selectedInterrupt = computed(() => selectedNode.value ? displayInterrupts.value.find((item) => item.node_id === selectedNode.value?.id) ?? null : null)
const selectedStageExecution = computed(() => selectedNode.value ? stageExecutions.value.find((item) => item.node_id === selectedNode.value?.id) ?? null : null)

function selectNode(event: NodeMouseEvent): void {
  selectedNode.value = event.node.data.node as WorkflowNodeV2
  runtime.selectedNodeKey = `::${selectedNode.value.id}`
}

async function resume(interruptId: string, value: JsonObject): Promise<void> {
  await runtime.resume(interruptId, value)
}

function changeCheckpoint(checkpointId: string): void {
  if (checkpointId) void runtime.selectCheckpoint(checkpointId)
  else runtime.returnLive()
}
</script>

<template>
  <section class="workflow-panel graph-workspace" aria-label="Graph 运行工作台">
    <header class="workflow-header">
      <div class="workflow-title-stack"><small>Graph V4 Workspace</small><strong>{{ graph?.name }}</strong></div>
      <div class="workflow-header-actions">
        <span class="header-action"><GitBranch :size="14" />r{{ candidate?.committed_revision ?? graph?.revision }}</span>
        <span v-if="candidate" class="candidate-pill">候选 · 待确认</span>
        <span v-if="run" class="runtime-connection" :class="{ connected }"><Radio :size="12" />{{ connected ? 'Live' : run.status }}</span>
        <button v-if="draft && !candidate" class="header-action" :disabled="busy" @click="$emit('test')"><Play :size="14" />沙箱测试</button>
        <button v-if="released" class="save-button" :disabled="busy" @click="$emit('run')"><Play :size="14" />运行</button>
        <template v-else-if="draft && !candidate">
          <input v-model="version" class="release-version-input" aria-label="发布版本号" :disabled="busy || !canRelease" />
          <button class="save-button" :disabled="busy || !canRelease" @click="$emit('release')"><Rocket :size="14" />发布</button>
        </template>
      </div>
    </header>
    <div class="workflow-subbar">
      <div><span :class="run ? 'live-pill' : 'active-pill'">{{ run ? (live ? '实时观察' : '历史观察') : '设计拓扑' }}</span><span>{{ run ? `#${run.id.slice(0, 8)} · ${events.length} events` : '节点可拖动；布局支持循环' }}</span></div>
      <select v-if="checkpoints.length" :value="selectedCheckpointId ?? ''" aria-label="选择 Checkpoint" @change="changeCheckpoint(($event.target as HTMLSelectElement).value)">
        <option value="">最新状态</option>
        <option v-for="checkpoint in checkpoints" :key="checkpoint.checkpoint_id" :value="checkpoint.checkpoint_id">Step {{ checkpoint.step }} · {{ checkpoint.node_id }}</option>
      </select>
      <span v-else>{{ graph?.nodes.length ?? 0 }} 节点 · {{ graph?.edges.length ?? 0 }} 连线</span>
    </div>
    <div class="canvas-viewport">
      <div v-if="layoutError" class="graph-projection-error"><strong>无法展示 Graph</strong><span>{{ layoutError }}</span></div>
      <VueFlow v-else :nodes="flow.nodes" :edges="flow.edges" :nodes-connectable="false" :edges-updatable="false" :delete-key-code="null" fit-view-on-init :min-zoom="0.35" :max-zoom="1.8" @node-click="selectNode" @pane-click="selectedNode = null">
        <template #node-workflow="slotProps"><WorkflowNode :data="slotProps.data" /></template>
      </VueFlow>
      <Transition name="inspector"><RuntimeNodeInspector v-if="selectedNode" :node="selectedNode" :runtime="selectedRuntime" :stage-execution="selectedStageExecution" :checkpoint-state="selectedState" :state-diff="stateDiff" :interrupt="selectedInterrupt" @close="selectedNode = null" @resume="resume" /></Transition>
    </div>
    <RuntimeTimeline v-if="run" :events="events" :checkpoints="checkpoints" :selected-checkpoint-id="selectedCheckpointId" :live="live" @checkpoint="runtime.selectCheckpoint" @live="runtime.returnLive" />
  </section>
</template>

<style>
.graph-workspace .vue-flow{width:100%;height:100%}.graph-workspace .vue-flow__edge-text{font-size:10px;fill:var(--muted)}.graph-workspace .vue-flow__edge-textbg{fill:#fff;fill-opacity:.92}.graph-workspace .ir-workflow-node{position:relative;width:188px;min-height:72px;display:grid;grid-template-columns:31px minmax(0,1fr);gap:9px;align-items:center;padding:10px;border:1px solid rgba(20,20,18,.14);border-radius:11px;background:rgba(255,255,255,.98);box-shadow:0 2px 7px rgba(20,20,18,.05);transition:all 180ms ease}.graph-workspace .ir-workflow-node.kind-start,.graph-workspace .ir-workflow-node.kind-end{width:136px}.graph-workspace .ir-workflow-node.runtime-running{border-color:#1677ff;box-shadow:0 0 0 4px rgba(22,119,255,.12);animation:runtime-pulse 1.4s ease-in-out infinite}.graph-workspace .ir-workflow-node.runtime-succeeded{border-color:#48a57a;background:#f5fcf8}.graph-workspace .ir-workflow-node.runtime-failed{border-color:#c94c43;background:#fff5f4}.graph-workspace .ir-workflow-node.runtime-interrupted{border-color:#d28a26;background:#fff9ee}.graph-workspace .ir-workflow-node.runtime-skipped{opacity:.42}.graph-workspace .runtime-label{position:absolute;right:7px;bottom:5px;color:var(--muted);font-size:7px;font-weight:700}.graph-workspace .attempt-badge{position:absolute;right:-8px;top:-8px;padding:2px 5px;border-radius:9px;color:#fff;background:#30302e;font-size:8px}.graph-workspace .node-icon{position:static}.graph-workspace .vue-flow__handle{width:7px;height:7px;border:1.5px solid #a6a6a1;background:#fff}.graph-workspace .canvas-viewport .node-inspector{z-index:10;top:14px}.runtime-connection{height:25px;display:flex;align-items:center;gap:4px;padding:0 7px;border-radius:8px;color:var(--muted);background:var(--fill);font-size:9px}.runtime-connection.connected{color:#167955;background:#edf9f3}.live-pill{color:#1677ff;font-weight:650}.workflow-subbar select{max-width:190px;padding:4px 7px;border:1px solid var(--line);border-radius:7px;background:#fff;font-size:9px}@keyframes runtime-pulse{50%{box-shadow:0 0 0 7px rgba(22,119,255,.05)}}
</style>
