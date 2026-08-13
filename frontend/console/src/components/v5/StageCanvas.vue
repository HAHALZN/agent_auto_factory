<script setup lang="ts">
import type { WorkflowGraphV5 } from '../../v5/contracts'

defineProps<{ graph: WorkflowGraphV5; selectedStageId?: string | null }>()
defineEmits<{ selectStage: [id: string] }>()
</script>

<template>
  <section class="stage-canvas" aria-label="V5 Stage topology">
    <template v-for="node in graph.nodes" :key="node.id">
      <button v-if="node.kind === 'STAGE'" :data-stage-id="node.id" :aria-pressed="selectedStageId === node.id" @click="$emit('selectStage', node.id)">
        <small>STAGE</small><strong>{{ node.stage.name }}</strong><span>{{ node.stage.flow.actions.length }} Actions</span>
      </button>
      <article v-else-if="node.kind === 'HUMAN_GATE'" :data-gate-id="node.id"><small>HUMAN GATE</small><strong>{{ node.title }}</strong><span>{{ node.routes.join(' / ') }}</span></article>
    </template>
  </section>
</template>

<style scoped>
.stage-canvas{min-height:180px;display:flex;align-items:center;gap:24px;overflow:auto;padding:24px;background:radial-gradient(#d8dce2 1px,transparent 1px);background-size:18px 18px}.stage-canvas button,.stage-canvas article{min-width:190px;display:grid;gap:5px;padding:16px;text-align:left;border:1px solid var(--line);border-radius:12px;background:#fff;box-shadow:0 5px 18px #1c283414}.stage-canvas button[aria-pressed="true"]{border-color:#3985d3;box-shadow:0 0 0 3px #dceeff}.stage-canvas article{border-color:#d7b56e;background:#fffaf0}.stage-canvas small{font-size:9px;color:var(--blue)}.stage-canvas span{font-size:10px;color:var(--muted)}
</style>
