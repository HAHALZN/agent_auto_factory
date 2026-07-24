<script setup lang="ts">
import { nextTick, ref, watch } from 'vue'
import {
  VueFlow,
  type Connection,
  type Edge,
  type Node,
} from '@vue-flow/core'
import '@vue-flow/core/dist/style.css'
import '@vue-flow/core/dist/theme-default.css'

import type {
  CapabilityManifest,
  GraphCommand,
  GraphLayout,
  SolutionManifest,
} from '../types'

const props = defineProps<{
  manifest: SolutionManifest
  candidate?: SolutionManifest | null
  layout?: GraphLayout
}>()
const emit = defineEmits<{
  commands: [commands: GraphCommand[]]
  layout: [layout: GraphLayout]
  selection: [nodeIds: string[]]
  timeout: [index: number, value: number]
}>()

const nodes = ref<Node[]>([])
const edges = ref<Edge[]>([])
const commands = ref<GraphCommand[]>([])

function rebuild(): void {
  const positions = new Map(
    (props.layout?.nodes ?? []).map((item) => [item.node_id, { x: item.x, y: item.y }]),
  )
  const nextNodes: Node[] = []
  const visibleManifest = props.candidate ?? props.manifest
  const baselineNodes = new Map(props.manifest.nodes.map((node) => [node.id, node]))
  const candidateNodes = new Map(visibleManifest.nodes.map((node) => [node.id, node]))
  const visibleNodes = [...visibleManifest.nodes]
  if (props.candidate) {
    visibleNodes.push(
      ...props.manifest.nodes.filter((node) => !candidateNodes.has(node.id)),
    )
  }
  visibleNodes.forEach((node, index) => {
    const baseline = baselineNodes.get(node.id)
    const candidate = candidateNodes.get(node.id)
    const change = !baseline
      ? 'added'
      : !candidate
        ? 'removed'
        : JSON.stringify(baseline) !== JSON.stringify(candidate)
          ? 'modified'
          : 'unchanged'
    nextNodes.push({
      id: node.id,
      position: positions.get(node.id) ?? {
        x: 60 + (index % 3) * 260,
        y: 50 + Math.floor(index / 3) * 170,
      },
      data: {
        label: node.id,
        capability: `${node.capability.id}@${node.capability.version}`,
        change,
      },
      class: `diff-${change}`,
    })
  })
  nodes.value = nextNodes
  const nextEdges: Edge[] = []
  visibleManifest.edges.forEach((edge, index) => {
    const existed = props.manifest.edges.some(
      (item) => item.source === edge.source && item.target === edge.target,
    )
    nextEdges.push({
      id: `e-${index}-${edge.source}-${edge.target}`,
      source: edge.source,
      target: edge.target,
      animated: true,
      label: edge.condition ? String(edge.condition.operator ?? '条件') : undefined,
      class: props.candidate && !existed ? 'diff-added' : 'diff-unchanged',
    })
  })
  if (props.candidate) {
    for (const edge of props.manifest.edges) {
      const remains = visibleManifest.edges.some(
        (item) => item.source === edge.source && item.target === edge.target,
      )
      if (!remains) {
        nextEdges.push({
          id: `removed-${edge.source}-${edge.target}`,
          source: edge.source,
          target: edge.target,
          label: '待删除',
          class: 'diff-removed',
        })
      }
    }
  }
  edges.value = nextEdges
  commands.value = []
}

watch(
  () => [props.manifest, props.candidate, props.layout],
  rebuild,
  { deep: true, immediate: true },
)

function queue(command: GraphCommand): void {
  commands.value.push(command)
  emit('commands', [...commands.value])
}

function onConnect(connection: Connection): void {
  if (!connection.source || !connection.target) return
  if (edges.value.some((edge) => edge.source === connection.source && edge.target === connection.target)) {
    return
  }
  edges.value.push({
    id: `pending-${crypto.randomUUID()}`,
    source: connection.source,
    target: connection.target,
    animated: true,
  })
  queue({
    command: 'connect_nodes',
    edge: {
      source: connection.source,
      target: connection.target,
      source_port: 'output',
      target_port: 'input',
      condition: null,
    },
  })
}

function onNodesDelete(deleted: Node[]): void {
  for (const node of deleted) {
    queue({ command: 'remove_node', node_id: node.id })
  }
}

function onEdgesDelete(deleted: Edge[]): void {
  for (const edge of deleted) {
    queue({
      command: 'disconnect_nodes',
      source: edge.source,
      target: edge.target,
    })
  }
}

function emitLayout(): void {
  const layoutNodes: GraphLayout['nodes'] = []
  for (const node of nodes.value) {
    layoutNodes.push({
      node_id: node.id,
      x: node.position.x,
      y: node.position.y,
    })
  }
  emit('layout', { nodes: layoutNodes })
}

function onDrop(event: DragEvent): void {
  event.preventDefault()
  const raw = event.dataTransfer?.getData('application/agent-capability')
  if (!raw) return
  const capability = JSON.parse(raw) as CapabilityManifest
  const base = capability.id.replace(/[^a-zA-Z0-9_-]/g, '_').toLowerCase()
  let nodeId = base
  let suffix = 2
  while (nodes.value.some((node) => node.id === nodeId)) {
    nodeId = `${base}_${suffix}`
    suffix += 1
  }
  const position = { x: Math.max(event.offsetX - 100, 0), y: Math.max(event.offsetY - 40, 0) }
  nodes.value.push({
    id: nodeId,
    position,
    data: {
      label: nodeId,
      capability: `${capability.id}@${capability.version}`,
    },
  })
  queue({
    command: 'add_node',
    node: {
      id: nodeId,
      capability: {
        id: capability.id,
        version: capability.version,
        content_sha256: capability.content_sha256,
      },
      config: {},
      input_mapping: {},
      output_mapping: {},
      timeout_seconds: 120,
      retry: {
        max_attempts: 1,
        initial_backoff_seconds: 1,
        max_backoff_seconds: 30,
        strategy: 'exponential',
      },
      approval: {
        required: false,
        role: 'Reviewer',
        expires_after_seconds: null,
      },
      allowed_capabilities: null,
    },
  })
  void nextTick(emitLayout)
}
</script>

<template>
  <div
    class="dag-shell"
    data-testid="manifest-dag"
    @drop="onDrop"
    @dragover.prevent
  >
    <VueFlow
      v-model:nodes="nodes"
      v-model:edges="edges"
      :fit-view-on-init="true"
      :delete-key-code="'Delete'"
      @connect="onConnect"
      @nodes-delete="onNodesDelete"
      @edges-delete="onEdgesDelete"
      @node-drag-stop="emitLayout"
      @node-click="emit('selection', [$event.node.id])"
      @pane-click="emit('selection', [])"
    >
      <template #node-default="{ data }">
        <div class="agent-node">
          <strong>{{ data.label }}</strong>
          <span>{{ data.capability }}</span>
          <small v-if="data.change !== 'unchanged'">{{ data.change }}</small>
        </div>
      </template>
    </VueFlow>
  </div>
  <div class="node-controls">
    <label v-for="(node, index) in manifest.nodes" :key="node.id">
      <span>{{ node.id }} 超时</span>
      <input
        :value="node.timeout_seconds"
        type="number"
        min="1"
        max="3600"
        @change="emit('timeout', index, Number(($event.target as HTMLInputElement).value))"
      />
    </label>
  </div>
</template>
