<script setup lang="ts">
import AgentVersions from '../components/assets/AgentVersions.vue'
import type { AgentAsset } from '../mock/assets'
defineProps<{ agent: AgentAsset | null }>()
defineEmits<{ back: []; chat: [agent: AgentAsset] }>()
</script>
<template><div data-page="versions"><div class="demo-banner">演示数据 · 版本历史接口尚未接入</div><AgentVersions :agent="agent ?? undefined" @back="$emit('back')" @chat="$emit('chat', $event)" /></div></template>
