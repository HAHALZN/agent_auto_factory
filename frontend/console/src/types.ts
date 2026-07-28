export interface ManifestNode {
  id: string
  capability: { id: string; version: string; content_sha256?: string }
  timeout_seconds: number
  config: Record<string, unknown>
  input_mapping?: Record<string, string>
  output_mapping?: Record<string, string>
  allowed_capabilities?: Array<{
    id: string
    version: string
    content_sha256?: string | null
  }> | null
  resource_bindings?: Record<
    string,
    { id: string; version: string; content_sha256: string }
  >
}

export interface ManifestEdge {
  source: string
  target: string
  condition?: Record<string, unknown> | null
}

export interface SolutionManifest {
  id: string
  version: string
  name?: string
  description?: string
  nodes: ManifestNode[]
  edges: ManifestEdge[]
  entrypoints: Array<{
    name: string
    input_schema_ref?: string
    output_schema_ref?: string
    start_nodes?: string[]
  }>
  business_blocks?: BusinessBlockSpec[]
}

export interface BusinessBlockSpec {
  id: string
  display_name: string
  goal?: string
  description: string
  i18n?: Record<string, {
    display_name: string
    goal: string
    description: string
  }>
  node_ids: string[]
  execution_mode: 'static' | 'dynamic'
  customer_configurable: boolean
}

export interface BusinessBlockDetail {
  id: string
  title: string
  goal: string
  description: string
  nodeIds: string[]
  executionMode: 'static' | 'dynamic' | null
}

export interface CapabilityManifest {
  id: string
  version: string
  content_sha256?: string
  kind: 'task' | 'tool' | 'agent' | 'evaluator'
  display_name: string
  description: string
  tags: string[]
  business_examples?: string[]
  i18n?: Record<string, {
    display_name: string
    description: string
    business_examples: string[]
  }>
  requires: string[]
  provides: string[]
  config_schema?: Record<string, unknown>
  customer_overridable_fields?: string[]
  resource_slots?: Array<{
    name: string
    resource_type: string
    required: boolean
    description: string
    customer_versionable: boolean
  }>
  execution_profile?: {
    p50_seconds: number
    p95_seconds: number
    hard_timeout_seconds: number
    expected_fan_out: number
    resource_type: string
    scheduling: string
    requires_interaction: boolean
  }
}

export interface ModelRuntimeStatus {
  configured: boolean
  mode: 'llm' | 'deterministic'
  model: string | null
}

export type AgentAdvisorFocus = 'goal' | 'budget' | 'capabilities'

export type ConversationIntent =
  | 'GENERAL_QA'
  | 'CAPABILITY_QA'
  | 'WORKFLOW_BUILD'
  | 'WORKFLOW_EDIT'

export type RequirementAgentMode =
  | 'general'
  | 'requirement_discovery'
  | 'build_confirmation'
  | 'designing'
  | 'agent_configuration'
  | 'sandbox_diagnosis'

export type GeneralQuestionKind =
  | 'GREETING'
  | 'PLATFORM_OVERVIEW'
  | 'WORKFLOW_EXAMPLES'
  | 'USAGE_HELP'
  | 'DOMAIN_EXPLANATION'
  | 'OUT_OF_SCOPE'
  | 'CLARIFY'

export interface ConversationSuggestedAction {
  action: 'inspect_capability' | 'start_workflow_build' | 'fill_conversation_draft'
  label: string
  message: string
}

export interface ConversationRouteResponse {
  intent: ConversationIntent
  question_kind: GeneralQuestionKind | null
  reply: string
  context_hint: string | null
  suggested_actions: ConversationSuggestedAction[]
  capabilities: CapabilityManifest[]
  mode: RequirementAgentMode
  confirmed_facts: Record<string, unknown>
  missing_facts: string[]
  build_ready: boolean
}

export interface ConversationStreamDisplay {
  title: string
  summary: string | null
  status: string | null
  node_id: string | null
  capability_id: string | null
}

export interface ConversationStreamEvent {
  schema_version: 'conversation-stream.event.v1'
  event_id: string
  seq: number
  event_type:
    | 'assistant.delta'
    | 'assistant.completed'
    | 'task.lifecycle'
    | 'workflow.step'
    | 'artifact.available'
    | 'operation.error'
  occurred_at: string
  correlation_id: string | null
  display: ConversationStreamDisplay
  payload: Record<string, unknown>
}

