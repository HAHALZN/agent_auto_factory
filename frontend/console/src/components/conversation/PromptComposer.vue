<script setup lang="ts">
import { ArrowUp, AtSign, Mic, Paperclip, Sparkles, Square } from 'lucide-vue-next'

const props = withDefaults(defineProps<{ compact?: boolean; busy?: boolean }>(), {
  compact: false,
  busy: false,
})
const model = defineModel<string>({ default: '' })
const emit = defineEmits<{ submit: [prompt: string]; stop: [] }>()

function submit(): void {
  const prompt = model.value.trim()
  if (!prompt || props.busy) return
  emit('submit', prompt)
  model.value = ''
}

function fillExample(): void {
  model.value = '创建一个医学文献助手，每天获取 PubMed 最新论文，筛选高价值文章并生成摘要'
}
</script>

<template>
  <div class="composer-wrap" :class="{ compact }">
    <div v-if="compact" class="composer-context"><span><Sparkles :size="13" /> PAMI</span><span class="context-mode">对话构建</span></div>
    <form class="composer" @submit.prevent="submit">
      <textarea v-model="model" rows="2" :placeholder="compact ? '继续描述修改，或让 PAMI 执行下一步…' : '描述你想创建的 AI Agent…'" aria-label="输入创建需求" @keydown.enter.exact.prevent="submit" />
      <div class="composer-actions">
        <div><button type="button" class="composer-icon" aria-label="添加附件"><Paperclip :size="18" /></button><button type="button" class="composer-icon" aria-label="提及能力"><AtSign :size="18" /></button><button v-if="!compact" type="button" class="example-fill" @click="fillExample">填入示例</button></div>
        <div><button type="button" class="composer-icon" aria-label="语音输入"><Mic :size="18" /></button><button v-if="busy" class="send-button stop" type="button" aria-label="停止分析" @click="$emit('stop')"><Square :size="14" fill="currentColor" /></button><button v-else class="send-button" type="submit" :disabled="!model.trim()" aria-label="发送"><ArrowUp :size="18" stroke-width="2.4" /></button></div>
      </div>
    </form>
  </div>
</template>
