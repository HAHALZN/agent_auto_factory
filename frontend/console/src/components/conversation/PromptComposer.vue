<script setup lang="ts">
// @ts-nocheck -- Direct visual port from producprototype; typed boundaries live in page wrappers.
import { ref } from 'vue'
import { ArrowUp, AtSign, Mic, Paperclip, Sparkles } from 'lucide-vue-next'

const props = defineProps({
  compact: Boolean,
  disabled: Boolean,
})
const emit = defineEmits(['submit'])
const value = ref('')

function submit() {
  const prompt = value.value.trim()
  if (!prompt || props.disabled) return
  emit('submit', prompt)
  value.value = ''
}

function fillExample() {
  value.value = '创建一个医学文献助手，每天获取 PubMed 最新论文，筛选高价值文章并生成摘要'
}
</script>

<template>
  <div class="composer-wrap" :class="{ compact }">
    <div v-if="compact" class="composer-context">
      <span><Sparkles :size="13" /> PAMI</span>
      <span class="context-mode">对话构建</span>
    </div>
    <form class="composer" @submit.prevent="submit">
      <textarea
        v-model="value"
        rows="2"
        :placeholder="compact ? '继续描述修改，或让 PAMI 执行下一步…' : '描述你想创建的 AI Agent…'"
        aria-label="输入创建需求"
        @keydown.enter.exact.prevent="submit"
      />
      <div class="composer-actions">
        <div>
          <button type="button" class="composer-icon" aria-label="添加附件">
            <Paperclip :size="18" />
          </button>
          <button type="button" class="composer-icon" aria-label="提及能力">
            <AtSign :size="18" />
          </button>
          <button
            v-if="!compact"
            type="button"
            class="example-fill"
            @click="fillExample"
          >
            填入示例
          </button>
        </div>
        <div>
          <button type="button" class="composer-icon" aria-label="语音输入">
            <Mic :size="18" />
          </button>
          <button
            class="send-button"
            type="submit"
            :disabled="!value.trim() || disabled"
            aria-label="发送"
          >
            <ArrowUp :size="18" stroke-width="2.4" />
          </button>
        </div>
      </div>
    </form>
  </div>
</template>
