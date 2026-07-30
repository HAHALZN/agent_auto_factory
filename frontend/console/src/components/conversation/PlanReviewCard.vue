<script setup lang="ts">
import { Check, ChevronRight, CircleAlert, WandSparkles } from 'lucide-vue-next'
import { computed, ref } from 'vue'

import { toPlanCard } from '../../adapters/plan-view'
import type { AgentPlanReviewV2, AgentSolutionV2 } from '../../types'

const props = defineProps<{
  review: AgentPlanReviewV2
  status: AgentSolutionV2['status']
  busy: boolean
}>()
defineEmits<{ confirm: [] }>()
const expanded = ref(true)
const card = computed(() => toPlanCard(props.review))
</script>

<template>
  <article class="agent-plan-card real-plan-card">
    <div class="plan-card-header">
      <span class="plan-icon"><WandSparkles :size="19" /></span>
      <div><h2>{{ card.title }}</h2><p>{{ card.summary }}</p></div>
      <span :class="['ready-badge', { blocked: !card.confirmable }]">
        <Check v-if="card.confirmable" :size="13" /><CircleAlert v-else :size="13" /> {{ card.stateLabel }}
      </span>
    </div>
    <button class="plan-expand" type="button" @click="expanded = !expanded">
      {{ expanded ? '收起计划' : `查看 ${card.steps.length} 个步骤` }} <ChevronRight :size="14" :class="{ expanded }" />
    </button>
    <ol v-if="expanded" class="real-plan-steps">
      <li v-for="step in card.steps" :key="step.id">
        <span>{{ step.order }}</span>
        <div><header><strong>{{ step.title }}</strong><small>{{ step.stateLabel }}</small></header><p>{{ step.description }}</p><code v-if="step.capability">{{ step.capability }}</code><small>输入：{{ step.inputs.join('、') || '无' }} · 输出：{{ step.outputs.join('、') || '无' }}</small><em v-if="step.blockingReason">{{ step.blockingReason }}</em></div>
      </li>
    </ol>
    <div v-if="card.validations.length || card.risks.length" class="plan-evidence">
      <span v-for="item in card.validations" :key="item">✓ {{ item }}</span>
      <span v-for="item in card.risks" :key="item" class="risk">! {{ item }}</span>
    </div>
    <div class="plan-actions">
      <span v-if="card.question" class="plan-question">{{ card.question }}</span>
      <button v-if="card.confirmable && status === 'READY'" data-testid="confirm-plan" class="primary-button" type="button" :disabled="busy" @click="$emit('confirm')">确认创建</button>
      <span v-else-if="status === 'CONFIRMED'" class="plan-confirmed"><Check :size="14" /> 已确认</span>
    </div>
  </article>
</template>
