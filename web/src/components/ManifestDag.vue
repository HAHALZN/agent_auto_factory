<script setup lang="ts">
import { VueFlow, type Edge, type Node } from '@vue-flow/core'
import '@vue-flow/core/dist/style.css'
import '@vue-flow/core/dist/theme-default.css'

import type { SolutionManifest } from '../types'

const props = defineProps<{ manifest: SolutionManifest }>()
const emit = defineEmits<{ timeout: [index: number, value: number] }>()

const nodes: Node[] = props.manifest.nodes.map((node, index) => ({
  id: node.id,
  position: { x: 60 + (index % 3) * 260, y: 50 + Math.floor(index / 3) * 170 },
  data: { label: `${node.id}\n${node.capability.id}@${node.capability.version}` },
}))
const edges: Edge[] = props.manifest.edges.map((edge, index) => ({
  id: `e-${index}`,
  source: edge.source,
  target: edge.target,
  animated: true,
}))
</script>

<template>
  <div class="dag-shell" data-testid="manifest-dag">
    <VueFlow :nodes="nodes" :edges="edges" :fit-view-on-init="true" :nodes-draggable="false">
    </VueFlow>
  </div>
  <div class="node-controls">
    <label v-for="(node, index) in manifest.nodes" :key="node.id">
      <span>{{ node.id }}</span>
      <input
        :value="node.timeout_seconds"
        type="number"
        min="1"
        max="3600"
        @change="emit('timeout', index, Number(($event.target as HTMLInputElement).value))"
      />
      秒
    </label>
  </div>
</template>
