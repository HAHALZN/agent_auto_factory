<script setup lang="ts">
import MyAgents from '../components/assets/MyAgents.vue'
import type { AgentAsset } from '../mock/assets'

defineProps<{ agents: AgentAsset[] }>()
defineEmits<{ chat: [agent: AgentAsset]; edit: [agent: AgentAsset | null]; copy: [agent: AgentAsset]; versions: [agent: AgentAsset]; records: [agent: AgentAsset] }>()
</script>
<template><div data-page="my-agents"><div class="demo-banner">演示数据 · 资产管理接口尚未接入</div><MyAgents :agents="agents" @chat="$emit('chat', $event)" @edit="$emit('edit', $event)" @copy="$emit('copy', $event)" @versions="$emit('versions', $event)" @records="$emit('records', $event)" /></div></template>
