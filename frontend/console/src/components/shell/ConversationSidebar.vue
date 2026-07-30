<script setup lang="ts">
import {
  Bot,
  Braces,
  ChevronDown,
  ChevronRight,
  Ellipsis,
  Folder,
  MessageCircle,
  MessageSquarePlus,
  Plus,
  Settings,
  Sparkles,
} from 'lucide-vue-next'
import { computed, ref } from 'vue'

import type { ActivityAsset, AgentAsset, ProjectAsset } from '../../mock/assets'

const props = defineProps<{
  activeSection: string
  projects: ProjectAsset[]
  agents: AgentAsset[]
  recentActivities: ActivityAsset[]
  activeAgentId?: string | null
}>()

defineEmits<{
  navigate: [section: string]
  new: []
  openActivity: [activity: ActivityAsset]
  openAgent: [agent: AgentAsset]
  newInProject: [project: ProjectAsset]
}>()

const projectMenuOpen = ref(false)
const expandedProjectIds = ref<string[]>(props.projects.map((project) => project.id))
const visibleProjects = computed(() => props.projects)
const navItems = [
  { id: 'my-agents', label: '我的 Agent', icon: Bot },
  { id: 'templates', label: 'Agent 模板', icon: Sparkles },
  { id: 'capabilities', label: '能力中心', icon: Braces },
]

function agentsForProject(project: ProjectAsset): AgentAsset[] {
  return props.agents.filter((agent) => project.agents.includes(agent.id))
}

function toggleProject(id: string): void {
  expandedProjectIds.value = expandedProjectIds.value.includes(id)
    ? expandedProjectIds.value.filter((item) => item !== id)
    : [...expandedProjectIds.value, id]
}
</script>

<template>
  <aside class="sidebar delivery-sidebar" aria-label="PAMI 主导航">
    <div class="sidebar-header">
      <button class="brand" aria-label="返回新建 Agent" @click="$emit('new')">
        <span class="brand-mark">P</span><span class="brand-name">PAMI</span>
      </button>
      <span class="workspace-label">交付工作台</span>
    </div>
    <button class="new-agent-button" :class="{ active: activeSection === 'chat' }" data-section="chat" @click="$emit('new')">
      <MessageSquarePlus :size="17" /><span>新建 Agent</span><kbd>⌘ K</kbd>
    </button>
    <nav class="sidebar-nav" aria-label="交付平台功能">
      <button v-for="item in navItems" :key="item.id" :data-section="item.id" :class="{ active: activeSection === item.id }" @click="$emit('navigate', item.id)">
        <component :is="item.icon" :size="17" /> {{ item.label }}
      </button>
    </nav>
    <section class="project-menu" aria-label="项目">
      <div class="project-menu-header">
        <button class="project-menu-title" data-section="projects" @click="projectMenuOpen = !projectMenuOpen; $emit('navigate', 'projects')">
          项目 <ChevronDown :size="14" :class="{ flipped: projectMenuOpen }" />
        </button>
        <span><button class="project-header-action" aria-label="项目更多操作"><Ellipsis :size="16" /></button><button class="project-header-action" aria-label="在项目中创建 Agent" @click="$emit('new')"><Plus :size="16" /></button></span>
      </div>
      <div v-if="projectMenuOpen" class="project-menu-list">
        <article v-for="project in visibleProjects" :key="project.id" class="sidebar-project">
          <button class="sidebar-project-title" @click="toggleProject(project.id)">
            <ChevronRight :size="14" :class="{ expanded: expandedProjectIds.includes(project.id) }" /><Folder :size="15" /><span>{{ project.name }}</span>
          </button>
          <div v-if="expandedProjectIds.includes(project.id)" class="sidebar-project-agents">
            <button v-for="agent in agentsForProject(project)" :key="agent.id" :class="{ active: activeAgentId === agent.id && activeSection === 'chat' }" @click="$emit('openAgent', agent)">
              <span class="agent-rail" :class="agent.status"></span><span>{{ agent.name }}</span><small>{{ agent.version }}</small>
            </button>
            <button class="add-project-agent" @click="$emit('newInProject', project)"><Plus :size="13" /> 在此项目中新建 Agent</button>
          </div>
        </article>
      </div>
    </section>
    <section class="recent-agent-chats" aria-label="最近 Agent 对话">
      <h2><Sparkles :size="13" /> 最近对话</h2>
      <button v-for="activity in recentActivities.slice(0, 4)" :key="activity.id" class="recent-agent-item" @click="$emit('openActivity', activity)">
        <MessageCircle :size="14" /><span><strong>{{ activity.title }}</strong><small>{{ activity.summary }}</small></span>
      </button>
    </section>
    <div class="sidebar-footer">
      <button class="settings-row" data-section="settings" :class="{ active: activeSection === 'settings' }" @click="$emit('navigate', 'settings')">
        <span class="avatar">梁</span><span class="account-copy"><strong>梁产品</strong><small>产品工作区</small></span><Settings :size="17" />
      </button>
    </div>
  </aside>
</template>
