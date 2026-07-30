<script setup lang="ts">
// @ts-nocheck -- Direct visual port from producprototype; typed boundaries live in page wrappers.
import { computed, ref } from 'vue'
import { Copy, History, MessageCircle, MoreHorizontal, Pencil, Play, Rocket, Tags } from 'lucide-vue-next'

const props = defineProps({ agents: { type: Array, required: true } })
const emit = defineEmits(['chat', 'edit', 'copy', 'versions', 'records'])
const menuId = ref(null)
const published = computed(() => props.agents.filter((agent) => agent.appStatus === '已发布').length)
const statusLabel = { running: '运行中', testing: '测试中', draft: '草稿' }
</script>

<template>
  <section class="content-page agent-page">
    <header class="content-page-header">
      <div><p class="eyebrow">当前交付资产</p><h1>我的 Agent</h1><p>按项目管理可交付的 Agent 实例、版本与最终应用。</p></div>
      <button class="primary-button" @click="$emit('edit', null)"><Rocket :size="15" /> 新建 Agent</button>
    </header>
    <div class="agent-summary"><span>{{ agents.length }} 个 Agent 实例</span><span>{{ published }} 个已发布应用</span><span>每个实例独立维护业务规则与版本</span></div>
    <div class="agent-grid">
      <article v-for="agent in agents" :key="agent.id" class="agent-card">
        <div class="agent-card-top"><span class="agent-symbol">{{ agent.name.slice(0, 1) }}</span><div class="app-menu-wrap">
          <button class="icon-button" :aria-label="`${agent.name}更多操作`" @click="menuId = menuId === agent.id ? null : agent.id"><MoreHorizontal :size="18" /></button>
          <div v-if="menuId === agent.id" class="app-action-menu">
            <button @click="menuId = null; $emit('chat', agent)"><MessageCircle :size="15" /> 使用 Agent</button>
            <button @click="menuId = null; $emit('edit', agent)"><Pencil :size="15" /> 修改 Agent</button>
            <button @click="menuId = null; $emit('copy', agent)"><Copy :size="15" /> 创建副本</button>
            <button @click="menuId = null; $emit('versions', agent)"><Tags :size="15" /> 查看版本</button>
            <button @click="menuId = null; $emit('records', agent)"><History :size="15" /> 查看运行情况</button>
          </div>
        </div></div>
        <h2>{{ agent.name }}</h2><p>{{ agent.description }}</p>
        <div class="agent-context"><span>{{ agent.projectName }}</span><span>基于「{{ agent.templateName }}」</span></div>
        <footer><span class="agent-version">{{ agent.version }}</span><span class="agent-status" :class="agent.status"><i></i>{{ statusLabel[agent.status] }}</span><small>{{ agent.updatedAt }}</small></footer>
      </article>
    </div>
  </section>
</template>
