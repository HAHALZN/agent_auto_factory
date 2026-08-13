<script setup lang="ts">
import { storeToRefs } from 'pinia'
import { computed, onMounted, ref } from 'vue'

import HumanGateTask from '../components/v5/HumanGateTask.vue'
import HumanWorkTask from '../components/v5/HumanWorkTask.vue'
import { useHumanTasksStore } from '../stores/human-tasks'
import type { HumanTaskV5 } from '../v5/contracts'

const tasks = useHumanTasksStore()
const { available, mine, selected, busy, error } = storeToRefs(tasks)
const tab = ref<'available' | 'mine'>('available')
const visibleTasks = computed(() => tab.value === 'available' ? available.value : mine.value)

onMounted(() => void tasks.load())

function title(task: HumanTaskV5): string {
  if (task.kind === 'GATE_DECISION') return String(task.request.title ?? task.gate_id ?? 'Human Gate')
  return String(task.request.instructions ?? task.action_id ?? 'Action Work')
}
</script>

<template>
  <section class="human-tasks-page" data-page="human-tasks" data-contract-version="v5">
    <header><div><p>V5 Human Task Center</p><h1>人工任务池</h1><span>Action 工作与 HUMAN_GATE 决策是两类独立任务；领取时不指定具体执行者。</span></div><button :disabled="busy" @click="tasks.load">刷新</button></header>
    <div class="task-layout">
      <aside class="task-queue">
        <nav><button :class="{ active: tab === 'available' }" @click="tab = 'available'">待领取 {{ available.length }}</button><button :class="{ active: tab === 'mine' }" @click="tab = 'mine'">我的任务 {{ mine.length }}</button></nav>
        <p v-if="error" class="task-error">{{ error }}</p>
        <button v-for="task in visibleTasks" :key="task.id" class="task-card" :class="{ selected: selected?.id === task.id }" :data-task-kind="task.kind" @click="selected = task">
          <span>{{ task.kind === 'GATE_DECISION' ? 'HUMAN GATE' : 'ACTION WORK' }} · {{ task.status }}</span><strong>{{ title(task) }}</strong><small>{{ task.stage_id }} · {{ task.deadline_at ? new Date(task.deadline_at).toLocaleString() : '无截止时间' }}</small>
        </button>
        <p v-if="!busy && !visibleTasks.length" class="task-empty">当前没有任务</p>
      </aside>
      <main v-if="selected" class="task-detail">
        <header><div><small>Run {{ selected.run_id.slice(0, 8) }} · Stage {{ selected.stage_id }}</small><h2>{{ title(selected) }}</h2></div><span>v{{ selected.version }}</span></header>
        <HumanWorkTask v-if="selected.kind === 'ACTION_WORK'" :task="selected" :busy="busy" @claim="tasks.claim(selected)" @submit="tasks.submitAction(selected, $event)" />
        <HumanGateTask v-else :task="selected" :busy="busy" @claim="tasks.claim(selected)" @decide="tasks.decideGate(selected, $event)" />
      </main>
      <main v-else class="task-placeholder">选择 Action Work 或 HUMAN_GATE 查看 Snapshot 锁定的任务内容</main>
    </div>
  </section>
</template>

<style scoped>
.human-tasks-page{height:100%;display:flex;flex-direction:column;background:#f7f7f5}.human-tasks-page>header{min-height:78px;display:flex;align-items:center;justify-content:space-between;padding:12px 24px;border-bottom:1px solid var(--line);background:#fff}.human-tasks-page>header p{color:var(--blue);font-size:10px;font-weight:650;text-transform:uppercase}.human-tasks-page>header h1{font-size:20px}.human-tasks-page>header span{color:var(--muted);font-size:11px}.human-tasks-page button{padding:7px 11px;border:1px solid var(--line);border-radius:8px;background:#fff}.task-layout{flex:1;min-height:0;display:grid;grid-template-columns:330px 1fr}.task-queue{overflow:auto;padding:14px;border-right:1px solid var(--line);background:#fcfcfb}.task-queue nav{display:grid;grid-template-columns:1fr 1fr;gap:5px;margin-bottom:12px}.task-queue nav .active{color:#1768c5;border-color:#b9d5f5;background:#eef6ff}.task-card{width:100%;display:flex!important;flex-direction:column;align-items:flex-start;gap:5px;margin-bottom:8px;text-align:left}.task-card.selected{border-color:#74a9df;box-shadow:0 0 0 2px #e7f2ff}.task-card[data-task-kind="GATE_DECISION"]{border-left:3px solid #c39135}.task-card>span{color:#9a651c;font-size:9px}.task-card strong{font-size:12px}.task-card small,.task-detail>header small{color:var(--muted);font-size:9px}.task-detail{overflow:auto;padding:24px;max-width:980px}.task-detail>header{display:flex;justify-content:space-between;margin-bottom:16px}.task-detail h2{margin-top:3px;font-size:19px}.task-error{color:#ae3e36;font-size:10px}.task-empty,.task-placeholder{display:grid;place-items:center;color:var(--faint);font-size:11px}@media(max-width:700px){.task-layout{grid-template-columns:1fr}.task-queue{max-height:40vh;border-right:0;border-bottom:1px solid var(--line)}}
</style>
