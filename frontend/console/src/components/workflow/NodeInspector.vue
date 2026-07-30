<script setup lang="ts">
import { computed } from 'vue'

import { fieldLabel } from '../../adapters/field-display'
import type { WorkflowNodeV2 } from '../../types'

const props = defineProps<{ node: WorkflowNodeV2 }>()
defineEmits<{ close: [] }>()

const title = computed(() => {
  const displayName = props.node.metadata.display_name
  return typeof displayName === 'string' && displayName.trim() ? displayName : props.node.ref?.id ?? props.node.id
})

function schemaLabels(schema: Record<string, unknown>): string[] {
  const required = Array.isArray(schema.required) ? schema.required.filter((item): item is string => typeof item === 'string') : []
  const propertyMap = schema.properties && typeof schema.properties === 'object'
    ? schema.properties as Record<string, unknown>
    : {}
  const keys = [...new Set([...required, ...Object.keys(propertyMap)])]
  return keys.map((key) => {
    const property = propertyMap[key]
    if (!property || typeof property !== 'object') return fieldLabel(key)
    const title = (property as Record<string, unknown>).title
    return typeof title === 'string' && title.trim() ? title : fieldLabel(key)
  })
}
</script>

<template>
  <aside class="node-inspector" aria-label="节点详情">
    <div class="inspector-head">
      <div><small>Graph IR 节点</small><strong>{{ title }}</strong></div>
      <button class="icon-button" aria-label="关闭节点详情" @click="$emit('close')">×</button>
    </div>
    <label>稳定节点 ID<input :value="node.id" readonly /></label>
    <label>引用能力<div class="select-field">{{ node.ref ? `${node.ref.id}@${node.ref.version}` : node.kind }}</div></label>
    <div class="io-grid">
      <div><span>输入字段</span><strong>{{ schemaLabels(node.input_schema).join('、') || '无' }}</strong></div>
      <div><span>输出字段</span><strong>{{ schemaLabels(node.output_schema).join('、') || '无' }}</strong></div>
    </div>
    <label v-if="Object.keys(node.bindings).length">字段绑定<pre class="inspector-json">{{ JSON.stringify(node.bindings, null, 2) }}</pre></label>
  </aside>
</template>
