<script setup lang="ts">
import { Handle, Position } from '@vue-flow/core'
import { Bot, CheckCircle2, CircleStop, GitBranch, Play, ShieldCheck, UserRound } from 'lucide-vue-next'
import { computed } from 'vue'

import type { WorkflowNodeData } from '../../adapters/workflow-graph'

const props = defineProps<{ data: WorkflowNodeData }>()
const icon = computed(() => {
  const icons = { start: Play, end: CircleStop, router: GitBranch, validator: ShieldCheck, human_task: UserRound, join: CheckCircle2 }
  return icons[props.data.node.kind as keyof typeof icons] ?? Bot
})
</script>

<template>
  <div class="ir-workflow-node" :class="`kind-${data.node.kind}`">
    <Handle v-if="data.node.kind !== 'start'" type="target" :position="Position.Left" />
    <span class="node-icon" :class="data.node.kind"><component :is="icon" :size="17" /></span>
    <span class="node-copy"><strong>{{ data.title }}</strong><small>{{ data.subtitle }}</small></span>
    <Handle v-if="data.node.kind !== 'end'" type="source" :position="Position.Right" />
  </div>
</template>
