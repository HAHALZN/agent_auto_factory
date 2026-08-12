export type JsonObject = Record<string, unknown>

export type AgentSessionPhase =
  | 'DISCOVERY'
  | 'CLARIFICATION'
  | 'SOLUTION_REVIEW'
  | 'BUILDING'
  | 'TESTING'
  | 'READY_TO_RELEASE'
  | 'RELEASED'

export type RequirementValueType =
  | 'string'
  | 'number'
  | 'boolean'
  | 'enum'
  | 'string_list'
  | 'object'
  | 'schema'
  | 'cron'
  | 'duration'
  | 'money'

export interface RequirementFactV2 {
  id: string
  key: string
  namespace: string
  value: unknown
  value_type: RequirementValueType
  scope: string
  status: 'proposed' | 'assumed' | 'confirmed' | 'rejected' | 'superseded'
  confidence: number
  revision: number
}

export interface AgentSessionMessage {
  id: string
  role: 'user' | 'assistant' | 'system'
  content: string
  kind: 'message' | 'clarification' | 'solution' | 'status'
  requirement_revision: number
  created_at: string | null
}

export interface PendingDecisionV2 {
  id: string
  fact_key: string
  question: string
  description?: string
  input_placeholder?: string
  example?: unknown
  default_value?: unknown
  suggested_answers: unknown[]
  suggested_options?: PendingDecisionOptionV2[]
  graph_impact: number
  uncertainty: number
  risk: number
  user_cost: number
}

export interface PendingDecisionOptionV2 {
  value: unknown
  label: string
  description: string
  technical_value: string | null
}

export type DecisionControlKindV4 = 'single_select' | 'multi_select' | 'boolean' | 'resource_picker' | 'file_upload' | 'date' | 'number' | 'free_text'
export type ParameterSemanticKindV4 = 'design_config' | 'run_input' | 'derived_input' | 'stage_output' | 'approval'
export interface DecisionOptionV4 { id: string; value: unknown; label: string; description: string; recommended: boolean; source: string }
export interface DecisionQuestionV4 {
  id: string; fact_key: string; label: string; description: string; parameter_kind: ParameterSemanticKindV4; control: DecisionControlKindV4
  options: DecisionOptionV4[]; default_value: unknown | null; allow_custom: boolean; min_selections: number; max_selections: number; validation_schema: JsonObject; depends_on: string[]
}
export interface AssumedDecisionV4 { fact_key: string; value: unknown; source: string; reason: string }
export interface DecisionBundleV4 { id: string; requirement_revision: number; content_sha256: string; questions: DecisionQuestionV4[]; assumed: AssumedDecisionV4[] }

export interface FieldDisplayV2 {
  key: string
  label: string
  description: string
}

export interface RiskDecisionV2 {
  subject_id: string
  decision: 'allowed' | 'requires_confirmation' | 'forbidden'
  level: 'low' | 'medium' | 'high' | 'critical'
  score: number
  reasons: string[]
  required_fact_keys: string[]
  safe_alternative_ids: string[]
}

export interface PlanCapabilityRefV2 {
  id: string
  version: string
  display_name: string
  reason: string
}

export interface AgentPlanItemV2 {
  id: string
  order: number
  title: string
  description: string
  status: 'ready' | 'needs_input' | 'blocked' | 'excluded'
  required_inputs: string[]
  expected_outputs: string[]
  input_fields?: FieldDisplayV2[]
  output_fields?: FieldDisplayV2[]
  selected_capability: PlanCapabilityRefV2 | null
  alternative_capabilities: PlanCapabilityRefV2[]
  depends_on: string[]
  risk_level: 'low' | 'medium' | 'high' | 'critical'
  blocking_reason: string | null
}

export interface AgentPlanReviewV2 {
  revision: number
  title: string
  objective: string
  summary: string
  items: AgentPlanItemV2[]
  included_scope: string[]
  excluded_scope: string[]
  assumptions: string[]
  risks: string[]
  pending_decision: PendingDecisionV2 | null
  decision_bundle?: DecisionBundleV4 | null
  confirmable: boolean
  validation_summary: string[]
}

