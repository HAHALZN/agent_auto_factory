<script setup lang="ts">
// @ts-nocheck -- Direct visual port from producprototype; typed boundaries live in page wrappers.
import { ArrowLeft, CheckCircle2, GitCommitHorizontal, Rocket } from 'lucide-vue-next'
defineProps({ agent: { type: Object, default: null } })
defineEmits(['back', 'chat'])
const versions = [{ name: 'v1.2', note: '增加指南分析与每周报告的临床意义段落', current: true, date: '2026-07-29' }, { name: 'v1.1', note: '扩展 MRONJ 药物关键词与筛选规则', date: '2026-07-18' }, { name: 'v1.0', note: '基础文献监测与结构化摘要', date: '2026-07-05' }]
</script>
<template><section class="content-page version-page"><header class="content-page-header"><div><button class="back-link" @click="$emit('back')"><ArrowLeft :size="15" /> 返回我的 Agent</button><p class="eyebrow">{{ agent?.name || 'Agent' }}</p><h1>版本管理</h1><p>版本包含该 Agent 的提示词、工作流、能力组合与模型配置。</p></div><button class="primary-button"><GitCommitHorizontal :size="15" /> 创建新版本</button></header><div class="version-timeline"><article v-for="version in versions" :key="version.name" :class="{ current: version.current }"><span class="version-dot"><CheckCircle2 v-if="version.current" :size="14" /><i v-else></i></span><div><header><h2>{{ version.name }}</h2><small>{{ version.date }} <em v-if="version.current">当前发布版本</em></small></header><p>{{ version.note }}</p><div class="version-assets"><span>工作流：文献分析流程</span><span>Skill：4 个</span><span>API：2 个</span></div></div></article></div><button class="secondary-button version-chat" @click="$emit('chat', agent)"><Rocket :size="14" /> 使用当前 Agent</button></section></template>
