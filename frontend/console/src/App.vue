<script setup lang="ts">
import { ref } from 'vue'

import ConversationSidebar from './components/shell/ConversationSidebar.vue'
import HumanTasksPage from './pages/HumanTasksPage.vue'
import V5WorkflowPage from './pages/V5WorkflowPage.vue'
import { useSessionStore } from './stores/session'

type Section = 'v5-workflows' | 'human-tasks'

const auth = useSessionStore()
const activeSection = ref<Section>('v5-workflows')

void auth.login()
</script>

<template>
  <main class="app-shell">
    <ConversationSidebar
      :active-section="activeSection"
      @navigate="activeSection = $event as Section"
    />
    <V5WorkflowPage v-if="activeSection === 'v5-workflows'" />
    <HumanTasksPage v-else />
  </main>
</template>
