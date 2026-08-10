<script setup lang="ts">
import { computed, ref } from 'vue'

import type { GraphCheckpointState, GraphInterrupt, JsonObject, NodeRuntimeAggregate, WorkflowNodeV2 } from '../../types'

const props = defineProps<{
  node: WorkflowNodeV2
  runtime: NodeRuntimeAggregate | null
  checkpointState: GraphCheckpointState | null
  stateDiff: JsonObject
  interrupt: GraphInterrupt | null
}>()
const emit = defineEmits<{ close: []; resume: [interruptId: string, value: JsonObject] }>()
const decision = ref('{}')
const decisionError = ref('')
const title = computed(() => String(props.node.metadata.display_name || props.node.ref?.id || props.node.id))

function resume(): void {
  try {
    const value = JSON.parse(decision.value) as unknown
    if (!value || Array.isArray(value) || typeof value !== 'object') throw new Error('请输入 JSON 对象')
    decisionError.value = ''
    emit('resume', props.interrupt!.interrupt_id, value as JsonObject)
  } catch (cause) {
    decisionError.value = cause instanceof Error ? cause.message : '输入无效'
  }
}
</script>

<template>
  <aside class="node-inspector runtime-inspector" aria-label="运行节点详情">
    <div class="inspector-head">
      <div><small>运行节点</small><strong>{{ title }}</strong></div>
      <button class="icon-button" aria-label="关闭节点详情" @click="$emit('close')">×</button>
    </div>
    <div class="runtime-inspector-status" :class="runtime?.status.toLowerCase()"><span />{{ runtime?.status || 'IDLE' }}<b v-if="runtime?.attempt_count">×{{ runtime.attempt_count }}</b></div>
    <label>节点引用<div class="select-field">{{ node.ref ? `${node.ref.id}@${node.ref.version}` : node.kind }}</div></label>
    <section v-if="runtime?.tasks.length" class="task-list">
      <strong>执行实例</strong>
      <article v-for="task in runtime.tasks" :key="task.task_id">
        <div><span>{{ task.status }}</span><small>attempt {{ task.attempt }}</small></div>
        <p v-if="task.error">{{ task.error }}</p>
        <details v-if="Object.keys(task.input).length"><summary>输入</summary><pre>{{ JSON.stringify(task.input, null, 2) }}</pre></details>
        <details v-if="Object.keys(task.output).length"><summary>输出</summary><pre>{{ JSON.stringify(task.output, null, 2) }}</pre></details>
        <details v-if="Object.keys(task.metrics).length"><summary>指标</summary><pre>{{ JSON.stringify(task.metrics, null, 2) }}</pre></details>
      </article>
    </section>
    <label v-if="checkpointState">Checkpoint state<pre class="inspector-json">{{ JSON.stringify(checkpointState.values, null, 2) }}</pre></label>
    <label v-if="Object.keys(stateDiff).length">State diff<pre class="inspector-json state-diff">{{ JSON.stringify(stateDiff, null, 2) }}</pre></label>
    <section v-if="interrupt" class="interrupt-editor">
      <strong>等待人工输入</strong>
      <pre>{{ JSON.stringify(interrupt.value, null, 2) }}</pre>
      <textarea v-model="decision" rows="3" spellcheck="false" />
      <small v-if="decisionError">{{ decisionError }}</small>
      <button class="save-button" @click="resume">提交并继续</button>
    </section>
  </aside>
</template>

<style scoped>
.runtime-inspector{width:300px;max-height:calc(100% - 28px);overflow:auto}.runtime-inspector-status{display:flex;align-items:center;gap:7px;margin:-4px 0 13px;padding:7px 9px;border-radius:8px;background:#f4f4f2;font-size:10px;font-weight:650}.runtime-inspector-status span{width:7px;height:7px;border-radius:50%;background:#999}.runtime-inspector-status.running span{background:#1677ff}.runtime-inspector-status.succeeded span{background:#218b5b}.runtime-inspector-status.failed span{background:#c13e36}.runtime-inspector-status.interrupted span{background:#d38b22}.runtime-inspector-status b{margin-left:auto}.task-list{display:grid;gap:6px;margin-bottom:12px}.task-list>strong,.interrupt-editor>strong{font-size:10px}.task-list article{padding:8px;border:1px solid var(--line);border-radius:8px}.task-list article>div{display:flex;justify-content:space-between;font-size:9px}.task-list p,.interrupt-editor small{margin-top:5px;color:#a43b34;font-size:9px}.task-list details{margin-top:6px}.task-list summary{cursor:pointer;color:var(--muted);font-size:9px}.task-list pre,.interrupt-editor pre{max-height:110px;overflow:auto;margin-top:4px;padding:6px;background:var(--fill);font-size:9px;white-space:pre-wrap}.inspector-json{max-height:150px}.state-diff{background:#fff9e9}.interrupt-editor{display:grid;gap:7px;padding:9px;border-radius:9px;background:#fff8e9}.interrupt-editor textarea{padding:7px;border:1px solid var(--line);border-radius:7px;font:10px monospace}.interrupt-editor .save-button{height:29px}
</style>
