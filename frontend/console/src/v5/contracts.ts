import type { components as algorithm } from '../generated/algorithm-api'
import type { components as control } from '../generated/control-api'
import type { components as runtime } from '../generated/runtime-api'

export type WorkflowGraphV5 = algorithm['schemas']['WorkflowGraphV5']
export type WorkflowRevision = algorithm['schemas']['WorkflowRevision']
export type WorkflowCandidateView = algorithm['schemas']['WorkflowCandidateView']
export type StageFlowCandidateView = algorithm['schemas']['StageFlowCandidateView']
export type StageDefinition = algorithm['schemas']['StageDefinition']
export type ActionDefinition = algorithm['schemas']['ActionDefinition']
export type ActionContract = algorithm['schemas']['ActionContract']
export type ConfirmWorkflowCandidateRequest = algorithm['schemas']['ConfirmWorkflowCandidateRequest']
export type WorkflowBuildCandidate = control['schemas']['WorkflowBuildCandidate']
export type WorkflowBuildReview = control['schemas']['WorkflowBuildReview']
export type ConfirmWorkflowBuildCandidateRequest = control['schemas']['ConfirmWorkflowBuildCandidateRequest']
export type CreateHumanFirstBuildCandidateRequest = control['schemas']['CreateHumanFirstBuildCandidateRequest']
export type PublishWorkflowReleaseRequest = control['schemas']['PublishWorkflowReleaseRequest']
export type WorkflowCompileJobViewV5 = control['schemas']['WorkflowCompileJobViewV5']
export type ExecutionPlanSnapshot = control['schemas']['ExecutionPlanSnapshot']
export type WorkflowReleaseV5 = control['schemas']['WorkflowReleaseV5']
export type CreateWorkflowRunV5Request = control['schemas']['CreateWorkflowRunV5Request']
export type WorkflowRunV5View = control['schemas']['WorkflowRunV5View']
export type HumanTaskV5 = runtime['schemas']['HumanTaskV5']
export type ClaimHumanTaskV5Request = runtime['schemas']['ClaimHumanTaskV5Request']
export type SubmitHumanTaskV5Request = runtime['schemas']['SubmitHumanTaskV5Request']
export type HumanTaskSubmissionV5 = runtime['schemas']['HumanTaskSubmissionV5']
export type RuntimeDebuggerV5View = runtime['schemas']['RuntimeDebuggerV5View']
export type ProcessCaptureEvent = runtime['schemas']['ProcessCaptureEvent']
export type ReferenceDataset = control['schemas']['ReferenceDataset']
export type ReferenceDatasetExportV5 = control['schemas']['ReferenceDatasetExportV5']
export type PromotionEvaluation = control['schemas']['PromotionEvaluation']

export type AuthoringSessionMode = 'NEW' | 'EDIT'
export type AuthoringSessionState = 'OPEN' | 'CLOSED'
export type AuthoringTurnState = 'RUNNING' | 'SUCCEEDED' | 'FAILED'
export type AuthoringCandidateStatus = 'PENDING' | 'CONFIRMED' | 'REJECTED' | 'SUPERSEDED'

export interface AuthoringFieldIntent {
  name: string
  type: 'string' | 'number' | 'boolean' | 'object' | 'array'
  required: boolean
  description: string | null
}

export interface AuthoringStepIntent {
  key: string
  name: string
  objective: string
  depends_on: string[]
  input_fields: AuthoringFieldIntent[]
  output_fields: AuthoringFieldIntent[]
  acceptance: string[]
}

export interface AuthoringGoalIntent {
  outcome: string
  success_measures: string[]
  constraints: string[]
}

export interface AuthoringIntent {
  workflow_name: string
  goal: AuthoringGoalIntent
  steps: AuthoringStepIntent[]
}

export interface AuthoringSession {
  id: string
  workspace_id: string
  mode: AuthoringSessionMode
  workflow_id: string | null
  base_revision: number | null
  base_content_sha256: string | null
  state: AuthoringSessionState
  provider_ref: string
  model_route_ref: string
  model_route_version: string
  provider_ref_hash: string
  model_route_ref_hash: string
  created_by: string
  created_at: string
  updated_at: string
}

export interface AuthoringCandidateLink {
  id: string
  session_id: string
  turn_id: string
  patch_id: string | null
  candidate_id: string | null
  candidate_content_hash: string | null
  status: AuthoringCandidateStatus
  created_at: string
}

export interface AuthoringSessionView {
  session: AuthoringSession
  candidate_links: AuthoringCandidateLink[]
}

export interface AuthoringTurn {
  id: string
  session_id: string
  seq: number
  state: AuthoringTurnState
  user_text: string
  intent: AuthoringIntent | null
  error_code: string | null
  error_message: string | null
  created_at: string
  updated_at: string
}

export interface AuthoringMessage {
  id: string
  session_id: string
  turn_id: string | null
  seq: number
  role: 'user' | 'assistant' | 'system'
  kind: 'text' | 'intent' | 'error'
  content: string
  created_at: string
}

export interface AuthoringMessagePage {
  messages: AuthoringMessage[]
  next_cursor: number | null
}

export interface AuthoringTurnView {
  session: AuthoringSession
  turn: AuthoringTurn
  messages: AuthoringMessage[]
  candidate_link: AuthoringCandidateLink | null
  candidate: WorkflowCandidateView | null
}

export interface CreateAuthoringSessionRequest {
  mode: AuthoringSessionMode
  name?: string | null
  workflow_id?: string | null
  base_revision?: number | null
  base_content_sha256?: string | null
}

export interface CreateAuthoringTurnRequest {
  user_text: string
}
