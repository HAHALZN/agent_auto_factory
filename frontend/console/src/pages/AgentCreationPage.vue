<script setup lang="ts">
import { storeToRefs } from 'pinia'
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'

import ChatWorkspace from '../components/conversation/ChatWorkspace.vue'
import AgentDesignPanel from '../components/workflow/AgentDesignPanel.vue'
import { useAgentCreationStore } from '../stores/agent-creation'

const creation = useAgentCreationStore()
const { t } = useI18n()
const { session } = storeToRefs(creation)
const featureOpen = ref(false)
const mode = computed<'welcome' | 'builder'>(() => session.value ? 'builder' : 'welcome')
const projectName = computed(() => session.value?.solution?.name ?? t('creation.newAgent'))
const showWorkflow = computed(() => Boolean(
  session.value?.solution?.status === 'CONFIRMED' && session.value?.draft,
))

watch(() => session.value?.id, (id) => { if (id) featureOpen.value = true }, { immediate: true })
watch(() => session.value?.draft?.id, (id) => { if (id) featureOpen.value = true })
</script>

<template>
  <section class="workspace" :class="{ 'is-split': mode === 'builder' && featureOpen }" data-page="chat">
    <ChatWorkspace
      :mode="mode"
      :feature-open="featureOpen"
      :project-name="projectName"
      @toggle-feature="featureOpen = !featureOpen"
    />
    <Transition v-if="featureOpen && session" name="panel" mode="out-in">
      <slot v-if="showWorkflow" name="workflow" />
      <AgentDesignPanel v-else :session="session" />
    </Transition>
  </section>
</template>
