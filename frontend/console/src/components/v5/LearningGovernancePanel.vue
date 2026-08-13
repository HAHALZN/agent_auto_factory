<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { HttpV5ConsoleApi } from '../../v5/api'
import type { PromotionEvaluation, ReferenceDataset, ReferenceDatasetExportV5 } from '../../v5/contracts'

const client = new HttpV5ConsoleApi()
const datasets = ref<ReferenceDataset[]>([])
const exported = ref<ReferenceDatasetExportV5 | null>(null)
const promotionId = ref('')
const promotion = ref<PromotionEvaluation | null>(null)
const busy = ref(false)
const error = ref('')

async function load(): Promise<void> {
  busy.value = true
  error.value = ''
  try { datasets.value = await client.listReferenceDatasets() }
  catch (cause) { error.value = cause instanceof Error ? cause.message : '数据集加载失败' }
  finally { busy.value = false }
}

async function inspect(dataset: ReferenceDataset): Promise<void> {
  busy.value = true
  try { exported.value = await client.exportReferenceDataset(dataset.id, dataset.version) }
  catch (cause) { error.value = cause instanceof Error ? cause.message : '数据集导出失败' }
  finally { busy.value = false }
}

async function inspectPromotion(): Promise<void> {
  if (!promotionId.value) return
  busy.value = true
  try { promotion.value = await client.getPromotionEvaluation(promotionId.value) }
  catch (cause) { error.value = cause instanceof Error ? cause.message : '晋级评估加载失败' }
  finally { busy.value = false }
}

onMounted(() => void load())
</script>

<template>
  <section class="learning" data-v5-learning-governance>
    <header><div><p>PROGRESSIVE AUTOMATION</p><h2>学习与晋级治理</h2><span>Reference 永不训练；Gold 必须经独立双审/裁决。晋级只产生新 Binding/Release。</span></div><button :disabled="busy" @click="load">刷新</button></header>
    <p v-if="error" class="error">{{ error }}</p>
    <div class="learning-grid">
      <section><h3>不可变 Reference Datasets</h3><article v-for="dataset in datasets" :key="`${dataset.id}:${dataset.version}`"><div><strong>{{ dataset.dataset_key }}</strong><span>{{ dataset.kind }} · {{ dataset.status }}</span></div><small>v{{ dataset.version }} · {{ dataset.content_sha256.slice(0, 12) }} · {{ dataset.item_hashes.length }} items</small><button @click="inspect(dataset)">核对精确导出</button></article><p v-if="!datasets.length">尚无数据集版本</p></section>
      <section><h3>精确版本证据</h3><pre v-if="exported">{{ JSON.stringify(exported, null, 2) }}</pre><p v-else>选择数据集以核对 id、version、hash 与有序 item hash。</p></section>
      <section><h3>Promotion Evaluation</h3><div class="lookup"><input v-model="promotionId" placeholder="evaluation id" /><button :disabled="busy" @click="inspectPromotion">查询</button></div><pre v-if="promotion">{{ JSON.stringify(promotion, null, 2) }}</pre><p v-else>OFFLINE → SHADOW → ASSISTED → ACTIVE；失败或漂移不静默回退。</p></section>
    </div>
  </section>
</template>

<style scoped>
.learning{display:grid;gap:14px;padding:22px;overflow:auto}.learning>header{display:flex;justify-content:space-between;gap:20px}.learning>header p{font-size:9px;color:var(--blue);font-weight:700}.learning>header span,.learning p,.learning small{font-size:10px;color:var(--muted)}.learning button,.learning input{padding:7px 10px;border:1px solid var(--line);border-radius:8px;background:#fff}.learning-grid{display:grid;grid-template-columns:1.2fr 1fr 1fr;gap:12px}.learning-grid>section{min-width:0;padding:14px;border:1px solid var(--line);border-radius:10px;background:#fff}.learning h3{font-size:12px}.learning article{display:grid;gap:6px;padding:10px 0;border-bottom:1px solid var(--line)}.learning article div{display:flex;justify-content:space-between}.learning article span{font-size:9px;color:#8a5a18}.learning article button{justify-self:start}.learning pre{max-height:460px;overflow:auto;white-space:pre-wrap;font-size:9px}.lookup{display:flex;gap:6px;margin:10px 0}.lookup input{min-width:0;flex:1}.error{color:#a43d35!important}@media(max-width:900px){.learning-grid{grid-template-columns:1fr}}
</style>
