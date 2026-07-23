export interface ManifestNode {
  id: string
  capability: { id: string; version: string; content_sha256?: string }
  timeout_seconds: number
  config: Record<string, unknown>
}

export interface ManifestEdge {
  source: string
  target: string
}

export interface SolutionManifest {
  id: string
  version: string
  nodes: ManifestNode[]
  edges: ManifestEdge[]
  entrypoints: Array<{ name: string }>
}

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
