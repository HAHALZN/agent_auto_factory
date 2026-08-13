<script setup lang="ts">
import { storeToRefs } from 'pinia'
import { ref } from 'vue'

import PromptComposer from '../conversation/PromptComposer.vue'
import { useV5AuthoringSessionStore } from '../../stores/v5-authoring-session'
import type { AuthoringSessionMode } from '../../v5/contracts'

const authoringSession = useV5AuthoringSessionStore()
const { session, messages, busy, stale, error } = storeToRefs(authoringSession)

const mode = ref<AuthoringSessionMode>('NEW')
const name = ref('')
const workflowId = ref('')
const revision = ref(1)
const input = ref('')

async function startSession(): Promise<void> {
  await authoringSession.start(
    mode.value === 'NEW'
      ? { mode: 'NEW', name: name.value || null }
      : { mode: 'EDIT', workflow_id: workflowId.value || null, base_revision: revision.value },
  ).catch(() => undefined)
}

function send(prompt: string): void {
  void authoringSession.send(prompt).catch(() => undefined)
}
</script>

<template>
  <aside class="conversation-panel" data-v5-conversation>
    <header>
      <div><small>NL AUTHORING</small><h2>对话式建图</h2></div>
      <button v-if="session" class="close-button" :disabled="busy" @click="authoringSession.close">关闭</button>
    </header>

    <form v-if="!session" class="session-setup" @submit.prevent="startSession">
      <div class="mode-toggle">
        <label><input v-model="mode" type="radio" value="NEW" /> 新建 Workflow</label>
        <label><input v-model="mode" type="radio" value="EDIT" /> 修改已有 Revision</label>
      </div>
      <template v-if="mode === 'NEW'">
        <input v-model="name" placeholder="工作流名称（可留空，由对话决定）" aria-label="工作流名称" />
      </template>
      <template v-else>
        <input v-model="workflowId" placeholder="workflow id" aria-label="Workflow ID" />
        <input v-model.number="revision" type="number" min="1" aria-label="Base Revision" />
      </template>
      <button type="submit" :disabled="busy || (mode === 'EDIT' && !workflowId)">开始 Authoring 会话</button>
    </form>

    <div v-else class="thread">
      <article
        v-for="message in messages"
        :key="message.id"
        :class="[message.role, message.kind]"
      >
        <p>{{ message.content }}</p>
      </article>
      <p v-if="busy" class="thinking">PAMI 正在解析并生成候选…</p>
    </div>

    <p v-if="stale" class="conversation-error">工作流基础已推进，请关闭会话后基于最新 Revision 重新发起。</p>
    <p v-else-if="error" class="conversation-error">{{ error }}</p>

    <PromptComposer v-if="session" v-model="input" compact :busy="busy" @submit="send" />
  </aside>
</template>

<style scoped>
.conversation-panel{min-width:0;display:flex;flex-direction:column;border-right:1px solid var(--line);background:#fcfcfb}.conversation-panel>header{display:flex;align-items:center;justify-content:space-between;padding:12px 16px;border-bottom:1px solid var(--line)}.conversation-panel small{font-size:9px;color:var(--blue);font-weight:700}.conversation-panel h2{font-size:13px}.conversation-panel button{padding:6px 10px;border:1px solid var(--line);border-radius:8px;background:#fff}.session-setup{display:grid;gap:10px;padding:16px}.session-setup input,.session-setup button{padding:8px;border:1px solid var(--line);border-radius:8px}.session-setup button{color:#fff;border:0;background:#1768c5}.session-setup button:disabled{opacity:.45}.mode-toggle{display:grid;gap:6px;font-size:11px}.thread{flex:1;min-height:0;overflow:auto;display:grid;align-content:start;gap:8px;padding:14px}.thread article{max-width:92%;padding:8px 11px;border-radius:12px;background:#fff;border:1px solid var(--line);font-size:11px;line-height:1.5}.thread article.user{justify-self:end;background:#e7f1fc;border-color:#c8ddf3}.thread article.error{background:#fff0ee;border-color:#f0c4bd;color:#a43d35}.thread article.intent{border-color:#d7e6d7;background:#f4faf4}.thinking{padding:8px 12px;font-size:10px;color:var(--muted)}.conversation-error{padding:8px 16px;color:#a43d35;background:#fff0ee;font-size:10px}
</style>