export interface GraphLayoutNode {
  node_id: string
  x: number
  y: number
}

export interface GraphLayout {
  nodes: GraphLayoutNode[]
}

export type GraphCommand = Record<string, unknown> & { command: string }

export interface RequirementView {
  id: string
  status: string
  current_version: number
  spec: Record<string, unknown>
}

export interface BuildView {
  id: string
  status: string
  current_manifest_revision: number | null
  manifest: SolutionManifest | null
  layout?: GraphLayout
  business_task_id?: string | null
}

export interface DeploymentView {
  id: string
  build_id: string
  solution_id: string
  solution_version: string
  release_artifact_sha256: string
  name: string
  exposure: 'private' | 'public'
  endpoint: string
  chat_endpoint: string
  status: 'QUEUED' | 'BUILDING' | 'STARTING' | 'READY' | 'FAILED' | 'STOPPED' | 'SUPERSEDED'
  image_ref: string | null
  image_digest: string | null
  container_name: string | null
  replicas: number
  max_concurrency: number
  auth_policy: string
  health_detail: Record<string, unknown>
  failure_detail: string | null
  created_at: string
  updated_at: string
}

export interface BusinessTaskView {
  business_task_id: string
  status: string
  result: Record<string, unknown> | null
  error: Record<string, unknown> | null
}

export interface ClarificationQuestion {
  id: string
  question: string
  category: string
  blocking_level: 'draft' | 'test' | 'release'
  suggested_answers: string[]
}

export interface RequirementReadinessReport {
  ready_for_draft: boolean
  ready_for_test: boolean
  ready_for_release: boolean
  draft_gaps: string[]
  test_gaps: string[]
  release_gaps: string[]
}

export interface ExecutionSegment {
  id: string
  target: 'LANGGRAPH' | 'BACKGROUND_TASK'
  node_ids: string[]
  estimated_p95_seconds: number
  hard_timeout_seconds: number
  reasons: string[]
}

export interface ExecutionPlan {
  manifest_sha256: string
  segments: ExecutionSegment[]
  critical_path_p95_seconds: number
}

export interface DesignMessageView {
  id: string
  sequence: number
  role: 'user' | 'assistant'
  content: string
  business_task_id: string | null
  requirement_version: number
  manifest_revision: number
  created_at: string
}

export interface DesignSessionView {
  build_id: string
  requirement_id: string
  requirement_version: number
  manifest_revision: number
  build_status: string
  requirement_status: string
  business_task_id: string | null
  requirement: Record<string, unknown>
  manifest: SolutionManifest | null
  latest_readiness: RequirementReadinessReport | null
  latest_execution_plan: ExecutionPlan | null
}

export interface DesignTurnAccepted {
  build_id: string
  requirement_id: string
  business_task_id: string
  requirement_version: number
  manifest_revision: number
  status: string
}

export interface CapabilityAnswer {
  selected_node_ids: string[]
  capability_refs: Array<{
    id: string
    version: string
    content_sha256?: string | null
  }>
  answer: string
  purpose: string
  business_value: string[]
  required_inputs: string[]
  produced_outputs: string[]
  upstream_nodes: string[]
  downstream_nodes: string[]
  removal_impact: string[]
  limitations: string[]
  uses_model: boolean
  execution_mode: 'deterministic' | 'model' | 'mixed'
}

export interface AgentAnswer {
  selected_node_ids: string[]
  answer: string
  goals: string[]
  allowed_capabilities: Array<{
    id: string
    version: string
    content_sha256?: string | null
  }>
  upstream_nodes: string[]
  downstream_nodes: string[]
  removal_impact: string[]
  max_steps: number | null
  max_total_seconds: number | null
  max_model_tokens: number | null
  editable: boolean
}

export type SmartDeleteStrategy =
  | 'BYPASS'
  | 'REPLACE'
  | 'CASCADE_REMOVE'
  | 'RELAX_OUTPUT'

