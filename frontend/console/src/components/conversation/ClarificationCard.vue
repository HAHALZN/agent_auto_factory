<script setup lang="ts">
import { ArrowRight, CircleHelp } from 'lucide-vue-next'
import { ref } from 'vue'

import type { PendingDecisionV2 } from '../../types'

defineProps<{ decision: PendingDecisionV2; busy: boolean }>()
const emit = defineEmits<{ answer: [value: unknown] }>()
const customAnswer = ref('')

function displayValue(value: unknown): string {
  return typeof value === 'string' ? value : JSON.stringify(value)
}

function submitCustom(): void {
  if (!customAnswer.value.trim()) return
  emit('answer', customAnswer.value.trim())
  customAnswer.value = ''
}
</script>

<template>
  <article class="clarification-card" data-testid="clarification-card">
    <header><CircleHelp :size="18" /><span><small>需要一项关键确认</small><strong>{{ decision.question }}</strong></span></header>
    <div class="clarification-options">
      <button v-for="answer in decision.suggested_answers" :key="displayValue(answer)" type="button" :disabled="busy" @click="$emit('answer', answer)">
        {{ displayValue(answer) }} <ArrowRight :size="14" />
      </button>
    </div>
    <form class="clarification-custom" @submit.prevent="submitCustom">
      <input v-model="customAnswer" placeholder="自行补充答案" />
      <button type="submit" :disabled="busy || !customAnswer.trim()">确认</button>
    </form>
  </article>
</template>
