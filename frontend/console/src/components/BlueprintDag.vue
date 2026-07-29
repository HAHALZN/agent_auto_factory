<script setup lang="ts">
import { computed } from 'vue'
import {
  MarkerType,
  VueFlow,
  type Edge,
  type Node,
  type NodeMouseEvent,
} from '@vue-flow/core'
import '@vue-flow/core/dist/style.css'
import '@vue-flow/core/dist/theme-default.css'

import { topDownNodePositions } from '../dag-layout'
import type { BlockAccessReport, BlueprintBlock, SolutionBlueprint } from '../types'

const props = defineProps<{
  blueprint: SolutionBlueprint
  selectedBlockId?: string | null
  blockAccess?: BlockAccessReport[]
}>()

const emit = defineEmits<{
  select: [block: BlueprintBlock]
  enter: [block: BlueprintBlock]
}>()

const blockStatusPresentation = {
  UNCONFIGURED: { icon: '○', label: '待细化' },
  DRAFT: { icon: '◐', label: '细化中' },
  CONFIRMED: { icon: '✓', label: '已确认' },
  AFFECTED: { icon: '!', label: '受变更影响' },
} as const

const positions = computed(() =>
  topDownNodePositions(
    props.blueprint.blocks.map((block) => block.id),
    props.blueprint.edges,
    {
      horizontalGap: 360,
      verticalGap: 280,
      paddingX: 80,
      paddingY: 70,
    },
  ),
)

const accessByBlockId = computed(() => new Map(
  (props.blockAccess ?? []).map((access) => [access.block_id, access]),
))

const nodes = computed<Node[]>(() =>
  props.blueprint.blocks.map((block, index) => {
    const access = accessByBlockId.value.get(block.id)
    return {
      id: block.id,
      position: positions.value.get(block.id) ?? { x: 80, y: 70 + index * 280 },
      class: [
        'blueprint-block',
        `status-${block.status.toLowerCase()}`,
        access?.allowed === false ? 'access-locked' : '',
        props.selectedBlockId === block.id ? 'selected' : '',
      ].filter(Boolean).join(' '),
      draggable: access?.allowed !== false,
      data: {
        block,
        access,
        statusIcon: blockStatusPresentation[block.status].icon,
        statusLabel: blockStatusPresentation[block.status].label,
      },
    }
  }),
)

const edges = computed<Edge[]>(() =>
  props.blueprint.edges.map((edge, index) => ({
    id: `blueprint-${index}-${edge.source}-${edge.target}`,
    source: edge.source,
    target: edge.target,
    animated: true,
    markerEnd: MarkerType.ArrowClosed,
    label:
      edge.kind === 'conditional'
        ? edge.is_default ? '默认' : '条件'
        : edge.kind === 'parallel' ? '并行' : undefined,
    class: `blueprint-edge ${edge.kind}`,
  })),
)

function blockFromEvent(event: NodeMouseEvent): BlueprintBlock | null {
  const value = event.node.data.block
  return value && typeof value === 'object' ? value as BlueprintBlock : null
}

function selectBlock(event: NodeMouseEvent): void {
  const block = blockFromEvent(event)
  if (block) emit('select', block)
}

function enterBlock(event: NodeMouseEvent): void {
  const block = blockFromEvent(event)
  const access = block ? accessByBlockId.value.get(block.id) : null
  if (block && access?.allowed !== false) emit('enter', block)
}
</script>

<template>
  <div class="blueprint-dag-shell" data-testid="blueprint-dag">
    <VueFlow
      :nodes="nodes"
      :edges="edges"
      :fit-view-on-init="true"
      :nodes-connectable="false"
      :delete-key-code="null"
      @node-click="selectBlock"
      @node-double-click="enterBlock"
    >
      <template #node-default="{ data }">
        <article class="blueprint-block-card">
          <div>
            <strong>{{ data.block.display_name }}</strong>
            <span class="block-card-icons">
              <span
                v-if="data.access?.allowed === false"
                class="block-access-lock"
                role="img"
                :aria-label="data.access.reason"
                :title="data.access.reason"
              >🔒</span>
              <span
                class="block-status-icon"
                :class="`status-${data.block.status.toLowerCase()}`"
                role="img"
                :aria-label="data.statusLabel"
                :title="data.statusLabel"
              >
                {{ data.statusIcon }}
              </span>
            </span>
          </div>
          <p>{{ data.block.goal }}</p>
          <small>
            输入 {{ data.block.required_inputs.length }} ·
            输出 {{ data.block.required_outputs.length }} ·
            {{ data.block.child_graph_revision ? `子图 r${data.block.child_graph_revision}` : '待细化' }}
          </small>
          <small v-if="data.access?.allowed === false" class="block-access-reason">
            {{ data.access.reason }}
          </small>
          <small v-else>双击进入原子能力子图</small>
        </article>
      </template>
    </VueFlow>
  </div>
</template>

<style scoped>
.blueprint-dag-shell {
  width: 100%;
  min-height: 620px;
  height: 100%;
}

.blueprint-block-card {
  width: 240px;
  border: 1px solid #cbd5e1;
  border-radius: 14px;
  background: #fff;
  padding: 14px;
  box-shadow: 0 8px 24px rgb(15 23 42 / 8%);
}

.blueprint-block-card > div {
  display: flex;
  justify-content: space-between;
  gap: 12px;
}

.block-card-icons {
  display: flex;
  gap: 5px;
}

.block-access-lock {
  display: grid;
  width: 22px;
  height: 22px;
  place-items: center;
  font-size: 12px;
  background: #f1f5f9;
  border: 1px solid #cbd5e1;
  border-radius: 50%;
}

.blueprint-block-card small {
  display: block;
  color: #64748b;
  font-size: 11px;
}

.block-status-icon {
  display: grid;
  flex: 0 0 22px;
  width: 22px;
  height: 22px;
  place-items: center;
  color: #64748b;
  font-size: 14px;
  font-weight: 800;
  background: #f8fafc;
  border: 1px solid #cbd5e1;
  border-radius: 50%;
}

.block-status-icon.status-draft {
  color: #b45309;
  background: #fffbeb;
  border-color: #fcd34d;
}

.block-status-icon.status-confirmed {
  color: #15803d;
  background: #f0fdf4;
  border-color: #86efac;
}

.block-status-icon.status-affected {
  color: #b91c1c;
  background: #fef2f2;
  border-color: #fca5a5;
}

.blueprint-block-card p {
  margin: 8px 0;
  color: #334155;
  font-size: 13px;
}

:deep(.blueprint-block.selected .blueprint-block-card) {
  border-color: #2563eb;
  box-shadow: 0 0 0 3px rgb(37 99 235 / 14%);
}

:deep(.status-confirmed .blueprint-block-card) { border-color: #16a34a; }
:deep(.status-affected .blueprint-block-card) { border-color: #dc2626; }
:deep(.status-draft .blueprint-block-card) { border-color: #d97706; }

:deep(.access-locked .blueprint-block-card) {
  opacity: 0.62;
  border-style: dashed;
  background: #f8fafc;
}

.block-access-reason {
  margin-top: 6px;
  color: #b45309 !important;
}

:deep(.vue-flow__edge-path) {
  stroke: #64748b;
  stroke-width: 2.25;
}

:deep(.vue-flow__edge-text) {
  fill: #334155;
  font-size: 12px;
  font-weight: 700;
}
</style>