export interface AgentSolutionV2 {
  id: string
  name: string
  goal: string
  target_users: string[]
  business_steps: string[]
  assumptions: string[]
  risks: RiskDecisionV2[]
  pending_decision: PendingDecisionV2 | null
  plan_review: AgentPlanReviewV2 | null
  status: 'DRAFT' | 'READY' | 'CONFIRMED' | 'SUPERSEDED'
  requirement_revision: number
}

export type TurnIntentTypeV2 =
  | 'DIRECT_ANSWER'
  | 'EXPLORE_WORKFLOW'
  | 'CREATE_AGENT'
  | 'MODIFY_AGENT'
  | 'ASK_ABOUT_PLAN'
  | 'ANSWER_PENDING_DECISION'
  | 'CONFIRM_PLAN'
  | 'RUN_SANDBOX'
  | 'RELEASE_AGENT'
  | 'CANCEL_OR_STOP'
  | 'UNCLEAR'

export interface TurnIntentDecisionV2 {
  type: TurnIntentTypeV2
  confidence: number
  source: string
  should_plan: boolean
  should_mutate_requirement: boolean
  evidence: string[]
}

export type WorkflowNodeKindV2 =
  | 'start'
  | 'end'
  | 'capability'
  | 'skill'
  | 'subgraph'
  | 'router'
  | 'join'
  | 'validator'
  | 'human_task'
  | 'adapter'
  | 'business_stage'
  | 'START'
  | 'END'
  | 'BUSINESS_STAGE'
  | 'ROUTER'
  | 'JOIN'
  | 'HUMAN_GATE'

export interface BusinessStageSpec {
  id: string
  name: string
  objective: string
  input_schema: JsonObject
  output_schema: JsonObject
  acceptance_policy: {
    min_confidence: number | null
    evidence_field: string | null
  }
  execution_policy: {
    mode: 'AUTO' | 'HUMAN' | 'ASSISTED' | 'AUTO_WITH_HUMAN_FALLBACK'
    allowed_provider_types: Array<'function' | 'http' | 'mcp' | 'container' | 'agent'>
    acceptable_package_statuses: Array<'verified' | 'stable'>
    max_automation_attempts: number
    provider_timeout_seconds: number
    max_total_cost: number | null
    allowed_side_effects: Array<'none' | 'read' | 'external_read' | 'notify' | 'write' | 'destructive'>
    allowed_data_classes: string[] | null
    allow_external_transfer: boolean
    allow_approval_required: boolean
    max_failure_impact: 'low' | 'medium' | 'high'
    allow_agent_delegation: boolean
    max_delegation_depth: number
    failure_actions: Record<string, 'RETRY_SAME_PROVIDER' | 'TRY_NEXT_PROVIDER' | 'DISPATCH_HUMAN_TASK' | 'FAIL_STAGE'>
  }
  human_task_template: { title: string; instructions: string; deadline_seconds: number | null } | null
  provider_requirements?: JsonObject
  source_message_ids?: string[]
  requirement_revision?: number
}

export interface WorkflowNodeRefV2 {
  id: string
  version: string
  content_sha256: string | null
}

export interface WorkflowNodeV2 {
  id: string
  kind: WorkflowNodeKindV2
  ref: WorkflowNodeRefV2 | null
  bindings: Record<string, unknown>
  input_schema: JsonObject
  output_schema: JsonObject
  config: JsonObject
  metadata: JsonObject
  stage?: BusinessStageSpec | null
}

export interface WorkflowEdgeV2 {
  id: string
  source: string
  target: string
  control: {
    type: 'success' | 'condition' | 'failure' | 'timeout' | 'fallback' | 'human_decision' | 'SUCCESS' | 'CONDITION' | 'HUMAN_DECISION'
    route: string | null
    default: boolean
    expression: JsonObject | null
  }
  data_mapping?: Array<{
    source_path: string
    target_path: string
    required: boolean
  }>
}

export interface WorkflowDraftV2 {
  id: string
  session_id: string
  capability_refs: WorkflowNodeRefV2[]
  requirement_bindings: Record<string, string>
  graph: {
    schema_version: 'workflow.graph.v2' | 'workflow.graph.v3' | 'workflow.graph.v4'
    id: string
    revision: number
    name: string
    entrypoints: Array<{
      id: string
      start_node: string
      input_schema: JsonObject
      output_schema: JsonObject
      input_ui_schema?: JsonObject
    }>
    nodes: WorkflowNodeV2[]
    edges: WorkflowEdgeV2[]
    metadata: JsonObject
  }
  explanations: string[]
  risk_decisions: RiskDecisionV2[]
  pending_decision: PendingDecisionV2 | null
  validation_errors: string[]
}

