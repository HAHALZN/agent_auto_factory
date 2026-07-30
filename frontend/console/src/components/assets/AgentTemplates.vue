<script setup lang="ts">
// @ts-nocheck -- Direct visual port from producprototype; typed boundaries live in page wrappers.
import { computed, ref } from 'vue'
import { CopyPlus, Layers3 } from 'lucide-vue-next'
const props = defineProps({ templates: { type: Array, required: true } })
const emit = defineEmits(['create'])
const activeCategory = ref('全部')
const categories = ['全部', '医疗方向', '科研方向']
const visibleTemplates = computed(() => activeCategory.value === '全部' ? props.templates : props.templates.filter((item) => item.category === activeCategory.value))
</script>

<template>
  <section class="content-page template-page">
    <header class="content-page-header"><div><p class="eyebrow">组织复用资产</p><h1>Agent 模板</h1><p>把经过验证的能力、流程和默认规则沉淀为可复制的交付起点。</p></div><button class="primary-button"><Layers3 :size="15" /> 新建模板</button></header>
    <div class="capability-tabs"><button v-for="category in categories" :key="category" :class="{ active: activeCategory === category }" @click="activeCategory = category">{{ category }}</button></div>
    <div class="template-grid"><article v-for="template in visibleTemplates" :key="template.id" class="template-card"><span class="template-category">{{ template.category }}</span><h2>{{ template.name }}</h2><p>{{ template.description }}</p><div class="template-capabilities"><span v-for="capability in template.capabilities" :key="capability">{{ capability }}</span></div><footer><small>已复用 {{ template.useCount }} 次</small><button class="secondary-button" @click="$emit('create', template)"><CopyPlus :size="14" /> 基于此创建</button></footer></article></div>
  </section>
</template>
