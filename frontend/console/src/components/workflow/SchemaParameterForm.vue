<script setup lang="ts">
import { computed, ref, watch } from 'vue'

import type { JsonObject } from '../../types'

const props = defineProps<{ schema: JsonObject; uiSchema?: JsonObject }>()
const model = defineModel<JsonObject>({ default: () => ({}) })
const raw = ref('{}')
const error = ref('')
const properties = computed(() => {
  const value = props.schema.properties
  return value && typeof value === 'object' && !Array.isArray(value) ? Object.entries(value as Record<string, JsonObject>) : []
})
const required = computed(() => new Set(Array.isArray(props.schema.required) ? props.schema.required.map(String) : []))
watch(model, (value) => { raw.value = JSON.stringify(value, null, 2) }, { immediate: true, deep: true })
function setValue(key: string, value: unknown): void { model.value = { ...model.value, [key]: value } }
function parseAdvanced(): void {
  try { const value = JSON.parse(raw.value) as unknown; if (!value || Array.isArray(value) || typeof value !== 'object') throw new Error('输入必须是 JSON 对象'); model.value = value as JsonObject; error.value = '' } catch (cause) { error.value = cause instanceof Error ? cause.message : '输入无效' }
}
</script>

<template>
  <section class="schema-parameter-form" data-testid="schema-parameter-form">
    <template v-if="properties.length">
      <label v-for="[key, field] in properties" :key="key"><span>{{ field.title || key }}<em v-if="required.has(key)"> *</em></span>
        <small v-if="field.description">{{ field.description }}</small>
        <select v-if="Array.isArray(field.enum)" :value="String(model[key] ?? field.default ?? '')" @change="setValue(key, ($event.target as HTMLSelectElement).value)"><option value="" disabled>请选择</option><option v-for="choice in field.enum" :key="String(choice)" :value="String(choice)">{{ choice }}</option></select>
        <select v-else-if="field.type === 'boolean'" :value="String(model[key] ?? field.default ?? '')" @change="setValue(key, ($event.target as HTMLSelectElement).value === 'true')"><option value="" disabled>请选择</option><option value="true">是</option><option value="false">否</option></select>
        <input v-else-if="field.type === 'number' || field.type === 'integer'" type="number" :value="String(model[key] ?? field.default ?? '')" @input="setValue(key, Number(($event.target as HTMLInputElement).value))" />
        <input v-else-if="field.format === 'date'" type="date" :value="String(model[key] ?? '')" @input="setValue(key, ($event.target as HTMLInputElement).value)" />
        <input v-else-if="field.format === 'binary'" type="file" @change="setValue(key, { artifact_ref: ($event.target as HTMLInputElement).files?.[0]?.name ?? '' })" />
        <input v-else :value="String(model[key] ?? field.default ?? '')" @input="setValue(key, ($event.target as HTMLInputElement).value)" />
      </label>
    </template>
    <p v-else class="empty-form">此入口没有必填运行参数。</p>
    <details><summary>高级模式：编辑 JSON</summary><textarea v-model="raw" rows="6" @change="parseAdvanced" /><small v-if="error">{{ error }}</small></details>
  </section>
</template>

<style scoped>
.schema-parameter-form{display:grid;gap:10px}.schema-parameter-form label{display:grid;gap:4px;font-size:11px}.schema-parameter-form label small,.empty-form{color:var(--muted);font-size:10px}.schema-parameter-form em{color:#a23c34;font-style:normal}.schema-parameter-form input,.schema-parameter-form select,.schema-parameter-form textarea{padding:8px;border:1px solid var(--line);border-radius:8px;background:#fff}.schema-parameter-form details{display:grid;gap:6px;color:var(--muted);font-size:11px}.schema-parameter-form details textarea{width:100%;margin-top:6px;font-family:monospace}.schema-parameter-form details small{color:#a23c34}
</style>
