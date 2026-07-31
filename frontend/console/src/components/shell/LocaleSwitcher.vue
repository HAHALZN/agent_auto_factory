<script setup lang="ts">
import { Languages } from 'lucide-vue-next'
import { useI18n } from 'vue-i18n'

import { setAppLocale, type AppLocale } from '../../i18n'

const { locale, t } = useI18n()

function changeLocale(event: Event): void {
  setAppLocale((event.target as HTMLSelectElement).value as AppLocale)
}
</script>

<template>
  <label class="locale-switcher">
    <Languages :size="15" />
    <span>{{ t('locale.label') }}</span>
    <select :value="locale" :aria-label="t('locale.label')" @change="changeLocale">
      <option value="zh-CN">{{ t('locale.zhCN') }}</option>
      <option value="en-US">{{ t('locale.enUS') }}</option>
    </select>
  </label>
</template>

<style scoped>
.locale-switcher{height:34px;display:grid;grid-template-columns:18px minmax(0,1fr) auto;align-items:center;gap:6px;padding:0 7px;color:var(--muted);border-radius:9px;font-size:11px}.locale-switcher:hover{background:rgba(20,20,18,.045)}.locale-switcher select{max-width:104px;padding:4px 22px 4px 7px;color:var(--ink);border:1px solid var(--line);border-radius:7px;background:#fff;font-size:10px;cursor:pointer}
</style>
