<script setup lang="ts">
import Projects from '../components/assets/Projects.vue'
import type { AgentAsset, ProjectAsset } from '../mock/assets'
defineProps<{ projects: ProjectAsset[]; agents: AgentAsset[] }>()
</script>
<template><div data-page="projects"><div class="demo-banner">演示数据 · 项目接口尚未接入</div><Projects :projects="projects" :agents="agents" /></div></template>
