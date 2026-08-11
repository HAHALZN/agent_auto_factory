<script setup lang="ts">
import { storeToRefs } from 'pinia'
import { computed, onMounted, ref, watch } from 'vue'

import type { HumanTask, JsonObject } from '../types'
import { useHumanTasksStore } from '../stores/human-tasks'

const tasks = useHumanTasksStore()
const { available, mine, selected, busy, error } = storeToRefs(tasks)
const tab = ref<'available' | 'mine'>('available')
const output = ref<JsonObject>({})
const complexJson = ref('{}')
const formError = ref('')
const visibleTasks = computed(() => tab.value === 'available' ? available.value : mine.value)
const properties = computed<Record<string, JsonObject>>(() => {
  const raw = selected.value?.request.output_schema.properties
  return raw && typeof raw === 'object' && !Array.isArray(raw)
    ? raw as Record<string, JsonObject>
    : {}
})
const simpleFields = computed(() => Object.entries(properties.value).filter(([, schema]) =>
  ['string', 'number', 'integer', 'boolean'].includes(String(schema.type ?? 'string'))
  || Array.isArray(schema.enum),
))
const hasComplexFields = computed(() => Object.entries(properties.value).some(([, schema]) =>
  ['object', 'array'].includes(String(schema.type)),
))

onMounted(() => void tasks.load())
watch(selected, (task) => resetOutput(task))

function resetOutput(task: HumanTask | null): void {
  output.value = task?.submitted_output ? { ...task.submitted_output } : {}
  complexJson.value = JSON.stringify(output.value, null, 2)
  formError.value = ''
}

function choose(task: HumanTask): void {
  selected.value = task
}

function updateField(name: string, value: string | boolean, schema: JsonObject): void {
  const type = String(schema.type ?? 'string')
  output.value = {
    ...output.value,
    [name]: type === 'number' || type === 'integer' ? Number(value) : value,
  }
  complexJson.value = JSON.stringify(output.value, null, 2)
}

async function submit(): Promise<void> {
  if (!selected.value) return
  try {
    const parsed = hasComplexFields.value ? JSON.parse(complexJson.value) as unknown : output.value
    if (!parsed || Array.isArray(parsed) || typeof parsed !== 'object') throw new Error('输出必须是 JSON 对象')
    formError.value = ''
    await tasks.submit(selected.value, parsed as JsonObject)
  } catch (cause) {
    formError.value = cause instanceof Error ? cause.message : '输出格式无效'
  }
}
</script>

