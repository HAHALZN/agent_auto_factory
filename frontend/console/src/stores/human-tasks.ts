import { defineStore } from 'pinia'
import { ref } from 'vue'

import { newIdempotencyKey } from '../api'
import { HttpV5ConsoleApi } from '../v5/api'
import type { HumanTaskV5 } from '../v5/contracts'

const client = new HttpV5ConsoleApi()

export const useHumanTasksStore = defineStore('human-tasks-v5', () => {
  const available = ref<HumanTaskV5[]>([])
  const mine = ref<HumanTaskV5[]>([])
  const selected = ref<HumanTaskV5 | null>(null)
  const busy = ref(false)
  const error = ref('')

  async function load(): Promise<void> {
    busy.value = true
    error.value = ''
    try {
      const [availableResult, mineResult] = await Promise.all([
        client.listHumanTasks('available'),
        client.listHumanTasks('mine'),
      ])
      available.value = availableResult
      mine.value = mineResult
      if (selected.value) {
        selected.value = [...available.value, ...mine.value].find((task) => task.id === selected.value?.id)
          ?? selected.value
      }
    } catch (cause) {
      error.value = message(cause, '加载 V5 人工任务失败')
    } finally {
      busy.value = false
    }
  }

  async function claim(task: HumanTaskV5): Promise<void> {
    await mutate(async () => {
      selected.value = await client.claimTask(task.id, {
        expected_version: task.version,
        idempotency_key: newIdempotencyKey(),
      })
    })
  }

  async function submitAction(task: HumanTaskV5, output: Record<string, unknown>): Promise<void> {
    const submissionId = newIdempotencyKey()
    await mutate(async () => {
      const result = await client.submitTask(task.id, {
        submission_id: submissionId,
        expected_version: task.version,
        output,
        attachment_ids: [],
      })
      selected.value = result.task
    })
  }

  async function decideGate(task: HumanTaskV5, selectedRoute: string): Promise<void> {
    const submissionId = newIdempotencyKey()
    await mutate(async () => {
      const result = await client.submitTask(task.id, {
        submission_id: submissionId,
        expected_version: task.version,
        decision_id: submissionId,
        selected_route: selectedRoute,
        attachment_ids: [],
      })
      selected.value = result.task
    })
  }

  async function mutate(operation: () => Promise<void>): Promise<void> {
    busy.value = true
    error.value = ''
    try {
      await operation()
      await load()
    } catch (cause) {
      error.value = message(cause, 'V5 人工任务操作失败')
      throw cause
    } finally {
      busy.value = false
    }
  }

  return { available, mine, selected, busy, error, load, claim, submitAction, decideGate }
})

function message(cause: unknown, fallback: string): string {
  return cause instanceof Error ? cause.message : fallback
}
