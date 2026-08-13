<script setup lang="ts">
import { computed, ref, watch } from 'vue'

import type { StageDefinition } from '../../v5/contracts'
import ActionContractInspector from './ActionContractInspector.vue'
import ActionFlowCanvas from './ActionFlowCanvas.vue'

const props = defineProps<{ stage: StageDefinition; selectedActionId?: string | null }>()
const emit = defineEmits<{ selectAction: [id: string] }>()
const localSelectedId = ref(props.selectedActionId ?? props.stage.flow.actions[0]?.id ?? '')
const selected = computed(() => props.stage.flow.actions.find((item) => item.id === localSelectedId.value))

watch(() => [props.stage.id, props.selectedActionId] as const, () => {
  localSelectedId.value = props.selectedActionId ?? props.stage.flow.actions[0]?.id ?? ''
})

function select(actionId: string): void {
  localSelectedId.value = actionId
  emit('selectAction', actionId)
}
</script>

<template>
  <aside class="stage-inspector">
    <header><small>STAGE FLOW</small><h2>{{ stage.name }}</h2><p>{{ stage.objective }}</p></header>
    <ActionFlowCanvas :stage="stage" :selected-action-id="localSelectedId" @select-action="select" />
    <ActionContractInspector v-if="selected" :contract="selected.contract" />
  </aside>
</template>

<style scoped>
.stage-inspector{overflow:auto;padding:20px;border-left:1px solid var(--line);background:#fafaf8}.stage-inspector header{margin-bottom:14px}.stage-inspector header small{color:var(--blue);font-size:9px}.stage-inspector header p{font-size:11px;color:var(--muted)}
</style>
