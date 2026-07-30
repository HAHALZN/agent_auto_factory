<script setup lang="ts">
import { storeToRefs } from 'pinia'
import { computed, ref, watch } from 'vue'

import ChatWorkspace from '../components/conversation/ChatWorkspace.vue'
import { useAgentCreationStore } from '../stores/agent-creation'

const creation = useAgentCreationStore()
const { session } = storeToRefs(creation)
const featureOpen = ref(false)
const mode = computed<'welcome' | 'builder'>(() => session.value ? 'builder' : 'welcome')
const projectName = computed(() => session.value?.solution?.name ?? '新建 Agent')
watch(() => session.value?.draft?.id, (id) => { if (id) featureOpen.value = true })
</script>

<template><section class="workspace" :class="{ 'is-split': mode === 'builder' && featureOpen }" data-page="chat"><ChatWorkspace :mode="mode" :feature-open="featureOpen" :project-name="projectName" @toggle-feature="featureOpen = !featureOpen" /><slot v-if="featureOpen && session?.draft" name="workflow" /></section></template>
