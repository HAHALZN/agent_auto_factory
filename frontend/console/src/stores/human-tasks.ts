import { defineStore } from 'pinia'
import { ref } from 'vue'

import { api, newIdempotencyKey, post } from '../api'
import type { HumanTask, JsonObject } from '../types'

export const useHumanTasksStore = defineStore('human-tasks', () => {
  const available = ref<HumanTask[]>([])
  const mine = ref<HumanTask[]>([])
  const selected = ref<HumanTask | null>(null)
  const busy = ref(false)
  const error = ref('')

  async function load(): Promise<void> {
    busy.value = true
    error.value = ''
    try {
      const [availableResult, mineResult] = await Promise.all([
        api<{ tasks: HumanTask[] }>('/control/api/v4/human-tasks?scope=available'),
        api<{ tasks: HumanTask[] }>('/control/api/v4/human-tasks?scope=mine'),
      ])
      available.value = availableResult.tasks
      mine.value = mineResult.tasks
      if (selected.value) {
        selected.value = [...available.value, ...mine.value].find((task) => task.id === selected.value?.id)
          ?? await api<HumanTask>(`/control/api/v4/human-tasks/${selected.value.id}`)
      }
    } catch (cause) {
      error.value = cause instanceof Error ? cause.message : '加载人工任务失败'
    } finally {
      busy.value = false
    }
  }

  async function claim(task: HumanTask): Promise<void> {
    await mutate(task.id, '/claim', { expected_version: task.version })
  }

  async function release(task: HumanTask): Promise<void> {
    await mutate(task.id, '/release', { expected_version: task.version })
  }

  async function submit(task: HumanTask, output: JsonObject): Promise<void> {
    const submissionId = newIdempotencyKey()
    await mutate(task.id, '/submissions', {
      submission_id: submissionId,
      output,
      attachment_ids: [],
    }, submissionId)
  }

  async function mutate(
    taskId: string,
    path: string,
    body: JsonObject,
    idempotencyKey = newIdempotencyKey(),
  ): Promise<void> {
    busy.value = true
    error.value = ''
    try {
      selected.value = await post<HumanTask>(
        `/control/api/v4/human-tasks/${taskId}${path}`,
        body,
        { 'Idempotency-Key': idempotencyKey },
      )
      await load()
    } catch (cause) {
      error.value = cause instanceof Error ? cause.message : '人工任务操作失败'
      throw cause
    } finally {
      busy.value = false
    }
  }

  return { available, mine, selected, busy, error, load, claim, release, submit }
})
