import { config } from '@vue/test-utils'
import { beforeEach } from 'vitest'

import { DEFAULT_LOCALE, i18n, setAppLocale } from '../src/i18n'

config.global.plugins = [i18n]

beforeEach(() => {
  window.localStorage.clear()
  setAppLocale(DEFAULT_LOCALE, false)
})