export interface GraphPatchV4 {
  id: string
  session_id: string
  base_revision: number
  patch_sha256: string
  status: 'PROPOSED' | 'VALIDATING' | 'VALIDATED' | 'INVALID' | 'APPLIED' | 'REJECTED' | 'SUPERSEDED'
  operations: JsonObject[]
  validation_errors: string[]
}

export interface GraphCandidateViewV4 {
  session_id: string
  committed_revision: number
  committed_graph: WorkflowDraftV2['graph'] | null
  candidate_graph: WorkflowDraftV2['graph']
  pending_patch: GraphPatchV4
  node_changes: Array<{ node_id: string; change: 'ADDED' | 'MODIFIED' | 'DELETED' }>
}

export interface WorkflowSandboxRunV2 {
  id: string
  draft_id: string
  workspace_id: string
  mode: 'contract_mock' | 'referenced_capabilities'
  status: 'RUNNING' | 'SUCCEEDED' | 'FAILED'
  input: JsonObject
  output: JsonObject
  node_runs: Array<{
    node_id: string
    capability_id: string | null
    status: 'SUCCEEDED' | 'FAILED' | 'SKIPPED'
    input_fields: string[]
    output_fields: string[]
    error: string | null
  }>
  validation_errors: string[]
  started_at: string
  finished_at: string | null
}

export interface WorkflowReleaseV2 {
  id: string
  draft_id: string
  session_id: string
  workspace_id: string
  graph_id: string
  version: string
  status: 'PUBLISHED'
  graph_sha256: string
  package_sha256: string
  object_key: string
  capability_lock: WorkflowNodeRefV2[]
  package_lock: Array<{ id: string; version: string; content_sha256: string }>
  published_at: string
}

export type WorkflowRunStatusV2 =
  | 'QUEUED'
  | 'RUNNING'
  | 'WAITING_USER'
  | 'WAITING_EXTERNAL'
  | 'SUCCEEDED'
  | 'FAILED'
  | 'CANCELLED'

export interface WorkflowRunEventV2 {
  id: string
  run_id: string
  sequence: number
  event_type: string
  status: WorkflowRunStatusV2
  node_id: string | null
  capability_id: string | null
  payload: JsonObject
  occurred_at: string
}

export interface WorkflowRunV2 {
  id: string
  release_id: string
  workspace_id: string
  graph_id: string
  graph_version: string
  entrypoint_id: string
  status: WorkflowRunStatusV2
  input: JsonObject
  output: JsonObject | null
  error: JsonObject | null
  waiting_node_id: string | null
  waiting_task_id?: string | null
  trace_id: string
  events: WorkflowRunEventV2[]
  created_at: string
  updated_at: string
}

export type GraphNodeRuntimeStatus =
  | 'IDLE'
  | 'QUEUED'
  | 'RUNNING'
  | 'INTERRUPTED'
  | 'SUCCEEDED'
  | 'FAILED'
  | 'SKIPPED'
  | 'CANCELLED'

export interface GraphRunEvent {
  source_event_id: string
  sequence: number
  run_id: string
  thread_id: string
  checkpoint_id: string | null
  namespace: string
  step: number | null
  type: 'run.queued' | 'run.started' | 'node.started' | 'node.succeeded' | 'node.failed' | 'node.interrupted' | 'edge.traversed' | 'checkpoint.created' | 'run.succeeded' | 'run.failed' | 'run.cancelled' | 'run.waiting_external' | 'stage.providers_resolved' | 'stage.provider_selected' | 'stage.provider_failed' | 'stage.delegation_required' | 'stage.succeeded'
  node_id: string | null
  edge_id: string | null
  task_id: string | null
  attempt: number | null
  status: WorkflowRunStatusV2
  payload: JsonObject
  occurred_at: string
}

export interface GraphNodeTask {
  task_id: string
  attempt: number
  status: GraphNodeRuntimeStatus
  checkpoint_id: string | null
  input: JsonObject
  output: JsonObject
  metrics: JsonObject
  error: string | null
  started_at: string | null
  finished_at: string | null
}

