<script setup lang="ts">
import ApplicationRunRecords from '../components/assets/ApplicationRunRecords.vue'
import type { AgentAsset } from '../mock/assets'
defineProps<{ app: AgentAsset | null; initialRunId?: string | null }>()
defineEmits<{ back: []; chat: [agent: Pick<AgentAsset, 'name'>] }>()
</script>
<template><div data-page="records"><div class="demo-banner">演示数据 · 历史运行列表接口尚未接入</div><ApplicationRunRecords :app="app ?? undefined" :initial-run-id="initialRunId ?? undefined" @back="$emit('back')" @chat="$emit('chat', $event)" /></div></template>
