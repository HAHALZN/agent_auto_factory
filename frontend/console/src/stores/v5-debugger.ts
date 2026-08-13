import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

import { HttpV5ConsoleApi } from '../v5/api'
import type { RuntimeDebuggerV5View } from '../v5/contracts'

const client = new HttpV5ConsoleApi()

export const useV5DebuggerStore = defineStore('v5-debugger', () => {
  const view = ref<RuntimeDebuggerV5View | null>(null)
  const busy = ref(false)
  const error = ref('')
  const events = computed(() => {
    const bySequence = new Map<number, RuntimeDebuggerV5View['events'][number]>()
    for (const event of view.value?.events ?? []) bySequence.set(event.sequence, event)
    return [...bySequence.values()].sort((left, right) => left.sequence - right.sequence)
  })

  async function attach(runId: string): Promise<void> {
    busy.value = true
    error.value = ''
    try {
      view.value = await client.getRunDebugger(runId)
    } catch (cause) {
      error.value = cause instanceof Error ? cause.message : '加载 V5 Runtime Debugger 失败'
      throw cause
    } finally {
      busy.value = false
    }
  }

  return { view, events, busy, error, attach }
})
