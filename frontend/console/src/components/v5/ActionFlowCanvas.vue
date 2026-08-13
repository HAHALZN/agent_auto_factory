<script setup lang="ts">
import type { StageDefinition } from '../../v5/contracts'

defineProps<{ stage: StageDefinition; selectedActionId?: string | null }>()
defineEmits<{ selectAction: [id: string] }>()
</script>

<template>
  <section class="action-flow" aria-label="Stage Action Flow">
    <button v-for="action in stage.flow.actions" :key="action.id" :data-action-id="action.id" :aria-pressed="selectedActionId === action.id" @click="$emit('selectAction', action.id)"><small>ACTION</small><strong>{{ action.contract.name }}</strong><span>{{ action.contract.objective }}</span></button>
  </section>
</template>

<style scoped>
.action-flow{display:flex;gap:8px;overflow:auto;padding:2px 0 12px}.action-flow button{min-width:170px;display:grid;gap:4px;padding:10px;text-align:left;border:1px solid var(--line);border-radius:9px;background:#fff}.action-flow button[aria-pressed="true"]{border-color:#3985d3;background:#edf6ff}.action-flow small{font-size:8px;color:var(--blue)}.action-flow span{font-size:9px;color:var(--muted)}
</style>
