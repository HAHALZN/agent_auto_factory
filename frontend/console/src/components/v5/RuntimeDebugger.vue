<script setup lang="ts">
import type { RuntimeDebuggerV5View } from '../../v5/contracts'

defineProps<{ debuggerView: RuntimeDebuggerV5View }>()
</script>

<template>
  <section class="v5-debugger" data-v5-runtime-debugger>
    <header><div><small>SNAPSHOT-BOUND DEBUGGER</small><h2>Run {{ debuggerView.run.id.slice(0, 8) }}</h2></div><strong>{{ debuggerView.run.status }}</strong></header>
    <div class="debug-grid">
      <section><h3>Action Executions</h3><article v-for="action in debuggerView.action_executions" :key="action.id"><strong>{{ action.stage_id }} / {{ action.action_id }}</strong><span>{{ action.status }} · attempt {{ action.attempt }}</span><pre v-if="action.validation_result">{{ JSON.stringify(action.validation_result, null, 2) }}</pre></article></section>
      <section><h3>Checkpoints</h3><article v-for="checkpoint in debuggerView.checkpoints" :key="checkpoint.id"><strong>{{ checkpoint.stage_id }}</strong><span>#{{ checkpoint.sequence }} · {{ checkpoint.content_sha256.slice(0, 10) }}</span></article></section>
      <section><h3>Events</h3><article v-for="event in [...debuggerView.events].sort((a, b) => a.sequence - b.sequence)" :key="event.id"><strong>{{ event.event_name }}</strong><span>#{{ event.sequence }}</span></article></section>
      <section><h3>Governance</h3><article v-for="decision in debuggerView.governance_decisions" :key="decision.id"><strong>{{ decision.outcome }}</strong><span>{{ decision.reason_codes.join(' · ') }}</span></article></section>
      <section><h3>Locked Invocations</h3><article v-for="invocation in debuggerView.invocations" :key="invocation.id"><strong>{{ invocation.provider_ref.id }}@{{ invocation.provider_ref.version }}</strong><span>{{ invocation.status }} · candidate {{ invocation.candidate_ordinal }}</span></article></section>
      <section class="capture"><h3>Process Capture</h3><article v-for="capture in debuggerView.process_capture_events" :key="capture.id" :data-dataset-eligible="capture.dataset_eligible"><strong>{{ capture.stage_id }} · {{ capture.event_name }}</strong><span>#{{ capture.sequence }} · {{ capture.dataset_eligible ? 'dataset eligible' : 'reference only' }} · {{ capture.content_sha256.slice(0, 10) }}</span><span>queue {{ capture.queue_duration_ms ?? '—' }} ms · work {{ capture.work_duration_ms ?? '—' }} ms · total {{ capture.end_to_end_duration_ms ?? '—' }} ms · revisions {{ capture.revision_count }}</span><pre v-if="capture.suggestion_summary || capture.human_edit_summary">{{ JSON.stringify({ suggestion: capture.suggestion_summary, human_edit: capture.human_edit_summary }, null, 2) }}</pre></article><p v-if="!debuggerView.process_capture_events.length">Capture 未启用或尚无可采集的 Action 事件。</p></section>
    </div>
  </section>
</template>

<style scoped>
.v5-debugger{display:grid;gap:12px}.v5-debugger>header{display:flex;justify-content:space-between}.v5-debugger small{font-size:9px;color:var(--blue)}.debug-grid{display:grid;grid-template-columns:2fr 1fr 1fr;gap:10px}.debug-grid>section{padding:12px;border:1px solid var(--line);border-radius:10px;background:#fff}.debug-grid h3{font-size:11px}.debug-grid article{display:grid;gap:3px;padding:8px 0;border-bottom:1px solid var(--line)}.debug-grid article span{font-size:9px;color:var(--muted)}.debug-grid pre{font-size:9px}.capture{grid-column:1/-1}.capture p{font-size:10px;color:var(--muted)}@media(max-width:700px){.debug-grid{grid-template-columns:1fr}}
</style>
