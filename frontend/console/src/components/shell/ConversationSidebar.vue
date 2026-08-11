<script setup lang="ts">
import {
  Bot,
  Braces,
  ClipboardList,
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
import { useI18n } from 'vue-i18n'

import type { ActivityAsset, AgentAsset, ProjectAsset } from '../../mock/assets'
import LocaleSwitcher from './LocaleSwitcher.vue'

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
const { t } = useI18n()
const navItems = computed(() => [
  { id: 'my-agents', label: t('navigation.myAgents'), icon: Bot },
  { id: 'templates', label: t('navigation.templates'), icon: Sparkles },
  { id: 'capabilities', label: t('navigation.capabilities'), icon: Braces },
  { id: 'human-tasks', label: t('navigation.humanTasks'), icon: ClipboardList },
])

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
  <aside class="sidebar delivery-sidebar" :aria-label="t('navigation.main')">
    <div class="sidebar-header">
      <button class="brand" :aria-label="t('navigation.backToCreation')" @click="$emit('new')">
        <span class="brand-mark">P</span><span class="brand-name">PAMI</span>
      </button>
      <span class="workspace-label">{{ t('navigation.workspace') }}</span>
    </div>
    <button class="new-agent-button" :class="{ active: activeSection === 'chat' }" data-section="chat" @click="$emit('new')">
      <MessageSquarePlus :size="17" /><span>{{ t('navigation.newAgent') }}</span><kbd>⌘ K</kbd>
    </button>
    <nav class="sidebar-nav" :aria-label="t('navigation.features')">
      <button v-for="item in navItems" :key="item.id" :data-section="item.id" :class="{ active: activeSection === item.id }" @click="$emit('navigate', item.id)">
        <component :is="item.icon" :size="17" /> {{ item.label }}
      </button>
    </nav>
    <section class="project-menu" :aria-label="t('navigation.projects')">
      <div class="project-menu-header">
        <button class="project-menu-title" data-section="projects" @click="projectMenuOpen = !projectMenuOpen; $emit('navigate', 'projects')">
          {{ t('navigation.projects') }} <ChevronDown :size="14" :class="{ flipped: projectMenuOpen }" />
        </button>
        <span><button class="project-header-action" :aria-label="t('navigation.projectMore')"><Ellipsis :size="16" /></button><button class="project-header-action" :aria-label="t('navigation.createInProject')" @click="$emit('new')"><Plus :size="16" /></button></span>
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
            <button class="add-project-agent" @click="$emit('newInProject', project)"><Plus :size="13" /> {{ t('navigation.newInProject') }}</button>
          </div>
        </article>
      </div>
    </section>
    <section class="recent-agent-chats" :aria-label="t('navigation.recentConversations')">
      <h2><Sparkles :size="13" /> {{ t('navigation.recentConversations') }}</h2>
      <button v-for="activity in recentActivities.slice(0, 4)" :key="activity.id" class="recent-agent-item" @click="$emit('openActivity', activity)">
        <MessageCircle :size="14" /><span><strong>{{ activity.title }}</strong><small>{{ activity.summary }}</small></span>
      </button>
    </section>
    <div class="sidebar-footer">
      <LocaleSwitcher />
      <button class="settings-row" data-section="settings" :class="{ active: activeSection === 'settings' }" @click="$emit('navigate', 'settings')">
        <span class="avatar">梁</span><span class="account-copy"><strong>梁产品</strong><small>{{ t('navigation.productWorkspace') }}</small></span><Settings :size="17" />
      </button>
    </div>
  </aside>
</template>
