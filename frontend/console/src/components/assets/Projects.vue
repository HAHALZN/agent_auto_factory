<script setup lang="ts">
// @ts-nocheck -- Direct visual port from producprototype; typed boundaries live in page wrappers.
import { computed, ref } from 'vue'
import { ChevronRight, FileText, FolderKanban, Plus, UsersRound } from 'lucide-vue-next'

const props = defineProps({ projects: { type: Array, required: true }, agents: { type: Array, required: true } })
const selectedId = ref(null)
const selectedProject = computed(() => props.projects.find((project) => project.id === selectedId.value))
function projectAgents(project) { return props.agents.filter((agent) => project.agents.includes(agent.id)) }
</script>

<template>
  <section class="content-page project-page">
    <header class="content-page-header"><div><p class="eyebrow">客户交付单元</p><h1>项目</h1><p>一个项目承载客户资料、交付 Agent 与交付进度。</p></div><button class="primary-button"><Plus :size="15" /> 新建项目</button></header>
    <div class="project-layout">
      <div class="project-list">
        <button v-for="project in projects" :key="project.id" class="project-row" :class="{ active: selectedId === project.id }" @click="selectedId = project.id">
          <span class="project-icon"><FolderKanban :size="18" /></span><span class="project-copy"><strong>{{ project.name }}</strong><small>{{ project.client }} · {{ project.updatedAt }}</small></span><ChevronRight :size="16" />
        </button>
      </div>
      <article class="project-detail">
        <template v-if="selectedProject"><p class="eyebrow">{{ selectedProject.client }}</p><h2>{{ selectedProject.name }}</h2><p>{{ selectedProject.description }}</p>
          <div class="project-stats"><span><UsersRound :size="15" /> {{ projectAgents(selectedProject).length }} 个 Agent</span><span><FileText :size="15" /> {{ selectedProject.documents }} 份项目资料</span><span class="delivery-state">{{ selectedProject.status === 'delivery' ? '交付中' : '测试中' }}</span></div>
          <h3>项目中的 Agent</h3><button v-for="agent in projectAgents(selectedProject)" :key="agent.id" class="project-agent"><span>{{ agent.name }}</span><small>{{ agent.version }} · {{ agent.appStatus }}</small></button>
        </template>
        <template v-else><FolderKanban :size="28" /><h2>选择一个项目</h2><p>查看这个客户项目下的 Agent、资料与当前交付状态。</p></template>
      </article>
    </div>
  </section>
</template>
