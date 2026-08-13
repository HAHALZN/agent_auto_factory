import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

import { newIdempotencyKey } from '../api'
import { useSessionStore } from './session'
import { HttpV5ConsoleApi } from '../v5/api'
import type {
  ExecutionPlanSnapshot,
  WorkflowBuildCandidate,
  WorkflowBuildReview,
  WorkflowCompileJobViewV5,
  WorkflowReleaseV5,
  WorkflowRevision,
  WorkflowRunV5View,
} from '../v5/contracts'

const client = new HttpV5ConsoleApi()

export const useV5BuildStore = defineStore('v5-build', () => {
  const session = useSessionStore()
  const candidate = ref<WorkflowBuildCandidate | null>(null)
  const review = ref<WorkflowBuildReview | null>(null)
  const compileJob = ref<WorkflowCompileJobViewV5 | null>(null)
  const release = ref<WorkflowReleaseV5 | null>(null)
  const snapshot = ref<ExecutionPlanSnapshot | null>(null)
  const runView = ref<WorkflowRunV5View | null>(null)
  const busy = ref(false)
  const error = ref('')
  const canConfirm = computed(() => Boolean(
    candidate.value?.status === 'VALIDATED'
      && review.value
      && review.value.blocking_errors.length === 0
      && review.value.actions.every((item) => item.coverage !== 'POLICY_BLOCKED' && item.coverage !== 'GAP'),
  ))

  async function load(candidateId: string): Promise<void> {
    await run(async () => {
      const [candidateResult, reviewResult] = await Promise.all([
        client.getBuildCandidate(candidateId),
        client.getBuildReview(candidateId),
      ])
      candidate.value = candidateResult
      review.value = reviewResult
    }, '加载 Build Candidate 失败')
  }

  async function create(revision: WorkflowRevision): Promise<void> {
    await run(async () => {
      candidate.value = await client.createBuildCandidate({
        workflow_revision_id: revision.id,
        workflow_revision_hash: revision.content_hash,
        default_eligible_roles: ['workflow_operator'],
      })
      review.value = await client.getBuildReview(candidate.value.id)
    }, '创建 Human-first Build Candidate 失败')
  }

  async function confirm(): Promise<void> {
    if (!candidate.value || !canConfirm.value) return
    const current = candidate.value
    await run(async () => {
      candidate.value = await client.confirmBuildCandidate(current.id, {
        candidate_id: current.id,
        candidate_content_hash: current.content_hash,
        workflow_revision_id: current.workflow_revision_ref.id,
        workflow_revision_hash: current.workflow_revision_ref.content_sha256,
      })
      review.value = await client.getBuildReview(current.id)
    }, '确认 Execution Plan 失败')
  }

  async function compile(requestedVersion: number): Promise<void> {
    if (!candidate.value || candidate.value.status !== 'CONFIRMED') return
    const current = candidate.value
    await run(async () => {
      const idempotencyKey = newIdempotencyKey()
      compileJob.value = await client.compileBuildCandidate(current.id, {
        workflow_revision_id: current.workflow_revision_ref.id,
        workflow_revision_hash: current.workflow_revision_ref.content_sha256,
        build_candidate_id: current.id,
        build_candidate_hash: current.content_hash,
        requested_version: requestedVersion,
        idempotency_key: idempotencyKey,
      })
      if (!compileJob.value.result_release_id) throw new Error('编译任务尚未产生 Release')
      release.value = await client.getRelease(compileJob.value.result_release_id)
      snapshot.value = await client.getSnapshot(release.value.snapshot_ref.id)
    }, '编译 V5 Release 失败')
  }

  async function startRun(input: Record<string, unknown>): Promise<void> {
    if (!release.value || !snapshot.value) return
    const currentRelease = release.value
    await run(async () => {
      runView.value = await client.createRun(currentRelease.id, {
        schema_version: 'workflow-run.create.v5',
        workspace_id: session.workspaceId,
        release_ref: { id: currentRelease.id, version: currentRelease.version, content_sha256: currentRelease.manifest_hash },
        snapshot: snapshot.value!,
        input,
        idempotency_key: newIdempotencyKey(),
      })
    }, '启动 V5 Run 失败')
  }

  async function run(operation: () => Promise<void>, fallback: string): Promise<void> {
    busy.value = true
    error.value = ''
    try {
      await operation()
    } catch (cause) {
      error.value = cause instanceof Error ? cause.message : fallback
      throw cause
    } finally {
      busy.value = false
    }
  }

  return {
    candidate, review, compileJob, release, snapshot, runView, busy, error, canConfirm,
    load, create, confirm, compile, startRun,
  }
})
