export interface ManifestNode {
  id: string
  capability: { id: string; version: string; content_sha256?: string }
  timeout_seconds: number
  config: Record<string, unknown>
  input_mapping?: Record<string, string>
  output_mapping?: Record<string, string>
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
  entrypoints: Array<{ name: string; start_nodes?: string[] }>
  business_blocks?: BusinessBlockSpec[]
}

export interface BusinessBlockSpec {
  id: string
  display_name: string
  description: string
  node_ids: string[]
  execution_mode: 'static' | 'dynamic'
  customer_configurable: boolean
}

export interface CapabilityManifest {
  id: string
  version: string
  content_sha256?: string
  display_name: string
  description: string
  tags: string[]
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

export interface DesignTurnResult {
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
  execution_plan: ExecutionPlan | null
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
