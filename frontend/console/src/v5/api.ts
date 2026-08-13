import { api, newIdempotencyKey, post } from '../api'
import type {
  AuthoringMessagePage,
  AuthoringSessionView,
  AuthoringTurnView,
  ClaimHumanTaskV5Request,
  ConfirmWorkflowBuildCandidateRequest,
  ConfirmWorkflowCandidateRequest,
  CreateAuthoringSessionRequest,
  CreateAuthoringTurnRequest,
  CreateHumanFirstBuildCandidateRequest,
  CreateWorkflowRunV5Request,
  ExecutionPlanSnapshot,
  HumanTaskSubmissionV5,
  HumanTaskV5,
  PublishWorkflowReleaseRequest,
  PromotionEvaluation,
  ReferenceDataset,
  ReferenceDatasetExportV5,
  RuntimeDebuggerV5View,
  SubmitHumanTaskV5Request,
  WorkflowBuildCandidate,
  WorkflowBuildReview,
  WorkflowCandidateView,
  WorkflowCompileJobViewV5,
  WorkflowReleaseV5,
  WorkflowRevision,
  WorkflowRunV5View,
} from './contracts'

export interface V5ConsoleApi {
  getRevision(workflowId: string, revision: number): Promise<WorkflowRevision>
  getCandidate(workflowId: string): Promise<WorkflowCandidateView>
  confirmCandidate(workflowId: string, patchId: string, body: ConfirmWorkflowCandidateRequest): Promise<WorkflowRevision>
  createAuthoringSession(body: CreateAuthoringSessionRequest): Promise<AuthoringSessionView>
  getAuthoringSession(id: string): Promise<AuthoringSessionView>
  listAuthoringMessages(id: string, cursor?: number, limit?: number): Promise<AuthoringMessagePage>
  createAuthoringTurn(id: string, body: CreateAuthoringTurnRequest): Promise<AuthoringTurnView>
  closeAuthoringSession(id: string, reason?: string): Promise<AuthoringSessionView>
  createBuildCandidate(body: CreateHumanFirstBuildCandidateRequest): Promise<WorkflowBuildCandidate>
  getBuildCandidate(id: string): Promise<WorkflowBuildCandidate>
  getBuildReview(id: string): Promise<WorkflowBuildReview>
  confirmBuildCandidate(id: string, body: ConfirmWorkflowBuildCandidateRequest): Promise<WorkflowBuildCandidate>
  compileBuildCandidate(id: string, body: PublishWorkflowReleaseRequest): Promise<WorkflowCompileJobViewV5>
  getCompileJob(id: string): Promise<WorkflowCompileJobViewV5>
  getRelease(id: string): Promise<WorkflowReleaseV5>
  getSnapshot(id: string): Promise<ExecutionPlanSnapshot>
  createRun(releaseId: string, body: CreateWorkflowRunV5Request): Promise<WorkflowRunV5View>
  listHumanTasks(scope: 'available' | 'mine' | 'all'): Promise<HumanTaskV5[]>
  claimTask(id: string, body: ClaimHumanTaskV5Request): Promise<HumanTaskV5>
  submitTask(id: string, body: SubmitHumanTaskV5Request): Promise<HumanTaskSubmissionV5>
  getRunDebugger(runId: string): Promise<RuntimeDebuggerV5View>
  listReferenceDatasets(): Promise<ReferenceDataset[]>
  exportReferenceDataset(id: string, version: number): Promise<ReferenceDatasetExportV5>
  getPromotionEvaluation(id: string): Promise<PromotionEvaluation>
}

export class HttpV5ConsoleApi implements V5ConsoleApi {
  getRevision(workflowId: string, revision: number): Promise<WorkflowRevision> {
    return api(`/control/api/v5/workflows/${workflowId}/revisions/${revision}`)
  }

  getCandidate(workflowId: string): Promise<WorkflowCandidateView> {
    return api(`/control/api/v5/workflows/${workflowId}/candidate`)
  }

  confirmCandidate(workflowId: string, patchId: string, body: ConfirmWorkflowCandidateRequest): Promise<WorkflowRevision> {
    return post(`/control/api/v5/workflows/${workflowId}/patches/${patchId}/confirm`, body, {
      'Idempotency-Key': newIdempotencyKey(),
    })
  }

  createAuthoringSession(body: CreateAuthoringSessionRequest): Promise<AuthoringSessionView> {
    return post('/control/api/v5/authoring-sessions', body, {
      'Idempotency-Key': newIdempotencyKey(),
    })
  }

