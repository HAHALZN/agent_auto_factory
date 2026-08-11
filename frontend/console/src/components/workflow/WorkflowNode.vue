<script setup lang="ts">
import { Handle, Position } from '@vue-flow/core'
import { Bot, CheckCircle2, CircleStop, GitBranch, Layers3, Play, ShieldCheck, UserRound } from 'lucide-vue-next'
import { computed } from 'vue'

import type { RuntimeWorkflowNodeData } from '../../adapters/runtime-workflow-graph'

const props = defineProps<{ data: RuntimeWorkflowNodeData }>()
const icon = computed(() => {
  const icons = { start: Play, START: Play, end: CircleStop, END: CircleStop, router: GitBranch, ROUTER: GitBranch, validator: ShieldCheck, human_task: UserRound, HUMAN_GATE: UserRound, join: CheckCircle2, JOIN: CheckCircle2, business_stage: Layers3, BUSINESS_STAGE: Layers3 }
  return icons[props.data.node.kind as keyof typeof icons] ?? Bot
})
</script>

<template>
  <div class="ir-workflow-node" :class="[`kind-${data.node.kind}`, data.runtime ? `runtime-${data.runtime.status.toLowerCase()}` : '']">
    <Handle v-if="!['start', 'START'].includes(data.node.kind)" type="target" :position="Position.Left" />
    <span class="node-icon" :class="data.node.kind"><component :is="icon" :size="17" /></span>
    <span class="node-copy"><strong>{{ data.title }}</strong><small>{{ data.subtitle }}</small><em v-if="['business_stage', 'BUSINESS_STAGE'].includes(data.node.kind)">自动优先 · 人工兜底</em></span>
    <span v-if="data.node.metadata.candidate_change" class="attempt-badge">{{ data.node.metadata.candidate_change }}</span>
    <span v-if="data.runtime?.attempt_count && data.runtime.attempt_count > 1" class="attempt-badge">×{{ data.runtime.attempt_count }}</span>
    <span v-if="data.runtime" class="runtime-label">{{ data.runtime.status }}</span>
    <Handle v-if="!['end', 'END'].includes(data.node.kind)" type="source" :position="Position.Right" />
  </div>
</template>
