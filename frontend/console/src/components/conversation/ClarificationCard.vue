<script setup lang="ts">
import { ArrowRight, CircleHelp } from 'lucide-vue-next'
import { computed, ref } from 'vue'

import { decisionFieldKey, fieldLabel } from '../../adapters/field-display'
import type { PendingDecisionV2 } from '../../types'

const props = defineProps<{ decision: PendingDecisionV2; busy: boolean }>()
const emit = defineEmits<{ answer: [value: unknown] }>()
const customAnswer = ref('')

function displayValue(value: unknown): string {
  return typeof value === 'string' ? value : JSON.stringify(value)
}

const options = computed(() => {
  if (props.decision.suggested_options?.length) return props.decision.suggested_options
  return props.decision.suggested_answers.map((value) => {
    const key = decisionFieldKey(value)
    const label = key ? fieldLabel(key) : displayValue(value)
    return {
      value,
      label,
      description: '',
      technical_value: key && label !== key ? key : null,
    }
  })
})

const placeholder = computed(() =>
  props.decision.input_placeholder
  || (props.decision.example !== undefined && props.decision.example !== null
    ? `例如：${displayValue(props.decision.example)}`
    : '自行补充答案'),
)

function submitCustom(): void {
  if (!customAnswer.value.trim()) return
  emit('answer', customAnswer.value.trim())
  customAnswer.value = ''
}
</script>

<template>
  <article class="clarification-card" data-testid="clarification-card">
    <header><CircleHelp :size="18" /><span><small>需要一项关键确认</small><strong>{{ decision.question }}</strong></span></header>
    <p v-if="decision.description" class="clarification-description">{{ decision.description }}</p>
    <p v-if="decision.example !== undefined && decision.example !== null" class="clarification-example">
      示例：<code>{{ displayValue(decision.example) }}</code>
    </p>
    <div class="clarification-options">
      <button v-for="option in options" :key="displayValue(option.value)" type="button" :disabled="busy" @click="emit('answer', option.value)">
        <span class="clarification-option-copy">
          <strong>{{ option.label }}</strong>
          <small v-if="option.description">{{ option.description }}</small>
          <code v-if="option.technical_value">字段：{{ option.technical_value }}</code>
        </span>
        <ArrowRight :size="14" />
      </button>
    </div>
    <form class="clarification-custom" @submit.prevent="submitCustom">
      <input v-model="customAnswer" :placeholder="placeholder" />
      <button type="submit" :disabled="busy || !customAnswer.trim()">确认</button>
    </form>
  </article>
</template>
