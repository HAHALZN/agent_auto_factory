<script setup lang="ts">
import { Check, ChevronRight, FileJson, Play, RotateCcw, X } from 'lucide-vue-next'
import { computed, ref, watch } from 'vue'

import type { WorkflowDraftV2, WorkflowSandboxRunV2 } from '../../types'
import SchemaParameterForm from '../workflow/SchemaParameterForm.vue'

const props = defineProps<{
  open: boolean
  draft: WorkflowDraftV2
  run: WorkflowSandboxRunV2 | null
  busy?: boolean
}>()
const input = defineModel<string>({ default: '{}' })
const emit = defineEmits<{ close: []; run: [input: string] }>()

const selectedNodeId = ref<string | null>(null)
const formInput = ref<Record<string, unknown>>({})
const completed = computed(() => props.run?.node_runs.filter((node) => node.status !== 'SKIPPED').length ?? 0)
const progress = computed(() => {
  if (!props.run) return 0
  if (props.run.status === 'RUNNING') return Math.round((completed.value / Math.max(props.draft.graph.nodes.length, 1)) * 100)
  return 100
})
const entrySchema = computed(() => props.draft.graph.entrypoints[0]?.input_schema ?? {})
const entryProperties = computed(() => {
  const properties = entrySchema.value.properties
  return properties && typeof properties === 'object' && !Array.isArray(properties)
    ? Object.entries(properties as Record<string, Record<string, unknown>>)
    : []
})
const exampleInput = computed(() => Object.fromEntries(entryProperties.value.map(([key, metadata]) => {
  if (metadata.default !== undefined) return [key, metadata.default]
  const examples = metadata.examples
  if (Array.isArray(examples) && examples.length) return [key, examples[0]]
  return [key, null]
})))

function fillExample(): void {
  input.value = JSON.stringify(exampleInput.value, null, 2)
  formInput.value = exampleInput.value
}
watch(input, (value) => { try { const parsed = JSON.parse(value) as unknown; if (parsed && !Array.isArray(parsed) && typeof parsed === 'object') formInput.value = parsed as Record<string, unknown> } catch { /* advanced JSON remains validated by its own editor */ } }, { immediate: true })
watch(formInput, (value) => { input.value = JSON.stringify(value) }, { deep: true })

function nodeRun(nodeId: string) {
  return props.run?.node_runs.find((item) => item.node_id === nodeId) ?? null
}

function nodeName(nodeId: string): string {
  const node = props.draft.graph.nodes.find((item) => item.id === nodeId)
  if (!node) return nodeId
  const displayName = node.metadata.display_name
  if (typeof displayName === 'string' && displayName.trim()) return displayName
  return node.ref?.id ?? node.id
}
</script>

<template>
  <Transition name="scrim"><div v-if="open" class="drawer-scrim" @click="$emit('close')" /></Transition>
  <Transition name="drawer">
    <aside v-if="open" class="test-drawer" role="dialog" aria-modal="true" aria-labelledby="test-title">
      <header class="drawer-header">
        <div><small>真实沙箱测试</small><h2 id="test-title">{{ draft.graph.name }}</h2></div>
        <button class="icon-button" aria-label="关闭测试面板" @click="$emit('close')"><X :size="18" /></button>
      </header>

      <div class="test-configuration">
        <div v-if="entryProperties.length" class="runtime-input-guide">
          <header><strong>本次运行需要的入口信息</strong><button type="button" @click="fillExample">填入示例</button></header>
          <div v-for="[key, metadata] in entryProperties" :key="key">
            <strong>{{ metadata.title || key }}</strong>
            <small>{{ metadata.description || '运行时业务输入' }}</small>
            <code>{{ key }}</code>
          </div>
        </div>
        <SchemaParameterForm v-model="formInput" :schema="entrySchema" :ui-schema="draft.graph.entrypoints[0]?.input_ui_schema ?? {}" />
        <div class="environment-row"><span><span class="env-dot" />契约 Mock 环境</span><span>不执行外部副作用</span></div>
        <button class="primary-button full" data-testid="run-sandbox" :disabled="busy" @click="emit('run', input)">
          <RotateCcw v-if="run" :size="16" /><Play v-else :size="16" fill="currentColor" />
          {{ busy ? '测试中…' : run ? '重新运行' : '开始测试' }}
        </button>
      </div>

      <div v-if="run" class="run-summary">
        <div class="summary-top">
          <span class="run-state" :class="run.status.toLowerCase()"><span />{{ run.status === 'RUNNING' ? '正在运行' : run.status === 'SUCCEEDED' ? '运行成功' : '运行失败' }}</span>
          <strong>{{ progress }}%</strong>
        </div>
        <div class="progress-track"><span :style="{ width: `${progress}%` }" /></div>
        <div class="summary-meta"><span>{{ run.mode }}</span><span>{{ run.node_runs.length }} 个节点结果</span></div>
      </div>

      <div class="run-flow">
        <div class="run-flow-heading"><h3>实际流转过程</h3><span v-if="!run">等待运行</span></div>
        <button
          v-for="(node, index) in draft.graph.nodes"
          :key="node.id"
          class="run-step"
          :class="{ complete: nodeRun(node.id)?.status === 'SUCCEEDED', active: run?.status === 'RUNNING' && !nodeRun(node.id), selected: selectedNodeId === node.id }"
          @click="selectedNodeId = selectedNodeId === node.id ? null : node.id"
        >
          <span class="step-rail"><span class="step-status"><Check v-if="nodeRun(node.id)?.status === 'SUCCEEDED'" :size="12" /><span v-else>{{ index + 1 }}</span></span></span>
          <span class="step-copy">
            <strong>{{ nodeName(node.id) }}</strong>
            <small>{{ nodeRun(node.id)?.error || nodeRun(node.id)?.status || '等待执行' }}</small>
            <span v-if="selectedNodeId === node.id && nodeRun(node.id)" class="step-output"><FileJson :size="14" />输入 {{ nodeRun(node.id)?.input_fields.join('、') || '无' }} · 输出 {{ nodeRun(node.id)?.output_fields.join('、') || '无' }}</span>
          </span>
          <span class="step-duration"><ChevronRight :size="14" /></span>
        </button>
      </div>

      <footer v-if="run?.status === 'SUCCEEDED'" class="drawer-result">
        <span class="result-check"><Check :size="17" /></span>
        <div><strong>工作流契约测试通过</strong><p>{{ Object.keys(run.output).join('、') || '无输出字段' }}</p></div>
      </footer>
      <footer v-else-if="run?.status === 'FAILED'" class="drawer-result sandbox-failed">
        <div><strong>沙箱测试未通过</strong><p>{{ run.validation_errors.join('；') || '请查看失败节点。' }}</p></div>
      </footer>
    </aside>
  </Transition>
</template>

<style scoped>
.runtime-input-guide{display:grid;gap:7px;padding:10px;border:1px solid var(--line);border-radius:9px;background:#fafaf9}.runtime-input-guide header{display:flex;align-items:center;justify-content:space-between}.runtime-input-guide header button{color:var(--blue);font-size:10px}.runtime-input-guide>div{display:grid;grid-template-columns:auto 1fr auto;gap:7px;align-items:baseline}.runtime-input-guide strong{font-size:11px}.runtime-input-guide small{color:var(--muted);font-size:10px}.runtime-input-guide code{color:var(--faint);font-size:9px}
</style>
