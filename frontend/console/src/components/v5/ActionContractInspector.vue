<script setup lang="ts">
import type { ActionContract } from '../../v5/contracts'

defineProps<{ contract: ActionContract }>()
</script>

<template>
  <article class="contract" data-v5-action-contract>
    <header><p>Action Contract</p><h3>{{ contract.name }}</h3><span>{{ contract.objective }}</span></header>
    <section><h4>输入 / Input</h4><pre>{{ JSON.stringify(contract.input_schema, null, 2) }}</pre></section>
    <section><h4>标准输出 / Standard output</h4><pre>{{ JSON.stringify(contract.standard_output_schema, null, 2) }}</pre></section>
    <section><h4>验收规则 / Acceptance</h4><ul><li v-for="item in contract.acceptance" :key="item.id">{{ item.description }}</li></ul></section>
    <section><h4>失败语义 / Failure semantics</h4><ul><li v-for="item in contract.failure_semantics" :key="item">{{ item }}</li></ul></section>
    <section><h4>数据分类 / Data</h4><p>{{ contract.data_classification }}</p><p>{{ contract.risk_tags?.join(' · ') || 'No risk tags' }}</p></section>
  </article>
</template>

<style scoped>
.contract{display:grid;gap:10px}.contract header span,.contract p,.contract li{font-size:11px;color:var(--muted)}.contract section{padding:12px;border:1px solid var(--line);border-radius:9px;background:#fff}.contract h4{margin-bottom:6px;font-size:11px}.contract pre{max-height:160px;overflow:auto;font-size:10px;background:var(--fill);padding:8px}
</style>
