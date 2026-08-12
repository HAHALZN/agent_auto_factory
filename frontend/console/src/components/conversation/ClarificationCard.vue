<script setup lang="ts">
import { Check, CircleHelp, Sparkles } from 'lucide-vue-next'
import { computed, ref } from 'vue'

import type { DecisionBundleV4 } from '../../types'

const props = defineProps<{ bundle: DecisionBundleV4; busy: boolean }>()
const emit = defineEmits<{ submit: [answers: { question_id: string; value: unknown }[]] }>()
const selected = ref<Record<string, unknown[]>>(
  Object.fromEntries(props.bundle.questions.map((question) => [
    question.id,
    question.options
      .filter((option) => option.recommended)
      .slice(0, question.max_selections)
      .map((option) => option.value),
  ])),
)
const customOpen = ref<Record<string, boolean>>({})
const custom = ref<Record<string, string>>({})

const hasRecommended = computed(() => props.bundle.questions.some((question) => question.options.some((option) => option.recommended)))

function values(questionId: string): unknown[] { return selected.value[questionId] ?? [] }
function toggle(questionId: string, value: unknown, multiple: boolean): void {
  const existing = values(questionId)
  selected.value = { ...selected.value, [questionId]: multiple ? (existing.includes(value) ? existing.filter((item) => item !== value) : [...existing, value]) : [value] }
}
function chooseRecommended(): void {
  selected.value = Object.fromEntries(props.bundle.questions.map((question) => [question.id, question.options.filter((option) => option.recommended).slice(0, question.max_selections).map((option) => option.value)]))
}
function submit(): void {
  const answers = props.bundle.questions.map((question) => {
    const extra = customOpen.value[question.id] && custom.value[question.id]?.trim() ? [custom.value[question.id].trim()] : []
    const value = [...values(question.id), ...extra]
    return { question_id: question.id, value: question.control === 'multi_select' ? value : value[0] }
  })
  if (answers.some((answer) => answer.value === undefined || (Array.isArray(answer.value) && !answer.value.length))) return
  emit('submit', answers)
}
</script>

<template>
  <article class="clarification-card" data-testid="clarification-card">
    <header><CircleHelp :size="18" /><span><small>选择偏好（本批 {{ bundle.questions.length }} 项）</small><strong>请集中确认配置</strong></span></header>
    <button v-if="hasRecommended" type="button" class="recommend-all" :disabled="busy" @click="chooseRecommended"><Sparkles :size="14" />采用全部推荐配置</button>
    <section v-for="question in bundle.questions" :key="question.id" class="bundle-question">
      <strong>{{ question.label }}</strong><p v-if="question.description">{{ question.description }}</p>
      <div class="clarification-options">
        <button v-for="option in question.options" :key="option.id" type="button" :class="{ selected: values(question.id).includes(option.value) }" :disabled="busy" @click="toggle(question.id, option.value, question.control === 'multi_select')">
          <span class="clarification-option-copy"><strong>{{ option.label }} <em v-if="option.recommended">推荐</em></strong><small v-if="option.description">{{ option.description }}</small></span><Check v-if="values(question.id).includes(option.value)" :size="14" />
        </button>
      </div>
      <button v-if="question.allow_custom && !customOpen[question.id]" type="button" class="other-button" @click="customOpen = { ...customOpen, [question.id]: true }">其他…</button>
      <input v-if="customOpen[question.id]" v-model="custom[question.id]" class="custom-inline" placeholder="补充自定义值" />
    </section>
    <details v-if="bundle.assumed.length" class="assumed-decisions"><summary>系统已采用（{{ bundle.assumed.length }}）</summary><p v-for="item in bundle.assumed" :key="item.fact_key"><strong>{{ item.fact_key }}</strong>：{{ item.value }} · {{ item.reason }}</p></details>
    <button class="primary-button full" type="button" :disabled="busy" @click="submit">确认选择</button>
  </article>
</template>

<style scoped>
.bundle-question{display:grid;gap:6px;margin-top:14px}.bundle-question>p{margin:0;color:var(--muted);font-size:11px}.selected{border-color:var(--blue)!important;background:#f0f7ff!important}.clarification-option-copy em{color:var(--blue);font-size:10px;font-style:normal}.recommend-all,.other-button{width:max-content;color:var(--blue);font-size:11px}.recommend-all{display:flex;gap:5px;align-items:center;margin:10px 0 0 28px}.custom-inline{padding:8px;border:1px solid var(--line);border-radius:8px}.assumed-decisions{margin:14px 0;color:var(--muted);font-size:11px}.assumed-decisions p{margin:6px 0}.primary-button{margin-top:8px}
</style>
