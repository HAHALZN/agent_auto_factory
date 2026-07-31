import { createI18n } from 'vue-i18n'

import enUS from './locales/en-US.json'
import zhCN from './locales/zh-CN.json'

export const DEFAULT_LOCALE = 'zh-CN' as const
export const SUPPORTED_LOCALES = ['zh-CN', 'en-US'] as const
export type AppLocale = typeof SUPPORTED_LOCALES[number]

const STORAGE_KEY = 'agent-auto-factory.locale'

function isAppLocale(value: string | null): value is AppLocale {
  return SUPPORTED_LOCALES.some((locale) => locale === value)
}

function initialLocale(): AppLocale {
  if (typeof window === 'undefined') return DEFAULT_LOCALE
  const stored = window.localStorage.getItem(STORAGE_KEY)
  return isAppLocale(stored) ? stored : DEFAULT_LOCALE
}

export const i18n = createI18n({
  legacy: false,
  locale: initialLocale(),
  fallbackLocale: DEFAULT_LOCALE,
  messages: {
    'zh-CN': zhCN,
    'en-US': enUS,
  },
})

export function setAppLocale(locale: AppLocale, persist = true): void {
  i18n.global.locale.value = locale
  if (typeof document !== 'undefined') document.documentElement.lang = locale
  if (persist && typeof window !== 'undefined') window.localStorage.setItem(STORAGE_KEY, locale)
}

setAppLocale(initialLocale(), false)