export interface NodeRuntimeAggregate {
  node_id: string
  namespace: string
  status: GraphNodeRuntimeStatus
  attempt_count: number
  tasks: GraphNodeTask[]
}

export interface EdgeRuntimeState {
  edge_id: string
  status: 'IDLE' | 'ACTIVE' | 'TRAVERSED' | 'FAILED'
  traversal_count: number
}

export interface GraphInterrupt {
  interrupt_id: string
  node_id: string
  namespace: string
  checkpoint_id: string | null
  value: JsonObject
}

export interface GraphTopology {
  run_id: string
  graph_sha256: string
  graph: WorkflowDraftV2['graph']
}

export interface GraphRunSnapshot {
  run_id: string
  thread_id: string
  status: WorkflowRunStatusV2
  latest_checkpoint_id: string | null
  nodes: NodeRuntimeAggregate[]
  edges: EdgeRuntimeState[]
  interrupts: GraphInterrupt[]
  next_nodes: string[]
}

export interface CheckpointSummary {
  checkpoint_id: string
  sequence: number
  step: number
  node_id: string | null
  namespace: string
  created_at: string
}

export interface GraphCheckpointState {
  run_id: string
  checkpoint_id: string
  values: JsonObject
  next_nodes: string[]
  redacted: boolean
}

export type HumanTaskStatus = 'OPEN' | 'ASSIGNED' | 'CLAIMED' | 'SUBMITTED' | 'NEEDS_REVISION' | 'COMPLETED' | 'EXPIRED' | 'CANCELLED'

export interface HumanTask {
  id: string
  workspace_id: string
  run_id: string
  stage_id: string
  node_id: string
  delegation_sequence: number
  status: HumanTaskStatus
  version: number
  request: {
    objective: string
    instructions: string
    input: JsonObject
    partial_result: JsonObject
    output_schema: JsonObject
    acceptance_policy: JsonObject
    deadline_seconds: number | null
    delegation_depth: number
    resume_context: JsonObject
  }
  assigned_to?: string | null
  assigned_by?: string | null
  assigned_at?: string | null
  claimed_by: string | null
  claimed_at: string | null
  submitted_output: JsonObject | null
  validation_errors: string[]
  deadline_at: string | null
  created_at: string
  updated_at: string
}

export interface ProviderResolutionCandidate {
  capability_id: string
  capability_version: string
  capability_sha256: string
  package_id: string
  package_version: string
  package_sha256: string
  provider_type: 'function' | 'http' | 'mcp' | 'container'
  score: number
  reasons: string[]
  risk: JsonObject
}

export interface StageExecutionAttempt {
  attempt: number
  provider: ProviderResolutionCandidate | null
  status: 'RUNNING' | 'SUCCEEDED' | 'FAILED' | 'DELEGATION_REQUIRED' | 'WAITING_EXTERNAL'
  failure_category: string | null
  raw_output: JsonObject
  validation_errors: string[]
}

export interface StageExecution {
  run_id: string
  stage_id: string
  node_id: string
  status: 'IDLE' | 'RUNNING' | 'WAITING_EXTERNAL' | 'SUCCEEDED' | 'FAILED'
  attempts: StageExecutionAttempt[]
  standard_output: JsonObject | null
  human_task_id: string | null
  rejected_candidates: JsonObject[]
}

export interface AgentSessionViewV2 {
  id: string
  workspace_id: string
  phase: AgentSessionPhase
  messages: AgentSessionMessage[]
  requirement_context: {
    session_id: string
    revision: number
    facts: RequirementFactV2[]
  }
  understanding: JsonObject
  solution: AgentSolutionV2 | null
  pending_decision: PendingDecisionV2 | null
  decision_bundle?: DecisionBundleV4 | null
  draft: WorkflowDraftV2 | null
  sandbox_run: WorkflowSandboxRunV2 | null
  release: WorkflowReleaseV2 | null
  graph_candidate?: GraphCandidateViewV4 | null
  last_intent?: TurnIntentDecisionV2 | null
  events: JsonObject[]
}

export type AgentSessionStreamEventV2 =
  | { stage: string; label: string }
  | { message_id: string; delta: string }
  | { session: AgentSessionViewV2 }
  | { detail: string }