  getAuthoringSession(id: string): Promise<AuthoringSessionView> {
    return api(`/control/api/v5/authoring-sessions/${id}`)
  }

  listAuthoringMessages(id: string, cursor?: number, limit?: number): Promise<AuthoringMessagePage> {
    const params = new URLSearchParams()
    if (cursor !== undefined) params.set('cursor', String(cursor))
    params.set('limit', String(limit ?? 50))
    return api(`/control/api/v5/authoring-sessions/${id}/messages?${params.toString()}`)
  }

  createAuthoringTurn(id: string, body: CreateAuthoringTurnRequest): Promise<AuthoringTurnView> {
    return post(`/control/api/v5/authoring-sessions/${id}/turns`, body, {
      'Idempotency-Key': newIdempotencyKey(),
    })
  }

  closeAuthoringSession(id: string, reason?: string): Promise<AuthoringSessionView> {
    return post(`/control/api/v5/authoring-sessions/${id}/close`, { reason: reason ?? null }, {
      'Idempotency-Key': newIdempotencyKey(),
    })
  }

  createBuildCandidate(body: CreateHumanFirstBuildCandidateRequest): Promise<WorkflowBuildCandidate> {
    return post('/control/api/v5/workflow-build-candidates', body, {
      'Idempotency-Key': newIdempotencyKey(),
    })
  }

  getBuildCandidate(id: string): Promise<WorkflowBuildCandidate> {
    return api(`/control/api/v5/workflow-build-candidates/${id}`)
  }

  getBuildReview(id: string): Promise<WorkflowBuildReview> {
    return api(`/control/api/v5/workflow-build-candidates/${id}/review`)
  }

  confirmBuildCandidate(id: string, body: ConfirmWorkflowBuildCandidateRequest): Promise<WorkflowBuildCandidate> {
    return post(`/control/api/v5/workflow-build-candidates/${id}/confirm`, body, {
      'Idempotency-Key': newIdempotencyKey(),
    })
  }

  compileBuildCandidate(id: string, body: PublishWorkflowReleaseRequest): Promise<WorkflowCompileJobViewV5> {
    return post(`/control/api/v5/workflow-build-candidates/${id}/compile`, body, {
      'Idempotency-Key': body.idempotency_key,
    })
  }

  getCompileJob(id: string): Promise<WorkflowCompileJobViewV5> {
    return api(`/control/api/v5/workflow-compile-jobs/${id}`)
  }

  getRelease(id: string): Promise<WorkflowReleaseV5> {
    return api(`/control/api/v5/workflow-releases/${id}`)
  }

  getSnapshot(id: string): Promise<ExecutionPlanSnapshot> {
    return api(`/control/api/v5/execution-plan-snapshots/${id}`)
  }

  createRun(releaseId: string, body: CreateWorkflowRunV5Request): Promise<WorkflowRunV5View> {
    return post(`/control/api/v5/workflow-releases/${releaseId}/runs`, body, {
      'Idempotency-Key': body.idempotency_key,
    })
  }

  listHumanTasks(scope: 'available' | 'mine' | 'all'): Promise<HumanTaskV5[]> {
    return api(`/control/api/v5/human-tasks?scope=${scope}`)
  }

  claimTask(id: string, body: ClaimHumanTaskV5Request): Promise<HumanTaskV5> {
    return post(`/control/api/v5/human-tasks/${id}/claim`, body, {
      'Idempotency-Key': body.idempotency_key,
    })
  }

  submitTask(id: string, body: SubmitHumanTaskV5Request): Promise<HumanTaskSubmissionV5> {
    return post(`/control/api/v5/human-tasks/${id}/submissions`, body, {
      'Idempotency-Key': body.submission_id,
    })
  }

  getRunDebugger(runId: string): Promise<RuntimeDebuggerV5View> {
    return api(`/control/api/v5/runs/${runId}/debugger`)
  }

  listReferenceDatasets(): Promise<ReferenceDataset[]> {
    return api('/control/api/v5/reference-datasets')
  }

  exportReferenceDataset(id: string, version: number): Promise<ReferenceDatasetExportV5> {
    return api(`/control/api/v5/reference-datasets/${id}/versions/${version}/export`)
  }

  getPromotionEvaluation(id: string): Promise<PromotionEvaluation> {
    return api(`/control/api/v5/promotion-evaluations/${id}`)
  }
}
