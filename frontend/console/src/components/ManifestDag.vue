<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  VueFlow,
  type Connection,
  type Edge,
  type Node,
  type NodeMouseEvent,
} from '@vue-flow/core'
import '@vue-flow/core/dist/style.css'
import '@vue-flow/core/dist/theme-default.css'

import type {
  CapabilityManifest,
  GraphCommand,
  GraphLayout,
  SolutionManifest,
} from '../types'
import { capabilityBusinessName } from '../capability-presentation'
import { topDownNodePositions } from '../dag-layout'
import { nodeEditability } from '../node-editability'

const props = defineProps<{
  manifest: SolutionManifest
  candidate?: SolutionManifest | null
  layout?: GraphLayout
  capabilities?: CapabilityManifest[]
  executionNodeIds?: string[]
}>()
const emit = defineEmits<{
  commands: [commands: GraphCommand[]]
  layout: [layout: GraphLayout]
  selection: [nodeIds: string[]]
  capability: [capabilityId: string, version: string]
  deleteRequest: [nodeIds: string[]]
}>()

const nodes = ref<Node[]>([])
const edges = ref<Edge[]>([])
const commands = ref<GraphCommand[]>([])
const selectedNodeIds = ref<string[]>([])
let restoringSmartDeletion = false

function nodeClass(nodeId: string, baseClass: string): string {
  return `${baseClass}${selectedNodeIds.value.includes(nodeId) ? ' selected-context' : ''}${
    props.executionNodeIds?.includes(nodeId) ? ' executed-context' : ''
  }`
}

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
  const layoutEdges = props.candidate
    ? [...visibleManifest.edges, ...props.manifest.edges]
    : visibleManifest.edges
  const automaticPositions = topDownNodePositions(
    visibleNodes.map((node) => node.id),
    layoutEdges,
  )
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
    const capability = props.capabilities?.find(
      (item) =>
        item.id === node.capability.id && item.version === node.capability.version,
    )
    const isAgent =
      capability?.kind === 'agent' || node.capability.id === 'control.dynamic-agent'
    const executed = props.executionNodeIds?.includes(node.id) ?? false
    const editability = nodeEditability(
      node,
      visibleManifest,
      props.capabilities ?? [],
    )
    nextNodes.push({
      id: node.id,
      position:
        positions.get(node.id) ??
        automaticPositions.get(node.id) ?? {
          x: 48,
          y: 56 + index * 190,
        },
      data: {
        label: node.id,
        businessName: capabilityBusinessName(node.capability.id),
        capabilityId: node.capability.id,
        capabilityVersion: node.capability.version,
        capability: `${node.capability.id}@${node.capability.version}`,
        isAgent,
        executed,
        canConfigure: editability.canConfigure,
        canEditStructure: editability.canEditStructure,
        canDeleteDirectly: editability.canDeleteDirectly,
        change,
        baseClass: `diff-${change}${isAgent ? ' agent-kind' : ''}`,
      },
      class: nodeClass(node.id, `diff-${change}${isAgent ? ' agent-kind' : ''}`),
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
  () => [props.manifest, props.candidate, props.layout, props.capabilities, props.executionNodeIds],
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
  const nodeIds = deleted.map((node) => node.id)
  if (!nodeIds.length) return
  restoringSmartDeletion = true
  selectedNodeIds.value = nodeIds
  emit('selection', nodeIds)
  emit('deleteRequest', nodeIds)
  void nextTick(() => {
    rebuild()
    restoringSmartDeletion = false
  })
}

function onDeleteKey(event: KeyboardEvent): void {
  if (!['Delete', 'Backspace'].includes(event.key) || !selectedNodeIds.value.length) {
    return
  }
  const target = event.target
  if (
    target instanceof HTMLInputElement ||
    target instanceof HTMLTextAreaElement ||
    (target instanceof HTMLElement && target.isContentEditable)
  ) {
    return
  }
  event.preventDefault()
  emit('deleteRequest', [...selectedNodeIds.value])
}

onMounted(() => window.addEventListener('keydown', onDeleteKey))
onBeforeUnmount(() => window.removeEventListener('keydown', onDeleteKey))

function onEdgesDelete(deleted: Edge[]): void {
  if (restoringSmartDeletion) return
  for (const edge of deleted) {
    queue({
      command: 'disconnect_nodes',
      source: edge.source,
      target: edge.target,
    })
  }
}

function onNodeClick(payload: NodeMouseEvent): void {
  const { node, event } = payload
  const additive = event.shiftKey || event.ctrlKey || event.metaKey
  if (additive) {
    selectedNodeIds.value = selectedNodeIds.value.includes(node.id)
      ? selectedNodeIds.value.filter((item) => item !== node.id)
      : [...selectedNodeIds.value, node.id]
  } else {
    selectedNodeIds.value = [node.id]
  }
  for (const item of nodes.value) {
    item.class = nodeClass(item.id, String(item.data.baseClass ?? ''))
  }
  emit('selection', [...selectedNodeIds.value])
  const capabilityId = node.data.capabilityId
  const capabilityVersion = node.data.capabilityVersion
  if (typeof capabilityId === 'string' && typeof capabilityVersion === 'string') {
    emit('capability', capabilityId, capabilityVersion)
  }
}

function clearSelection(): void {
  selectedNodeIds.value = []
  for (const node of nodes.value) {
    node.class = nodeClass(node.id, String(node.data.baseClass ?? ''))
  }
  emit('selection', [])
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
      businessName: capabilityBusinessName(capability.id),
      capabilityId: capability.id,
      capabilityVersion: capability.version,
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
      timeout_seconds: capability.execution_profile?.hard_timeout_seconds ?? 120,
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
      :delete-key-code="null"
      @connect="onConnect"
      @nodes-delete="onNodesDelete"
      @edges-delete="onEdgesDelete"
      @node-drag-stop="emitLayout"
      @node-click="onNodeClick($event)"
      @pane-click="clearSelection"
    >
      <template #node-default="{ data }">
        <div class="agent-node">
          <div class="node-title">
            <strong>{{ data.businessName }}</strong>
            <div class="node-title-badges">
              <span v-if="data.executed" class="execution-badge">✓ 已命中</span>
              <span v-if="data.isAgent" class="agent-badge">Agent</span>
            </div>
          </div>
          <span>{{ data.capability }}</span>
          <small>{{ data.label }}</small>
          <div class="node-permissions">
            <span v-if="data.canConfigure" class="permission-badge configurable">
              配置可改
            </span>
            <span v-if="data.canEditStructure" class="permission-badge structural">
              结构可改
            </span>
            <span v-if="!data.canDeleteDirectly" class="permission-badge locked">
              不可直接删除
            </span>
          </div>
          <small v-if="data.change !== 'unchanged'">{{ data.change }}</small>
        </div>
      </template>
    </VueFlow>
  </div>
</template>
