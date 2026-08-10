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
}

export interface WorkflowEdgeV2 {
  id: string
  source: string
  target: string
  control: {
    type: 'success' | 'condition' | 'failure' | 'timeout' | 'fallback' | 'human_decision'
    route: string | null
    default: boolean
    expression: JsonObject | null
  }
  data_mapping: Array<{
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
    schema_version: 'workflow.graph.v2'
    id: string
    revision: number
    name: string
    entrypoints: Array<{
      id: string
      start_node: string
      input_schema: JsonObject
      output_schema: JsonObject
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
  type: 'run.queued' | 'run.started' | 'node.started' | 'node.succeeded' | 'node.failed' | 'node.interrupted' | 'edge.traversed' | 'checkpoint.created' | 'run.succeeded' | 'run.failed' | 'run.cancelled'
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
  draft: WorkflowDraftV2 | null
  sandbox_run: WorkflowSandboxRunV2 | null
  release: WorkflowReleaseV2 | null
  last_intent?: TurnIntentDecisionV2 | null
  events: JsonObject[]
}

export type AgentSessionStreamEventV2 =
  | { stage: string; label: string }
  | { message_id: string; delta: string }
  | { session: AgentSessionViewV2 }
  | { detail: string }
