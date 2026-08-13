<script setup lang="ts">
import { computed } from 'vue'

import type { WorkflowBuildReview } from '../../v5/contracts'
import CoverageBadge from './CoverageBadge.vue'

const props = defineProps<{ review: WorkflowBuildReview; candidateStatus?: string; busy?: boolean }>()
defineEmits<{ confirm: [] }>()
const blocked = computed(() => props.review.blocking_errors.length > 0 || props.review.actions.some((item) => item.coverage === 'POLICY_BLOCKED' || item.coverage === 'GAP'))
</script>

<template>
  <section class="build-review" data-v5-build-review>
    <header><div><small>EXECUTION PLAN REVIEW</small><h2>执行覆盖</h2></div><CoverageBadge :coverage="review.execution_coverage === 'HUMAN_ONLY' ? 'HUMAN_COVERED' : review.execution_coverage" /></header>
    <article v-for="action in review.actions" :key="`${action.stage_id}:${action.action_id}`">
      <div><strong>{{ action.action_id }}</strong><small>{{ action.stage_id }} · Contract {{ action.action_contract_ref.content_sha256.slice(0, 10) }}</small></div><CoverageBadge :coverage="action.coverage" :strategy="action.proposal.strategy" />
      <p>{{ action.proposal.strategy }} · Human {{ action.proposal.human_template_ref?.id ?? 'none' }} · {{ action.proposal.capability_binding_refs?.length ?? 0 }} automatic bindings</p>
      <p>Fallback {{ action.proposal.fallback_order?.join(' → ') || 'none' }} · Validators {{ [...action.proposal.action_validator_refs, ...action.proposal.stage_validator_refs].map((item) => `${item.id}@${item.version}`).join(', ') }}</p>
    </article>
    <p v-for="gateId in review.human_gate_ids" :key="gateId" class="gate-note" data-node-kind="HUMAN_GATE">HUMAN_GATE {{ gateId }}：业务决策与分支，不是 HumanProvider Action 工作。</p>
    <ul v-if="review.blocking_errors.length"><li v-for="item in review.blocking_errors" :key="item.message">{{ item.code }} · {{ item.message }}</li></ul>
    <button v-if="candidateStatus !== 'CONFIRMED'" data-confirm-build :disabled="blocked || busy" @click="$emit('confirm')">确认 Execution Binding</button>
    <p v-else class="confirmed">Build Candidate 已确认，可编译不可变 Release。</p>
  </section>
</template>

<style scoped>
.build-review{display:grid;gap:9px}.build-review>header,.build-review article{display:flex;align-items:center;justify-content:space-between;padding:12px;border:1px solid var(--line);border-radius:10px;background:#fff}.build-review article{display:grid;grid-template-columns:1fr auto}.build-review article div{display:grid}.build-review small,.build-review p,.build-review li{font-size:10px;color:var(--muted)}.build-review article p{grid-column:1/-1}.gate-note{padding:10px;background:#fff8e8;border-radius:8px}.build-review>button{justify-self:end;padding:8px 12px;border:0;border-radius:8px;background:#1768c5;color:#fff}.build-review>button:disabled{opacity:.45}.build-review li{color:#a43d35}.confirmed{padding:9px;color:#277243!important;background:#ecf8ef;border-radius:8px}
</style>
