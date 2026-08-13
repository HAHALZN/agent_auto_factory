<script setup lang="ts">
import { computed } from 'vue'

import { groupPatchDiff } from '../../adapters/v5-diff'
import type { WorkflowCandidateView } from '../../v5/contracts'

const props = defineProps<{ candidate: WorkflowCandidateView; canConfirm: boolean; busy?: boolean; stale?: boolean }>()
defineEmits<{ confirm: [] }>()
const groups = computed(() => groupPatchDiff(props.candidate))
</script>

<template>
  <section class="patch-diff" data-v5-patch-diff>
    <header><div><small>HASH-BOUND CANDIDATE</small><h2>Patch 差异</h2></div><span>base r{{ candidate.pending_patch.base_revision }}</span></header>
    <p v-if="stale" class="error">候选已过期，请重新加载后确认。</p>
    <section v-for="group in groups" :key="group.kind"><h3>{{ group.kind }}</h3><article v-for="(operation, index) in group.operations" :key="`${operation.path}:${index}`"><code>{{ operation.op }}</code><strong>{{ operation.path }}</strong><pre v-if="operation.value !== null">{{ JSON.stringify(operation.value, null, 2) }}</pre></article></section>
    <ul v-if="candidate.validation_report.issues?.length"><li v-for="issue in candidate.validation_report.issues" :key="`${issue.path}:${issue.code}`" :class="issue.severity.toLowerCase()">{{ issue.path }} · {{ issue.message }}</li></ul>
    <footer><code>{{ candidate.content_hash.slice(0, 12) }}</code><button data-confirm-patch :disabled="!canConfirm || busy" @click="$emit('confirm')">确认并创建不可变 Revision</button></footer>
  </section>
</template>

<style scoped>
.patch-diff{display:grid;gap:10px;padding:16px}.patch-diff>header,.patch-diff footer{display:flex;align-items:center;justify-content:space-between}.patch-diff small{font-size:9px;color:var(--blue)}.patch-diff>section{padding:10px;border:1px solid var(--line);border-radius:9px;background:#fff}.patch-diff h3{font-size:10px}.patch-diff article{display:grid;grid-template-columns:auto 1fr;gap:8px;padding:6px 0}.patch-diff article code,.patch-diff li{font-size:9px}.patch-diff pre{grid-column:1/-1;max-height:120px;overflow:auto}.patch-diff button{padding:8px 12px;border:0;border-radius:8px;background:#1768c5;color:#fff}.patch-diff button:disabled{opacity:.45}.error,.patch-diff li.error{color:#a43d35}
</style>
