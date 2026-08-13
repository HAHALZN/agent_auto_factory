<script setup lang="ts">
import { computed, ref } from 'vue'

import type { HumanTaskV5 } from '../../v5/contracts'

const props = defineProps<{ task: HumanTaskV5; busy?: boolean }>()
defineEmits<{ claim: []; decide: [route: string] }>()
const route = ref('')
const routes = computed(() => Array.isArray(props.task.request.routes) ? props.task.request.routes.map(String) : [])
</script>

<template>
  <article class="v5-gate" data-task-kind="GATE_DECISION">
    <header><span>HUMAN GATE</span><strong>{{ task.request.title ?? task.gate_id }}</strong><small>{{ task.status }}</small></header>
    <p>{{ task.request.instructions }}</p>
    <button v-if="task.status === 'AVAILABLE'" :disabled="busy" @click="$emit('claim')">领取决策</button>
    <fieldset v-else-if="task.status === 'CLAIMED'"><legend>选择业务分支</legend><label v-for="item in routes" :key="item"><input v-model="route" type="radio" :value="item" />{{ item }}</label><button :disabled="!route || busy" @click="$emit('decide', route)">确认分支</button></fieldset>
  </article>
</template>

<style scoped>
.v5-gate{display:grid;gap:12px;padding:16px;border:1px solid #d7b56e;border-radius:12px;background:#fffaf0}.v5-gate header{display:flex;gap:10px}.v5-gate header span{font-size:9px;font-weight:700;color:#8a611c}.v5-gate header small{margin-left:auto}.v5-gate p{font-size:11px;color:var(--muted)}.v5-gate fieldset{display:grid;gap:8px;border:0}.v5-gate label{font-size:11px}.v5-gate button{justify-self:end;padding:8px 12px;border:0;border-radius:8px;background:#8a611c;color:#fff}
</style>
