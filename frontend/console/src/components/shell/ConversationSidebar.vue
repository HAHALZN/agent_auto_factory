<script setup lang="ts">
import { ClipboardList, Workflow } from 'lucide-vue-next'
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'

import LocaleSwitcher from './LocaleSwitcher.vue'

defineProps<{ activeSection: string }>()
defineEmits<{ navigate: [section: string] }>()

const { t } = useI18n()
const navItems = computed(() => [
  { id: 'v5-workflows', label: t('navigation.v5Workflows'), icon: Workflow },
  { id: 'human-tasks', label: t('navigation.humanTasks'), icon: ClipboardList },
])
</script>

<template>
  <aside class="sidebar delivery-sidebar" :aria-label="t('navigation.main')">
    <div class="sidebar-header">
      <button class="brand" aria-label="V5 Workflow Console" @click="$emit('navigate', 'v5-workflows')">
        <span class="brand-mark">P</span><span class="brand-name">PAMI</span>
      </button>
      <span class="workspace-label">V5 HUMAN-FIRST</span>
    </div>
    <nav class="sidebar-nav" :aria-label="t('navigation.features')">
      <button
        v-for="item in navItems"
        :key="item.id"
        :data-section="item.id"
        :class="{ active: activeSection === item.id }"
        @click="$emit('navigate', item.id)"
      >
        <component :is="item.icon" :size="17" /> {{ item.label }}
      </button>
    </nav>
    <section class="recent-agent-chats v5-cutover-note">
      <h2>IMMUTABLE EXECUTION</h2>
      <p>Revision → Build Candidate → Release → Snapshot → Run</p>
      <p>人工执行、自动执行与辅助建议都受同一 Action Contract 约束。</p>
    </section>
    <div class="sidebar-footer"><LocaleSwitcher /></div>
  </aside>
</template>

<style scoped>
.v5-cutover-note{display:grid;gap:8px;padding:18px;color:var(--muted);font-size:10px;line-height:1.5}.v5-cutover-note h2{color:var(--blue);font-size:9px;letter-spacing:.08em}
</style>
