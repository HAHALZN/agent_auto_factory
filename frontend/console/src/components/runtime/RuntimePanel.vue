<script setup lang="ts">
import { Check, CircleAlert, Play, Send, X } from 'lucide-vue-next'
import { ref, watch } from 'vue'

import type { JsonObject, WorkflowReleaseV2, WorkflowRunV2 } from '../../types'
import SchemaParameterForm from '../workflow/SchemaParameterForm.vue'

const props = defineProps<{
  open: boolean
  release: WorkflowReleaseV2
  run: WorkflowRunV2 | null
  inputSchema?: JsonObject
  inputUiSchema?: JsonObject
  busy?: boolean
}>()
const input = defineModel<string>('input', { default: '{}' })
const decision = defineModel<string>('decision', { default: '{}' })
defineEmits<{ close: []; start: [input: string]; resume: [decision: string] }>()
const formInput = ref<JsonObject>({})

watch(
  input,
  (value) => {
    try {
      const parsed = JSON.parse(value) as unknown
      if (parsed && !Array.isArray(parsed) && typeof parsed === 'object') {
        formInput.value = parsed as JsonObject
      }
    } catch {
      // The advanced JSON editor remains responsible for displaying malformed input.
    }
  },
  { immediate: true },
)
watch(formInput, (value) => { input.value = JSON.stringify(value) }, { deep: true })

function statusLabel(status: WorkflowRunV2['status']): string {
  return { QUEUED: '等待调度', RUNNING: '正在运行', WAITING_USER: '等待人工确认', WAITING_EXTERNAL: '等待人工任务', SUCCEEDED: '运行成功', FAILED: '运行失败', CANCELLED: '已取消' }[status]
}
</script>

<template>
  <Transition name="scrim"><div v-if="open" class="drawer-scrim" @click="$emit('close')" /></Transition>
  <Transition name="drawer">
    <aside v-if="open" class="test-drawer runtime-panel" role="dialog" aria-modal="true" aria-label="发布版本运行">
      <header class="drawer-header">
        <div><small>已发布 Workflow</small><h2>{{ release.graph_id }} · {{ release.version }}</h2></div>
        <button class="icon-button" aria-label="关闭运行面板" @click="$emit('close')"><X :size="18" /></button>
      </header>

      <div class="test-configuration">
        <SchemaParameterForm :model-value="formInput" :schema="inputSchema ?? {}" :ui-schema="inputUiSchema ?? {}" @update:model-value="formInput = $event" />
        <button class="primary-button full" :disabled="busy || run?.status === 'RUNNING'" data-testid="start-run" @click="$emit('start', input)"><Play :size="15" />{{ busy ? '提交中…' : '启动真实运行' }}</button>
      </div>

      <div v-if="run" class="run-summary">
        <div class="summary-top">
          <span class="run-state" :class="run.status.toLowerCase()"><span />{{ statusLabel(run.status) }}</span>
          <strong>#{{ run.id.slice(0, 8) }}</strong>
        </div>
        <div class="summary-meta"><span>trace {{ run.trace_id.slice(0, 10) }}</span><span>{{ run.events.length }} 个事件</span></div>
      </div>

      <section v-if="run?.status === 'WAITING_USER'" class="runtime-decision">
        <CircleAlert :size="18" />
        <div><strong>等待人工确认</strong><p>当前节点：{{ run.waiting_node_id }}</p></div>
        <textarea v-model="decision" rows="3" spellcheck="false" />
        <button class="primary-button full" data-testid="resume-run" :disabled="busy" @click="$emit('resume', decision)"><Send :size="14" />提交决定并继续</button>
      </section>
      <section v-if="run?.status === 'WAITING_EXTERNAL'" class="runtime-decision">
        <CircleAlert :size="18" />
        <div><strong>等待任务池结果</strong><p>任务：{{ run.waiting_task_id }}；请前往人工任务池领取并提交。</p></div>
      </section>

      <div v-if="run" class="run-flow">
        <div class="run-flow-heading"><h3>真实运行事件</h3><span>按序列号排序</span></div>
        <article v-for="event in run.events" :key="event.id" class="runtime-event">
          <span :class="['timeline-dot', { failed: event.status === 'FAILED' }]"><CircleAlert v-if="event.status === 'FAILED'" :size="11" /><Check v-else :size="11" /></span>
          <div><strong>{{ event.event_type }}</strong><p>{{ event.node_id || '工作流' }} · {{ event.status }}</p></div>
          <small>#{{ event.sequence }}</small>
        </article>
      </div>
    </aside>
  </Transition>
</template>

<style scoped>
.runtime-decision{display:grid;grid-template-columns:22px 1fr;gap:8px;padding:14px 18px;border-bottom:1px solid var(--line);background:#fffaf0}.runtime-decision p{margin-top:3px;color:var(--muted);font-size:10px}.runtime-decision textarea,.runtime-decision button{grid-column:1/-1}.runtime-decision textarea{padding:8px;border:1px solid var(--line);border-radius:8px;background:#fff;font-size:11px}.runtime-event{display:grid;grid-template-columns:24px 1fr auto;gap:8px;align-items:start;padding:8px 2px;border-bottom:1px solid var(--line)}.runtime-event strong{font-size:11px}.runtime-event p,.runtime-event small{color:var(--muted);font-size:10px}.runtime-event .timeline-dot.failed{color:#a23c34;background:#fff0ef}
</style>
