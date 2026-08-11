<script setup lang="ts">
import { computed, ref } from 'vue'

import type { GraphCheckpointState, GraphInterrupt, JsonObject, NodeRuntimeAggregate, StageExecution, WorkflowNodeV2 } from '../../types'

const props = defineProps<{
  node: WorkflowNodeV2
  runtime: NodeRuntimeAggregate | null
  stageExecution: StageExecution | null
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
    <section v-if="stageExecution" class="stage-execution-list">
      <strong>Business Stage 执行</strong>
      <small v-if="stageExecution.human_task_id">HumanTask {{ stageExecution.human_task_id }}</small>
      <article v-for="attempt in stageExecution.attempts" :key="attempt.attempt">
        <div><span>{{ attempt.status }}</span><small>attempt {{ attempt.attempt }}</small></div>
        <template v-if="attempt.provider">
          <b>{{ attempt.provider.capability_id }}@{{ attempt.provider.capability_version }}</b>
          <small>{{ attempt.provider.package_id }}@{{ attempt.provider.package_version }} · score {{ attempt.provider.score.toFixed(3) }}</small>
          <details><summary>动态依赖快照</summary><pre>{{ JSON.stringify(attempt.provider, null, 2) }}</pre></details>
        </template>
        <ul v-if="attempt.validation_errors.length"><li v-for="item in attempt.validation_errors" :key="item">{{ item }}</li></ul>
      </article>
      <details v-if="stageExecution.rejected_candidates.length"><summary>被硬约束淘汰的候选</summary><pre>{{ JSON.stringify(stageExecution.rejected_candidates, null, 2) }}</pre></details>
    </section>
    <label v-if="checkpointState">Checkpoint state<pre class="inspector-json">{{ JSON.stringify(checkpointState.values, null, 2) }}</pre></label>
    <label v-if="Object.keys(stateDiff).length">State diff<pre class="inspector-json state-diff">{{ JSON.stringify(stateDiff, null, 2) }}</pre></label>
    <section v-if="interrupt" class="interrupt-editor">
      <strong>{{ interrupt.value.waiting_type === 'human_task' ? '等待人工任务池' : '等待人工输入' }}</strong>
      <pre>{{ JSON.stringify(interrupt.value, null, 2) }}</pre>
      <template v-if="interrupt.value.waiting_type !== 'human_task'">
        <textarea v-model="decision" rows="3" spellcheck="false" />
        <small v-if="decisionError">{{ decisionError }}</small>
        <button class="save-button" @click="resume">提交并继续</button>
      </template>
      <small v-else>该节点只能通过 Human Task Center 的合格提交恢复。</small>
    </section>
  </aside>
</template>

<style scoped>
.runtime-inspector{width:300px;max-height:calc(100% - 28px);overflow:auto}.runtime-inspector-status{display:flex;align-items:center;gap:7px;margin:-4px 0 13px;padding:7px 9px;border-radius:8px;background:#f4f4f2;font-size:10px;font-weight:650}.runtime-inspector-status span{width:7px;height:7px;border-radius:50%;background:#999}.runtime-inspector-status.running span{background:#1677ff}.runtime-inspector-status.succeeded span{background:#218b5b}.runtime-inspector-status.failed span{background:#c13e36}.runtime-inspector-status.interrupted span{background:#d38b22}.runtime-inspector-status b{margin-left:auto}.task-list{display:grid;gap:6px;margin-bottom:12px}.task-list>strong,.interrupt-editor>strong{font-size:10px}.task-list article{padding:8px;border:1px solid var(--line);border-radius:8px}.task-list article>div{display:flex;justify-content:space-between;font-size:9px}.task-list p,.interrupt-editor small{margin-top:5px;color:#a43b34;font-size:9px}.task-list details{margin-top:6px}.task-list summary{cursor:pointer;color:var(--muted);font-size:9px}.task-list pre,.interrupt-editor pre{max-height:110px;overflow:auto;margin-top:4px;padding:6px;background:var(--fill);font-size:9px;white-space:pre-wrap}.inspector-json{max-height:150px}.state-diff{background:#fff9e9}.interrupt-editor{display:grid;gap:7px;padding:9px;border-radius:9px;background:#fff8e9}.interrupt-editor textarea{padding:7px;border:1px solid var(--line);border-radius:7px;font:10px monospace}.interrupt-editor .save-button{height:29px}
.stage-execution-list{display:grid;gap:6px;margin-bottom:12px}.stage-execution-list>strong{font-size:10px}.stage-execution-list>small,.stage-execution-list article small{color:var(--muted);font-size:8px}.stage-execution-list article{display:grid;gap:4px;padding:8px;border:1px solid var(--line);border-radius:8px}.stage-execution-list article>div{display:flex;justify-content:space-between;font-size:9px}.stage-execution-list article>b{font-size:9px}.stage-execution-list details summary{cursor:pointer;color:var(--muted);font-size:9px}.stage-execution-list pre{max-height:140px;overflow:auto;padding:6px;background:var(--fill);font-size:8px;white-space:pre-wrap}.stage-execution-list li{color:#a43b34;font-size:8px}
</style>