<template>
  <section class="human-tasks-page" data-page="human-tasks">
    <header><div><p>Human Task Center</p><h1>人工任务池</h1><span>Agent 只派发结构化任务，不指定具体执行者。</span></div><button @click="tasks.load">刷新</button></header>
    <div class="task-layout">
      <aside class="task-queue">
        <nav><button :class="{ active: tab === 'available' }" @click="tab = 'available'">待领取 {{ available.length }}</button><button :class="{ active: tab === 'mine' }" @click="tab = 'mine'">我的任务 {{ mine.length }}</button></nav>
        <p v-if="error" class="task-error">{{ error }}</p>
        <button v-for="task in visibleTasks" :key="task.id" class="task-card" :class="{ selected: selected?.id === task.id }" @click="choose(task)">
          <span>{{ task.status }}</span><strong>{{ task.request.objective }}</strong><small>{{ task.stage_id }} · {{ task.deadline_at ? new Date(task.deadline_at).toLocaleString() : '无截止时间' }}</small>
        </button>
        <p v-if="!busy && !visibleTasks.length" class="task-empty">当前没有任务</p>
      </aside>
      <main v-if="selected" class="task-detail">
        <header><div><small>{{ selected.stage_id }}</small><h2>{{ selected.request.objective }}</h2></div><span>{{ selected.status }}</span></header>
        <section><h3>任务说明</h3><p>{{ selected.request.instructions || selected.request.objective }}</p></section>
        <section><h3>输入参数</h3><pre>{{ JSON.stringify(selected.request.input, null, 2) }}</pre></section>
        <section v-if="Object.keys(selected.request.partial_result).length"><h3>自动化已有结果</h3><pre>{{ JSON.stringify(selected.request.partial_result, null, 2) }}</pre></section>
        <section><h3>输出 Contract 与验收要求</h3><pre>{{ JSON.stringify({ output_schema: selected.request.output_schema, acceptance_policy: selected.request.acceptance_policy }, null, 2) }}</pre></section>
        <button v-if="selected.status === 'OPEN'" class="primary-button" :disabled="busy" @click="tasks.claim(selected)">领取任务</button>
        <template v-if="selected.status === 'CLAIMED' || selected.status === 'NEEDS_REVISION'">
          <section class="result-form"><h3>提交结果</h3>
            <label v-for="[name, schema] in simpleFields" :key="name"><span>{{ name }}</span>
              <select v-if="Array.isArray(schema.enum)" :value="output[name]" @change="updateField(name, ($event.target as HTMLSelectElement).value, schema)"><option value="">请选择</option><option v-for="choice in schema.enum" :key="String(choice)" :value="choice">{{ choice }}</option></select>
              <input v-else-if="schema.type === 'boolean'" type="checkbox" :checked="Boolean(output[name])" @change="updateField(name, ($event.target as HTMLInputElement).checked, schema)" />
              <input v-else :type="schema.type === 'number' || schema.type === 'integer' ? 'number' : 'text'" :value="String(output[name] ?? '')" @input="updateField(name, ($event.target as HTMLInputElement).value, schema)" />
            </label>
            <label v-if="hasComplexFields"><span>完整 JSON（包含复杂字段）</span><textarea v-model="complexJson" rows="10" /></label>
            <ul v-if="selected.validation_errors.length"><li v-for="item in selected.validation_errors" :key="item">{{ item }}</li></ul>
            <p v-if="formError" class="task-error">{{ formError }}</p>
            <div><button @click="tasks.release(selected)">释放任务</button><button class="primary-button" :disabled="busy" @click="submit">提交并恢复 Agent</button></div>
          </section>
        </template>
      </main>
      <main v-else class="task-placeholder">选择一个任务查看目标、参数与输出 Contract</main>
    </div>
  </section>
</template>

<style scoped>
.human-tasks-page{height:100%;display:flex;flex-direction:column;background:#f7f7f5}.human-tasks-page>header{height:78px;display:flex;align-items:center;justify-content:space-between;padding:0 24px;border-bottom:1px solid var(--line);background:#fff}.human-tasks-page>header p{color:var(--blue);font-size:10px;font-weight:650;text-transform:uppercase}.human-tasks-page>header h1{font-size:20px}.human-tasks-page>header span{color:var(--muted);font-size:11px}.human-tasks-page button{padding:7px 11px;border:1px solid var(--line);border-radius:8px;background:#fff}.task-layout{flex:1;min-height:0;display:grid;grid-template-columns:310px 1fr}.task-queue{overflow:auto;padding:14px;border-right:1px solid var(--line);background:#fcfcfb}.task-queue nav{display:grid;grid-template-columns:1fr 1fr;gap:5px;margin-bottom:12px}.task-queue nav .active{color:#1768c5;border-color:#b9d5f5;background:#eef6ff}.task-card{width:100%;display:flex!important;flex-direction:column;align-items:flex-start;gap:5px;margin-bottom:8px;text-align:left}.task-card.selected{border-color:#74a9df;box-shadow:0 0 0 2px #e7f2ff}.task-card>span{color:#9a651c;font-size:9px}.task-card strong{font-size:12px}.task-card small{color:var(--muted);font-size:9px}.task-detail{overflow:auto;padding:24px;max-width:900px}.task-detail>header{display:flex;justify-content:space-between}.task-detail h2{margin-top:3px;font-size:19px}.task-detail section{margin-top:16px;padding:14px;border:1px solid var(--line);border-radius:10px;background:#fff}.task-detail h3{margin-bottom:8px;font-size:11px}.task-detail p,.task-detail pre{font-size:11px;line-height:1.55}.task-detail pre{max-height:220px;overflow:auto;padding:10px;background:var(--fill)}.result-form{display:grid;gap:10px}.result-form label{display:grid;gap:4px;font-size:10px}.result-form input,.result-form select,.result-form textarea{padding:8px;border:1px solid var(--line);border-radius:7px;background:#fff}.result-form>div{display:flex;justify-content:flex-end;gap:8px}.task-error,.result-form li{color:#ae3e36;font-size:10px}.task-empty,.task-placeholder{display:grid;place-items:center;color:var(--faint);font-size:11px}
</style>
