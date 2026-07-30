<script setup lang="ts">
import AgentTemplates from '../components/assets/AgentTemplates.vue'
import type { AgentTemplateAsset } from '../mock/assets'
defineProps<{ templates: AgentTemplateAsset[] }>()
defineEmits<{ create: [template: AgentTemplateAsset] }>()
</script>
<template><div data-page="templates"><div class="demo-banner">演示数据 · 模板接口尚未接入</div><AgentTemplates :templates="templates" @create="$emit('create', $event)" /></div></template>
