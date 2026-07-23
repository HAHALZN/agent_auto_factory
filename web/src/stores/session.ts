import { defineStore } from 'pinia'
import { ref } from 'vue'

import { post } from '../api'

export const DEFAULT_WORKSPACE = 'd9f1669a-2c37-5abc-8354-3aab123eff0c'

export const useSessionStore = defineStore('session', () => {
  const workspaceId = ref(DEFAULT_WORKSPACE)
  const subject = ref('designer@example.test')
  const authenticated = ref(false)

  async function login(nextSubject = subject.value): Promise<void> {
    await post('/runtime/api/v1/auth/local-token', {
      subject: nextSubject,
      workspace_id: workspaceId.value,
    })
    subject.value = nextSubject
    authenticated.value = true
  }

  async function logout(): Promise<void> {
    await post('/runtime/api/v1/auth/logout')
    authenticated.value = false
  }

  return { workspaceId, subject, authenticated, login, logout }
})
