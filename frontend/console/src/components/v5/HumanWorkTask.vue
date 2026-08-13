<script setup lang="ts">
import { computed, ref } from 'vue'

import type { HumanTaskV5 } from '../../v5/contracts'

const props = defineProps<{ task: HumanTaskV5; busy?: boolean }>()
const emit = defineEmits<{ claim: []; submit: [output: Record<string, unknown>] }>()
const output = ref('{}')
const parseError = ref('')
const assistance = computed(() => {
  const value = props.task.request.assistance
  return value && typeof value === 'object' && !Array.isArray(value)
    ? value as Record<string, unknown>
    : null
})
const suggestion = computed(() => {
  const value = assistance.value?.suggestion
  return value && typeof value === 'object' && !Array.isArray(value)
    ? value as Record<string, unknown>
    : null
})
const contractRef = computed(() => {
  const value = props.task.request.action_contract_ref
  return value && typeof value === 'object' && !Array.isArray(value)
    ? value as Record<string, unknown>
    : null
})
const acceptance = computed(() => Array.isArray(props.task.request.acceptance)
  ? props.task.request.acceptance.filter((item): item is Record<string, unknown> => Boolean(item) && typeof item === 'object' && !Array.isArray(item))
  : [])
const revisionHistory = computed(() => Array.isArray(props.task.request.revision_history)
  ? props.task.request.revision_history.filter((item): item is Record<string, unknown> => Boolean(item) && typeof item === 'object' && !Array.isArray(item))
  : [])

function adoptSuggestion(): void {
  if (suggestion.value) output.value = JSON.stringify(suggestion.value, null, 2)
}

function submit(): void {
  try {
    const value = JSON.parse(output.value) as unknown
    if (!value || Array.isArray(value) || typeof value !== 'object') throw new Error('输出必须是 JSON 对象')
    parseError.value = ''
    emit('submit', value as Record<string, unknown>)
  } catch (cause) {
    parseError.value = cause instanceof Error ? cause.message : 'JSON 无效'
  }
}
</script>

<template>
  <article class="v5-task" data-task-kind="ACTION_WORK">
    <header><span>ACTION WORK</span><strong>{{ task.action_id }}</strong><small>{{ task.status }}</small></header>
    <p>{{ task.request.instructions ?? task.request.objective }}</p>
    <dl class="task-contract">
      <div><dt>Action Contract</dt><dd v-if="contractRef">{{ contractRef.id }} · v{{ contractRef.version }} · {{ String(contractRef.content_sha256).slice(0, 12) }}</dd><dd v-else>Snapshot locked</dd></div>
      <div><dt>SLA</dt><dd>{{ task.request.sla_seconds ?? '—' }} 秒 · {{ task.deadline_at ? new Date(task.deadline_at).toLocaleString() : '无截止时间' }}</dd></div>
      <div><dt>角色 / 分配</dt><dd>{{ Array.isArray(task.request.eligible_roles) ? task.request.eligible_roles.join(', ') : '—' }} · {{ task.request.assignment_policy ?? '—' }}</dd></div>
    </dl>
    <section class="acceptance">
      <strong>验收与证据要求</strong>
      <ul><li v-for="criterion in acceptance" :key="String(criterion.id)">{{ criterion.description }} · {{ (criterion.validator_ref as Record<string, unknown> | undefined)?.id }}</li></ul>
      <p v-if="!acceptance.length">按 Snapshot 锁定的标准输出 Schema 验证。</p>
    </section>
    <section v-if="assistance" class="assistance" data-assisted-suggestion>
      <header><strong>辅助建议 · {{ assistance.status }}</strong><span>最终责任：人工</span></header>
      <p>该建议不完成 Action，也不会直接改变业务结果。请人工审查、编辑并提交。</p>
      <pre v-if="suggestion">{{ JSON.stringify(suggestion, null, 2) }}</pre>
      <button v-if="suggestion" type="button" :disabled="busy" @click="adoptSuggestion">采用到编辑器</button>
    </section>
    <pre>{{ JSON.stringify(task.request, null, 2) }}</pre>
    <section v-if="revisionHistory.length" class="revision-history">
      <strong>返工历史</strong>
      <ol><li v-for="item in revisionHistory" :key="String(item.submission_id)">第 {{ item.round }} 轮 · {{ item.submitted_at }}<pre>{{ JSON.stringify(item.validation_errors, null, 2) }}</pre></li></ol>
    </section>
    <ul v-if="task.validation_errors?.length" class="validation-errors"><li v-for="(error, index) in task.validation_errors" :key="index">{{ JSON.stringify(error) }}</li></ul>
    <button v-if="task.status === 'AVAILABLE'" :disabled="busy" @click="$emit('claim')">领取 Action</button>
    <div v-else-if="task.status === 'CLAIMED' || task.status === 'NEEDS_REVISION'"><textarea v-model="output" rows="8" aria-label="Action standard output JSON" /><p v-if="parseError">{{ parseError }}</p><button :disabled="busy" @click="submit">提交标准输出</button></div>
  </article>
</template>

<style scoped>
.v5-task{display:grid;gap:10px}.v5-task>header{display:flex;gap:10px;align-items:center}.v5-task>header span{color:#1768c5;font-size:9px;font-weight:700}.v5-task>header small{margin-left:auto}.v5-task p,.v5-task li{font-size:11px;color:var(--muted)}.v5-task pre,.v5-task textarea{width:100%;padding:10px;border:1px solid var(--line);border-radius:8px;background:#fff;font-size:10px}.v5-task button{justify-self:end;padding:8px 12px;border:0;border-radius:8px;background:#1768c5;color:#fff}.task-contract{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}.task-contract div,.acceptance,.revision-history{padding:10px;border:1px solid var(--line);border-radius:8px;background:#fff}.task-contract dt{color:var(--faint);font-size:9px;text-transform:uppercase}.task-contract dd{margin:4px 0 0;font-size:10px;overflow-wrap:anywhere}.acceptance ul,.revision-history ol{margin:7px 0 0;padding-left:18px}.revision-history pre{margin-top:5px}.validation-errors{padding:10px 24px;border-radius:8px;background:#fff0ee}.assistance{display:grid;gap:8px;padding:12px;border:1px solid #b8d7f5;border-radius:9px;background:#f1f8ff}.assistance header{display:flex;justify-content:space-between}.assistance header span{color:#8a5a18;font-size:10px}.assistance pre{background:#fff}.assistance button{background:#326f9e}@media(max-width:760px){.task-contract{grid-template-columns:1fr}}
</style>
