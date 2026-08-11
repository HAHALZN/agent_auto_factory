<script setup lang="ts">
import { storeToRefs } from 'pinia'
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import ChatWorkspace from '../components/conversation/ChatWorkspace.vue'
import AgentDesignPanel from '../components/workflow/AgentDesignPanel.vue'
import { useAgentCreationStore } from '../stores/agent-creation'

const creation = useAgentCreationStore()
const { t } = useI18n()
const { session } = storeToRefs(creation)
const featureOpen = ref(true)
const narrowViewport = ref(false)
const featureButton = ref<HTMLButtonElement | null>(null)
const mode = computed<'welcome' | 'builder'>(() => session.value ? 'builder' : 'welcome')
const projectName = computed(() => session.value?.solution?.name ?? t('creation.newAgent'))
const showWorkflow = computed(() => Boolean(
  session.value?.solution?.status === 'CONFIRMED' && session.value?.draft,
))

const planningOpen = computed(() => featureOpen.value)
let mediaQuery: MediaQueryList | null = null

function updateViewport(event?: MediaQueryListEvent): void {
  narrowViewport.value = event?.matches ?? mediaQuery?.matches ?? false
  featureOpen.value = !narrowViewport.value
}

function toggleFeature(event?: MouseEvent): void {
  featureButton.value = event?.currentTarget as HTMLButtonElement ?? null
  featureOpen.value = !featureOpen.value
}

async function closeFeature(): Promise<void> {
  featureOpen.value = false
  await nextTick()
  featureButton.value?.focus()
}

function onKeydown(event: KeyboardEvent): void {
  if (event.key === 'Escape' && narrowViewport.value && featureOpen.value) void closeFeature()
}

onMounted(() => {
  if (!window.matchMedia) return
  mediaQuery = window.matchMedia('(max-width: 780px)')
  updateViewport()
  mediaQuery.addEventListener('change', updateViewport)
  window.addEventListener('keydown', onKeydown)
})

onBeforeUnmount(() => {
  mediaQuery?.removeEventListener('change', updateViewport)
  window.removeEventListener('keydown', onKeydown)
})
</script>

<template>
  <section class="workspace" :class="{ 'is-split': planningOpen && !narrowViewport }" data-page="chat">
    <ChatWorkspace
      :mode="mode"
      :feature-open="featureOpen"
      :project-name="projectName"
      @toggle-feature="toggleFeature"
    />
    <Transition v-if="planningOpen && !narrowViewport" name="panel" mode="out-in">
      <slot v-if="showWorkflow" name="workflow" />
      <AgentDesignPanel v-else :session="session" />
    </Transition>
    <template v-if="narrowViewport">
      <Transition name="scrim"><button v-if="planningOpen" class="planning-scrim" :aria-label="t('creation.collapseDesign')" @click="closeFeature" /></Transition>
      <Transition name="drawer">
        <aside v-if="planningOpen" class="planning-drawer" role="dialog" aria-modal="true" :aria-label="t('creation.design.ariaLabel')">
          <header class="planning-drawer-header"><strong>{{ t('creation.design.ariaLabel') }}</strong><button class="icon-button" :aria-label="t('creation.collapseDesign')" @click="closeFeature">×</button></header>
          <slot v-if="showWorkflow" name="workflow" />
          <AgentDesignPanel v-else :session="session" />
        </aside>
      </Transition>
    </template>
  </section>
</template>
