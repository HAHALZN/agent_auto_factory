<script setup lang="ts">
import '@vue-flow/core/dist/style.css'
import '@vue-flow/core/dist/theme-default.css'

import { VueFlow, type NodeMouseEvent } from '@vue-flow/core'
import { GitBranch, Play, Rocket } from 'lucide-vue-next'
import { computed, ref } from 'vue'

import { toWorkflowFlow } from '../../adapters/workflow-graph'
import type { WorkflowDraftV2, WorkflowNodeV2 } from '../../types'
import NodeInspector from './NodeInspector.vue'
import WorkflowNode from './WorkflowNode.vue'

const props = defineProps<{ draft: WorkflowDraftV2; busy?: boolean; canRelease?: boolean; released?: boolean }>()
const version = defineModel<string>('version', { default: '1.0.0' })
defineEmits<{ test: []; release: []; run: [] }>()

const selectedNode = ref<WorkflowNodeV2 | null>(null)
const projection = computed(() => {
  try {
    return { flow: toWorkflowFlow(props.draft), error: '' }
  } catch (cause) {
    return {
      flow: { nodes: [], edges: [] },
      error: cause instanceof Error ? cause.message : 'Graph IR 无法解析',
    }
  }
})

function selectNode(event: NodeMouseEvent): void {
  selectedNode.value = event.node.data.node as WorkflowNodeV2
}
</script>

<template>
  <section class="workflow-panel" aria-label="工作流编排">
    <header class="workflow-header">
      <div class="workflow-title-stack"><small>Delivery Graph Draft</small><strong>{{ draft.graph.name }}</strong></div>
      <div class="workflow-header-actions">
        <span class="header-action"><GitBranch :size="14" /> r{{ draft.graph.revision }}</span>
        <button class="header-action" :disabled="busy" @click="$emit('test')"><Play :size="14" /> 沙箱测试</button>
        <button v-if="released" class="save-button" :disabled="busy" @click="$emit('run')"><Play :size="14" /> 运行</button>
        <template v-else>
          <input v-model="version" class="release-version-input" data-testid="release-version" aria-label="发布版本号" :disabled="busy || !canRelease" />
          <button class="save-button" :disabled="busy || !canRelease" @click="$emit('release')"><Rocket :size="14" /> 发布</button>
        </template>
      </div>
    </header>
    <div class="workflow-subbar">
      <div><span class="active-pill">只读拓扑</span><span>节点可拖动；连线来自 Graph IR</span></div>
      <span>{{ draft.graph.nodes.length }} 节点 · {{ draft.graph.edges.length }} 连线</span>
    </div>
    <div class="canvas-viewport">
      <div v-if="projection.error" class="graph-projection-error"><strong>无法展示 Graph IR</strong><span>{{ projection.error }}</span></div>
      <VueFlow
        v-else
        :nodes="projection.flow.nodes"
        :edges="projection.flow.edges"
        :nodes-connectable="false"
        :edges-updatable="false"
        :delete-key-code="null"
        fit-view-on-init
        :min-zoom="0.45"
        :max-zoom="1.6"
        @node-click="selectNode"
        @pane-click="selectedNode = null"
      >
        <template #node-workflow="slotProps"><WorkflowNode :data="slotProps.data" /></template>
      </VueFlow>
      <Transition name="inspector"><NodeInspector v-if="selectedNode" :node="selectedNode" @close="selectedNode = null" /></Transition>
    </div>
  </section>
</template>

<style>
.vue-flow{width:100%;height:100%}.vue-flow__edge-text{font-size:10px;fill:var(--muted)}.vue-flow__edge-textbg{fill:#fff;fill-opacity:.92}.ir-workflow-node{width:172px;min-height:68px;display:grid;grid-template-columns:31px minmax(0,1fr);gap:9px;align-items:center;padding:10px;border:1px solid rgba(20,20,18,.14);border-radius:11px;background:rgba(255,255,255,.98);box-shadow:0 2px 7px rgba(20,20,18,.05)}.vue-flow__node.selected .ir-workflow-node{border-color:rgba(0,122,255,.62);box-shadow:0 0 0 3px rgba(0,122,255,.11)}.ir-workflow-node.kind-start,.ir-workflow-node.kind-end{width:112px}.ir-workflow-node.kind-validator{background:#faf7ff}.ir-workflow-node.kind-human_task{background:#fff9ef}.ir-workflow-node .node-icon{position:static}.ir-workflow-node .node-icon.start{color:#1677ff;background:#edf4ff}.ir-workflow-node .node-icon.end{color:#69727c;background:#f0f1f2}.ir-workflow-node .node-icon.validator{color:#7b55d6;background:#f5efff}.ir-workflow-node .node-icon.human_task{color:#b36d22;background:#fff4e8}.ir-workflow-node .node-icon.router{color:#2579ad;background:#edf7ff}.ir-workflow-node .vue-flow__handle{width:7px;height:7px;border:1.5px solid #a6a6a1;background:#fff}.canvas-viewport .node-inspector{z-index:10;top:14px}.inspector-json{max-height:116px;overflow:auto;margin-top:5px;padding:8px;border-radius:7px;background:#f6f6f4;color:#4c4c49;font-size:9px;white-space:pre-wrap}.header-action:disabled,.save-button:disabled{opacity:.42;cursor:not-allowed}
.release-version-input{width:62px;height:30px;padding:0 7px;border:1px solid var(--line);border-radius:8px;background:#fff;color:var(--muted);font-size:10px}.release-version-input:disabled{opacity:.45}.graph-projection-error{position:absolute;inset:0;display:grid;place-content:center;gap:6px;text-align:center;color:#9a3131}.graph-projection-error span{max-width:420px;color:var(--muted);font-size:11px}
</style>