export interface SmartDeleteImpact {
  selected_node_ids: string[]
  directly_affected_nodes: string[]
  transitively_affected_nodes: string[]
  missing_inputs: Record<string, string[]>
  disconnected_nodes: string[]
  lost_outputs: string[]
  protected_reasons: string[]
  summary: string[]
}

export interface SmartDeleteOption {
  option_id: string
  title: string
  strategy: SmartDeleteStrategy
  commands: GraphCommand[]
  manifest: SolutionManifest
  removed_nodes: string[]
  replacement_nodes: string[]
  changed_edges: string[]
  preserved_outputs: string[]
  lost_outputs: string[]
  business_summary: string
  validation: { valid: boolean; errors: string[]; warnings: string[] }
  score: number
  recommended: boolean
}

export interface SmartDeleteAnalysis {
  instruction: string
  impact: SmartDeleteImpact
  options: SmartDeleteOption[]
}

export interface RetrievalExplanation {
  source_type: 'capability' | 'full_graph' | 'subgraph'
  source_id: string
  score: number
  reasons: string[]
}

export interface GraphOperation {
  op: string
  target_node_id?: string | null
  source_node_id?: string | null
  reason: string
}

export interface PlanCandidate {
  id: string
  manifest: SolutionManifest
  score: number
  score_breakdown: Record<string, number>
  operations: GraphOperation[]
  retrieval_explanations: RetrievalExplanation[]
  is_recommended: boolean
}

export interface MissingDecision {
  id: string
  question: string
  suggested_answers: string[]
}

export interface DesignTurnResult {
  response_kind:
    | 'CAPABILITY_ANSWER'
    | 'AGENT_ANSWER'
    | 'SMART_DELETE_ANALYSIS'
    | 'GRAPH_EDIT_PROPOSAL'
    | 'REQUIREMENT_CLARIFICATION'
    | 'GENERAL_ANSWER'
  assistant_message: string
  requirement: Record<string, unknown>
  questions: ClarificationQuestion[]
  readiness: RequirementReadinessReport
  proposal: {
    base_revision: number
    commands: GraphCommand[]
    patch: Array<Record<string, unknown>>
    manifest: SolutionManifest
    affected_nodes: string[]
    change_summary: string[]
    validation: { valid: boolean; errors: string[]; warnings: string[] }
  } | null
  capability_answer?: CapabilityAnswer | null
  agent_answer?: AgentAnswer | null
  smart_delete_analysis?: SmartDeleteAnalysis | null
  execution_plan: ExecutionPlan | null
  recommended_plan?: PlanCandidate | null
  alternative_plans?: PlanCandidate[]
  retrieval_explanations?: RetrievalExplanation[]
  pending_decision?: MissingDecision | null
  proposal_id?: string | null
}

export interface ResourceDraft {
  id: string
  workspace_id: string
  resource_id: string
  resource_type: string
  proposed_version: string
  content: Record<string, unknown>
  content_sha256: string
  status: 'PENDING_APPROVAL' | 'APPROVED' | 'REJECTED'
  target_node_id: string
  target_slot: string
}

export interface CustomizationRequestView {
  id: string
  build_id: string
  workspace_id: string
  status:
    | 'PENDING'
    | 'ANALYZING'
    | 'PROPOSAL_READY'
    | 'APPLIED'
    | 'NEEDS_CAPABILITY'
    | 'NEEDS_RESOURCE'
    | 'REJECTED'
  request: Record<string, unknown>
  decision: Record<string, unknown> | null
  proposal: (NonNullable<DesignTurnResult['proposal']> & {
    mode?: string
    affected_block_ids?: string[]
    scope_expansion?: {
      required: boolean
      reason: string
      confirmed: boolean
    } | null
    resource_drafts?: ResourceDraft[]
    capability_gap?: { description: string } | null
  }) | null
  proposal_id: string | null
  business_task_id: string | null
  retry_count: number
  created_at: string
  updated_at: string
}

export interface ReviewView {
  id: string
  status: string
  clinical_signoff: boolean
}

export interface RunView {
  id: string
  status: string
  result: Record<string, unknown> | null
  error: Record<string, unknown> | null
}

export interface TimelineEvent {
  event_id: string
  event_type: string
  occurred_at: string
  detail: Record<string, unknown>
}
