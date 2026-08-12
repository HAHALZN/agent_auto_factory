<script setup lang="ts">
import { Bot, MoreHorizontal, PanelRightClose, PanelRightOpen, Sparkles } from 'lucide-vue-next'
import { storeToRefs } from 'pinia'
import { computed, nextTick, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'

import { useAgentCreationStore } from '../../stores/agent-creation'
import ClarificationCard from './ClarificationCard.vue'
import PlanReviewCard from './PlanReviewCard.vue'
import PromptComposer from './PromptComposer.vue'

defineProps<{ mode: 'welcome' | 'builder'; featureOpen: boolean; projectName: string }>()
defineEmits<{ toggleFeature: [event: MouseEvent]; openTest: [] }>()
const creation = useAgentCreationStore()
const { t } = useI18n()
const { session, composerDraft, busy, error, pendingUserMessage, streamingReply, streamingStage } = storeToRefs(creation)
const threadEl = ref<HTMLElement | null>(null)
const designStatus = computed(() => {
  if (session.value?.release) return t('creation.status.released')
  if (session.value?.draft) return t('creation.status.formalWorkflow')
  if (session.value?.solution?.plan_review) return t('creation.status.awaitingPlan')
  return t('creation.status.analyzing')
})

async function scrollBottom(): Promise<void> {
  await nextTick()
  // Streaming replies can update several times per second. An immediate scroll
  // avoids queuing smooth-scroll animations and guarantees the latest content
  // stays visible when a turn completes.
  threadEl.value?.scrollTo({ top: threadEl.value.scrollHeight, behavior: 'auto' })
}

watch(
  [() => session.value?.messages.length, pendingUserMessage, streamingReply, streamingStage],
  () => void scrollBottom(),
  { flush: 'post' },
)
</script>

<template>
  <section class="chat-workspace" :class="{ 'welcome-mode': mode === 'welcome' }">
    <header v-if="mode === 'builder'" class="chat-header">
      <div class="chat-project-title"><strong>{{ projectName }}</strong><span class="status-dot"></span><small>{{ designStatus }}</small></div>
      <button class="icon-button" :aria-label="featureOpen ? t('creation.collapseDesign') : t('creation.expandDesign')" @click="$emit('toggleFeature', $event)"><PanelRightClose v-if="featureOpen" :size="18" /><PanelRightOpen v-else :size="18" /></button>
      <button class="icon-button" :aria-label="t('creation.conversationSettings')"><MoreHorizontal :size="18" /></button>
    </header>
    <template v-if="mode === 'welcome'">
      <div class="welcome-center"><div class="pami-orb"><Sparkles :size="26" /></div><h1>{{ t('creation.todayPrompt') }}</h1><p>{{ t('creation.welcomeDescription') }}</p></div>
      <button class="welcome-design-toggle" :aria-label="featureOpen ? t('creation.collapseDesign') : t('creation.expandDesign')" @click="$emit('toggleFeature', $event)">
        <PanelRightClose v-if="featureOpen" :size="16" /><PanelRightOpen v-else :size="16" />
        {{ featureOpen ? t('creation.collapseDesign') : t('creation.expandDesign') }}
      </button>
      <PromptComposer v-model="composerDraft" :busy="busy" @submit="creation.sendMessage" @stop="creation.stopTurn" />
    </template>
    <template v-else>
      <div ref="threadEl" class="message-thread" aria-live="polite">
        <div v-for="message in session?.messages ?? []" :key="message.id" class="message-row" :class="message.role">
          <div v-if="message.role === 'assistant'" class="assistant-avatar"><Bot :size="17" /></div><div class="message-content"><p>{{ message.content }}</p></div>
        </div>
        <div v-if="pendingUserMessage" class="message-row user"><div class="message-content"><p>{{ pendingUserMessage }}</p></div></div>
        <div v-if="busy && (streamingReply || streamingStage)" class="message-row assistant"><div class="assistant-avatar"><Bot :size="17" /></div><div class="message-content"><p v-if="streamingReply">{{ streamingReply }}</p><div v-else class="thinking"><span></span><span></span><span></span>{{ streamingStage }}</div></div></div>
        <div v-if="session?.solution?.plan_review" class="message-row assistant plan-message"><div class="assistant-avatar"><Bot :size="17" /></div><div class="message-content"><PlanReviewCard :review="session.solution.plan_review" :status="session.solution.status" :busy="busy" @confirm="creation.confirmPlan" /></div></div>
        <div v-if="session?.decision_bundle" class="message-row assistant decision-message"><div class="assistant-avatar"><Bot :size="17" /></div><div class="message-content"><ClarificationCard :bundle="session.decision_bundle" :busy="busy" @submit="creation.submitDecisionBundle" /></div></div>
      </div>
      <div v-if="error" class="chat-error" role="alert">{{ error }}</div>
      <PromptComposer v-model="composerDraft" compact :busy="busy" @submit="creation.sendMessage" @stop="creation.stopTurn" />
    </template>
  </section>
</template>
