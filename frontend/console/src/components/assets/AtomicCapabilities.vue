<script setup lang="ts">
// @ts-nocheck -- Direct visual port from producprototype; typed boundaries live in page wrappers.
import { computed, ref } from 'vue'
import { Braces, CheckCircle2, ChevronRight, Code2, FileText, Plus, PlugZap, Search, Wrench, X } from 'lucide-vue-next'

const activeTab = ref('skills')
const registrationOpen = ref(false)
const registrationType = ref('Skill')
const tabs = [
  { id: 'skills', label: 'Skills', icon: Wrench },
  { id: 'apis', label: 'API', icon: Code2 },
  { id: 'plugins', label: '插件', icon: PlugZap },
]
const catalog = {
  skills: [
    { icon: Search, name: 'PubMed Search', type: '数据检索', description: '检索 PubMed 中的医学论文与文献元数据。' },
    { icon: FileText, name: 'PDF Parser', type: '文档解析', description: '提取论文正文、表格与参考文献结构。' },
    { icon: Braces, name: 'Medical Summary', type: '内容生成', description: '按医学阅读习惯生成结构化摘要。' },
  ],
  apis: [
    { icon: Search, name: 'PubMed E-utilities', type: 'REST API', description: '官方文献检索接口，支持关键词和日期过滤。' },
    { icon: FileText, name: '知识库 API', type: 'Internal API', description: '将结构化结果存入指定知识空间。' },
  ],
  plugins: [
    { icon: PlugZap, name: '飞书通知', type: '已连接', description: '在工作流完成或异常时向指定群组发送通知。' },
    { icon: PlugZap, name: 'Notion', type: '可连接', description: '把研究结果同步到 Notion 数据库。' },
  ],
}
const items = computed(() => catalog[activeTab.value])
</script>

<template>
  <section class="content-page atomic-capabilities">
    <header class="content-page-header">
      <div>
        <p class="eyebrow">可组合的交付能力</p>
        <h1>能力中心</h1>
        <p>将 Skill、API 与插件沉淀为可复用的 Agent 能力。</p>
      </div>
      <button class="primary-button" @click="registrationOpen = true"><Plus :size="16" /> 注册原子能力</button>
    </header>

    <div class="capability-tabs" role="tablist" aria-label="原子能力类型">
      <button v-for="tab in tabs" :key="tab.id" role="tab" :aria-selected="activeTab === tab.id" :class="{ active: activeTab === tab.id }" @click="activeTab = tab.id">
        <component :is="tab.icon" :size="15" /> {{ tab.label }}
      </button>
    </div>

    <div class="capability-list">
      <article v-for="item in items" :key="item.name" class="capability-row">
        <span class="capability-icon"><component :is="item.icon" :size="19" /></span>
        <div class="capability-copy"><h2>{{ item.name }}</h2><p>{{ item.description }}</p></div>
        <span class="capability-type"><CheckCircle2 :size="13" /> {{ item.type }}</span>
        <button class="icon-button" :aria-label="`查看${item.name}`"><ChevronRight :size="18" /></button>
      </article>
    </div>

    <Transition name="registration">
      <div v-if="registrationOpen" class="registration-scrim" @click.self="registrationOpen = false">
        <section class="registration-sheet" role="dialog" aria-modal="true" aria-labelledby="registration-title">
          <header>
            <div><p>一期功能预览</p><h2 id="registration-title">注册原子能力</h2></div>
            <button class="icon-button" aria-label="关闭注册面板" @click="registrationOpen = false"><X :size="18" /></button>
          </header>
          <p class="registration-intro">将自定义能力注册为可复用模块，供工作流和对话调用。</p>
          <div class="registration-types">
            <button v-for="type in ['Skill', 'API', '插件']" :key="type" :class="{ active: registrationType === type }" @click="registrationType = type">{{ type }}</button>
          </div>
          <label>名称<input placeholder="例如：企业知识库检索" /></label>
          <label>能力说明<textarea rows="3" placeholder="描述它解决的问题、输入和输出…"></textarea></label>
          <label>{{ registrationType === 'API' ? '服务地址' : '接入方式' }}<input :placeholder="registrationType === 'API' ? 'https://api.example.com/v1' : '选择或配置能力来源'" /></label>
          <div class="registration-note"><CheckCircle2 :size="15" /> 一期仅展示注册流程，暂不保存或接入真实配置。</div>
          <button class="disabled-submit" disabled>注册能力（即将开放）</button>
        </section>
      </div>
    </Transition>
  </section>
</template>
