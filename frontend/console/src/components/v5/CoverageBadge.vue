<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ coverage: string; strategy?: string }>()
const executionMode = computed(() => {
  if (props.coverage === 'GAP' || props.coverage === 'POLICY_BLOCKED') return 'BLOCKED'
  return ({
    HUMAN_PRIMARY: 'HUMAN_ONLY',
    HUMAN_ASSISTED: 'ASSISTED',
    AUTO_WITH_HUMAN_FALLBACK: 'AUTOMATED',
    AGENT_WITH_HUMAN_FALLBACK: 'AGENTIC',
  }[props.strategy ?? ''] ?? props.coverage)
})
const label = computed(() => ({
  HUMAN_ONLY: 'HUMAN ONLY',
  HUMAN_COVERED: 'HUMAN ONLY',
  EXACT_MATCH: 'AUTOMATED',
  ADAPTABLE: 'AUTOMATED',
  COMPOSABLE: 'AUTOMATED',
  GAP: 'BLOCKED',
  POLICY_BLOCKED: 'POLICY BLOCKED',
}[executionMode.value] ?? executionMode.value))
</script>

<template><span class="v5-coverage" :data-coverage="coverage" :data-execution-mode="executionMode">{{ label }}</span></template>

<style scoped>
.v5-coverage{display:inline-flex;padding:3px 7px;border-radius:999px;background:#e9f4ff;color:#1768c5;font-size:10px;font-weight:700;letter-spacing:.04em}.v5-coverage[data-execution-mode="BLOCKED"]{background:#fff0ee;color:#a43d35}
</style>
