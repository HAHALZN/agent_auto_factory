<script setup lang="ts">
// @ts-nocheck -- Direct visual port from producprototype; typed boundaries live in page wrappers.
import { computed, ref, watch } from 'vue'
import {
  ArrowLeft,
  Check,
  ChevronRight,
  CircleAlert,
  Clock3,
  Database,
  FileText,
  Filter,
  History,
  Play,
  Search,
} from 'lucide-vue-next'

const props = defineProps({ app: { type: Object, default: null }, initialRunId: { type: String, default: null } })
const emit = defineEmits(['back', 'chat'])

const filter = ref('all')
const selectedRun = ref(null)
const runs = ref([
  { id: 'run-0728', startedAt: '今天 08:00', trigger: '定时触发', status: 'success', duration: '11.0 秒', result: '检索 126 篇 · 收录 16 篇', source: 'PubMed', steps: [
    ['搜索 PubMed', '已检索 126 篇最新论文', '1.4 秒'], ['相关性分析', '筛选出 18 篇高相关论文', '2.8 秒'], ['获取论文全文', '成功获取 16 篇全文', '1.7 秒'], ['生成结构化摘要', '已生成 16 份摘要', '4.2 秒'], ['知识沉淀', '已收录 16 篇文献', '0.8 秒'],
  ] },
  { id: 'run-0727', startedAt: '昨天 08:00', trigger: '定时触发', status: 'success', duration: '9.6 秒', result: '检索 104 篇 · 收录 11 篇', source: 'PubMed', steps: [
    ['搜索 PubMed', '已检索 104 篇最新论文', '1.2 秒'], ['相关性分析', '筛选出 13 篇高相关论文', '2.5 秒'], ['生成结构化摘要', '已生成 11 份摘要', '4.9 秒'], ['知识沉淀', '已收录 11 篇文献', '1.0 秒'],
  ] },
  { id: 'run-0726', startedAt: '7 月 26 日 08:00', trigger: '定时触发', status: 'failed', duration: '3.2 秒', result: 'PDF 下载服务未响应', source: 'PubMed', steps: [
    ['搜索 PubMed', '已检索 118 篇最新论文', '1.3 秒'], ['相关性分析', '筛选出 20 篇高相关论文', '1.9 秒'], ['获取论文全文', '下载服务未响应，已停止运行', '—'],
  ] },
  { id: 'run-0725', startedAt: '7 月 25 日 16:42', trigger: '手动运行', status: 'success', duration: '8.7 秒', result: '检索 48 篇 · 收录 7 篇', source: 'PubMed', steps: [
    ['搜索 PubMed', '已检索 48 篇主题论文', '1.1 秒'], ['相关性分析', '筛选出 7 篇高相关论文', '2.1 秒'], ['生成结构化摘要', '已生成 7 份摘要', '4.8 秒'], ['知识沉淀', '已收录 7 篇文献', '0.7 秒'],
  ] },
])

const visibleRuns = computed(() => filter.value === 'all' ? runs.value : runs.value.filter((run) => run.status === filter.value))
const appName = computed(() => props.app?.name || '医学文献助手')

watch(
  () => props.initialRunId,
  (runId) => {
    selectedRun.value = runs.value.find((run) => run.id === runId) || null
  },
  { immediate: true },
)
</script>

<template>
  <section class="content-page run-records-page">
    <header class="content-page-header records-header">
      <div>
        <button class="back-link" @click="$emit('back')"><ArrowLeft :size="16" /> 返回我的 Agent</button>
        <p class="eyebrow">{{ appName }}</p>
        <h1>运行记录</h1>
        <p>查看每次执行的过程、结果与异常原因。</p>
      </div>
      <button class="primary-button"><Play :size="15" fill="currentColor" /> 立即运行</button>
    </header>

    <div class="records-stat-row">
      <span><History :size="15" /> 最近 30 天共 {{ runs.length }} 次运行</span>
      <span><Check :size="15" /> {{ runs.filter((run) => run.status === 'success').length }} 次成功</span>
      <span><CircleAlert :size="15" /> {{ runs.filter((run) => run.status === 'failed').length }} 次异常</span>
    </div>

    <div class="run-records-layout">
      <div class="run-list-panel">
        <div class="run-list-head">
          <div class="record-filters" role="tablist">
            <button :class="{ active: filter === 'all' }" @click="filter = 'all'">全部</button>
            <button :class="{ active: filter === 'success' }" @click="filter = 'success'">成功</button>
            <button :class="{ active: filter === 'failed' }" @click="filter = 'failed'">异常</button>
          </div>
          <button class="icon-button" aria-label="筛选记录"><Filter :size="17" /></button>
        </div>

        <article v-for="run in visibleRuns" :key="run.id" class="run-record" :class="{ selected: selectedRun?.id === run.id }" @click="selectedRun = run">
          <span class="run-record-status" :class="run.status"><Check v-if="run.status === 'success'" :size="14" /><CircleAlert v-else :size="14" /></span>
          <div class="run-record-main"><strong>{{ run.startedAt }}</strong><span>{{ run.trigger }} · {{ run.result }}</span></div>
          <div class="run-record-end"><span>{{ run.duration }}</span><ChevronRight :size="16" /></div>
        </article>
        <p v-if="!visibleRuns.length" class="empty-runs">没有符合条件的运行记录</p>
      </div>

      <aside class="run-detail-panel" :class="{ empty: !selectedRun }">
        <template v-if="selectedRun">
          <header class="run-detail-head">
            <div><p>{{ selectedRun.startedAt }}</p><h2>本次运行详情</h2></div>
            <span class="detail-state" :class="selectedRun.status">{{ selectedRun.status === 'success' ? '运行成功' : '运行异常' }}</span>
          </header>
          <div class="run-detail-meta"><span><Clock3 :size="14" /> {{ selectedRun.duration }}</span><span><Search :size="14" /> {{ selectedRun.source }}</span><span><Play :size="14" /> {{ selectedRun.trigger }}</span></div>
          <div class="run-timeline">
            <h3>执行过程</h3>
            <div v-for="(step, index) in selectedRun.steps" :key="step[0]" class="timeline-step" :class="{ failed: selectedRun.status === 'failed' && index === selectedRun.steps.length - 1 }">
              <span class="timeline-dot"><Check v-if="!(selectedRun.status === 'failed' && index === selectedRun.steps.length - 1)" :size="11" /><CircleAlert v-else :size="11" /></span>
              <div><strong>{{ step[0] }}</strong><p>{{ step[1] }}</p></div><small>{{ step[2] }}</small>
            </div>
          </div>
          <div class="run-result-box"><Database :size="18" /><div><strong>{{ selectedRun.status === 'success' ? '本次结果已完成沉淀' : '本次未写入知识沉淀' }}</strong><p>{{ selectedRun.status === 'success' ? '可在后续知识沉淀功能中查看本次收录内容。' : '修复后可重新运行该工作流。' }}</p></div><FileText v-if="selectedRun.status === 'success'" :size="17" /></div>
          <button class="result-chat-link" @click="$emit('chat', { name: appName })">去应用对话 <ChevronRight :size="15" /></button>
        </template>
        <div v-else class="run-detail-empty"><History :size="28" /><p>选择一条运行记录<br />查看完整执行过程</p></div>
      </aside>
    </div>
  </section>
</template>
