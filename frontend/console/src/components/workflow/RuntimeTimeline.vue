<script setup lang="ts">
import { computed, ref } from 'vue'

import type { CheckpointSummary, GraphRunEvent } from '../../types'

const props = defineProps<{ events: GraphRunEvent[]; checkpoints: CheckpointSummary[]; selectedCheckpointId: string | null; live: boolean }>()
defineEmits<{ checkpoint: [id: string]; live: [] }>()
const open = ref(true)
const filter = ref<'all' | 'node' | 'edge' | 'interrupt' | 'error'>('all')
const visibleEvents = computed(() => props.events.filter((event) => {
  if (filter.value === 'all') return true
  if (filter.value === 'node') return event.type.startsWith('node.')
  if (filter.value === 'edge') return event.type === 'edge.traversed'
  if (filter.value === 'interrupt') return event.type === 'node.interrupted'
  return event.type === 'node.failed' || event.type === 'run.failed'
}))
</script>

<template>
  <section class="runtime-timeline" :class="{ collapsed: !open }">
    <header>
      <button @click="open = !open">{{ open ? '收起' : '展开' }} Timeline</button>
      <nav v-if="open">
        <button v-for="item in ['all', 'node', 'edge', 'interrupt', 'error'] as const" :key="item" :class="{ active: filter === item }" @click="filter = item">{{ item }}</button>
      </nav>
      <button v-if="!live" class="return-live" @click="$emit('live')">返回实时</button>
    </header>
    <div v-if="open" class="timeline-content">
      <div class="checkpoint-strip">
        <button v-for="checkpoint in checkpoints" :key="checkpoint.checkpoint_id" :class="{ selected: checkpoint.checkpoint_id === selectedCheckpointId }" @click="$emit('checkpoint', checkpoint.checkpoint_id)">
          <strong>Step {{ checkpoint.step }}</strong><span>{{ checkpoint.node_id || 'graph' }}</span>
        </button>
      </div>
      <div class="event-strip">
        <article v-for="event in visibleEvents" :key="event.source_event_id" :class="{ failed: event.type.includes('failed') }">
          <small>#{{ event.sequence }}</small><strong>{{ event.type }}</strong><span>{{ event.node_id || event.edge_id || 'workflow' }}</span>
        </article>
      </div>
    </div>
  </section>
</template>

<style scoped>
.runtime-timeline{flex:0 0 154px;border-top:1px solid var(--line);background:rgba(255,255,255,.97)}.runtime-timeline.collapsed{flex-basis:34px}.runtime-timeline>header{height:34px;display:flex;align-items:center;gap:10px;padding:0 12px;border-bottom:1px solid var(--line)}.runtime-timeline header button{font-size:9px;color:var(--muted)}.runtime-timeline nav{display:flex;gap:3px}.runtime-timeline nav button{padding:3px 6px;border-radius:5px}.runtime-timeline nav button.active{color:var(--ink);background:var(--fill)}.return-live{margin-left:auto!important;color:#1677ff!important}.timeline-content{height:119px;display:grid;grid-template-rows:52px 1fr;overflow:hidden}.checkpoint-strip,.event-strip{display:flex;gap:5px;padding:6px 10px;overflow-x:auto}.checkpoint-strip{border-bottom:1px solid var(--line)}.checkpoint-strip button{min-width:84px;padding:5px 7px;text-align:left;border:1px solid var(--line);border-radius:7px}.checkpoint-strip button.selected{border-color:#1677ff;background:#edf5ff}.checkpoint-strip strong,.checkpoint-strip span{display:block;font-size:9px}.checkpoint-strip span{color:var(--muted)}.event-strip article{min-width:116px;display:grid;grid-template-columns:auto 1fr;gap:2px 5px;padding:4px 6px;border-radius:6px;background:var(--fill)}.event-strip article.failed{background:#fff0ef}.event-strip small,.event-strip span{color:var(--muted);font-size:8px}.event-strip strong{font-size:9px}.event-strip span{grid-column:1/-1}
</style>
