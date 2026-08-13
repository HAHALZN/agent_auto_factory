# V5 Contracts, Database Foundation, and Reset Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Freeze every public V5 contract, persistence table skeleton, API schema, generated TypeScript type, fixture format, reset guard, and verifiable Foundation hash required for P2-P9 to develop without changing shared foundations.

**Architecture:** Add strict, runtime-neutral Pydantic V5 contracts in five focused modules; map them to additive tenant-scoped Control/Runtime and Algorithm ORM table skeletons; and create exactly one new revision on each existing Alembic chain. Mount schema-only `/api/v5` and `/internal/v5` routers whose handlers return a typed `501`, reject every V2/V3/V4 run start with a typed `410`, export deterministic schemas/OpenAPI/TypeScript, and attest the resulting Foundation payload with canonical hashes. P1 creates no authoring, compiler, registry, resolver, executor, runtime-transition, dataset-promotion, or console behavior; P2-P9 fill those frozen interfaces and tables.

**Tech Stack:** Python 3.11-3.12, Pydantic v2, FastAPI, SQLAlchemy 2 async ORM, PostgreSQL JSONB/RLS, Alembic 1.14, pytest 8, Testcontainers, `openapi-typescript` 7, TypeScript 5.8, GNU Make, Git, SHA-256.

## Global Constraints

- Python remains `>=3.11,<3.13`; Alembic remains `>=1.14,<2`; no dependency is added.
- Public Pydantic models use `StrictModel`, `extra="forbid"`, explicit `schema_version`, UTC-aware `datetime`, `Sha256`, and JSON-safe fields.
- Contract identity is immutable `(id, version, content_sha256)`; mutable lifecycle status is stored outside the content being hashed. `resource_content_sha256(model)` hashes canonical JSON after excluding exactly the top-level fields `content_sha256`, `content_hash`, `request_sha256`, `result_sha256`, `status`, `validation_errors`, `created_by`, `created_at`, `updated_by`, `updated_at`, `confirmed_by`, and `confirmed_at`; nested content is unchanged.
- `Goal`, `Workflow`, `Stage`, and `ActionContract` contain no Provider, Executor, Prompt, model route, secret, or open-Catalog selection.
- Capability semantics, Provider implementation, Capability/Provider Binding, Provider Executor, and Human Provider Template remain distinct resources.
- Runtime inputs contain an immutable `ExecutionPlanSnapshot`; runtime contracts expose no open-Catalog lookup or dynamic code-registration field.
- A Human Provider performs `ACTION_WORK`; `HUMAN_GATE` performs `GATE_DECISION`; neither substitutes for the other.
- `POLICY_BLOCKED` has no Human or Agent fallback and is never downgraded to `GAP` or `HUMAN_COVERED`.
- Process Capture records are Reference Process Data by default; only an explicit governed review produces Gold Dataset membership.
- V5 public error codes, event names, and status enums are frozen exactly like request/response models.
- Every V5 workspace-owned table has `workspace_id`, an index beginning with `workspace_id`, `ENABLE ROW LEVEL SECURITY`, `FORCE ROW LEVEL SECURITY`, and a `USING` plus `WITH CHECK` policy bound to `current_setting('app.workspace_id', true)`.
- Control and Algorithm Alembic directories each finish with exactly one head; P2-P9 must not create another migration or change the P1 table skeleton.
- The only canonical Foundation manifests are `contracts/foundation/v5-foundation.json` and `contracts/fixtures/v5/foundation-manifest.json`. Generated JSON Schema, OpenAPI, TypeScript, Foundation fixtures, and these two manifests are generated files; downstream plans never hand-edit them. No `freeze-manifest.json`, `foundation/v5/` manifest directory, alias, or alternate manifest filename is created.
- `APP_ENV=production` always rejects `v5-data-reset` before creating a database engine or object-store client; non-production also requires `MAINTENANCE_WINDOW=1`.
- V2, V3, and V4 run creation is explicitly unsupported after P1. It returns HTTP `410` with `error.code="UNSUPPORTED_WORKFLOW_VERSION"`; it never upgrades, reinterprets, queues, or executes the release.
- **The approved V5 program's explicit V2/V3/V4 run rejection overrides the older target-architecture wording that historical releases remain executable.** No historical-run compatibility adapter is retained.
- Delete `CapabilitySpec.provider` and its `migrate_legacy_entrypoint` adapter. Do not introduce a replacement compatibility field or translate old package payloads.
- P1 may create route signatures and `501 FOUNDATION_BEHAVIOR_NOT_IMPLEMENTED` handlers only. P2-P9 own all successful endpoint behavior.
- P1 may create ORM classes, constraints, indexes, RLS, grants, and empty tables only. It does not create repositories, state machines, matching logic, compilers, dispatchers, workers, metrics, promotion decisions, or UI behavior.
- Preserve unrelated working-tree changes. Run each `git add` command with the exact paths listed and inspect `git diff --cached` before each planned commit.

---

## Scope Boundaries

P1 freezes structure, names, types, hashes, and safety guards. The following behavior is explicitly deferred:

| Plan | Behavior deferred from P1 |
|---|---|
| P2 | Conversation planning, patch validation/application, candidate diff, confirmation, immutable revision creation |
| P3 | Human-first Build Candidate generation, binding confirmation, compilation, release review, Snapshot construction |
| P4 | Run scheduling, ActionExecution transitions, Human Task lifecycle, validation, checkpoint/resume, idempotent replay |
| P5 | Registry CRUD/state transitions, decorators, entry-point discovery, executor deployment and worker execution |
| P6 | V5 console, stores, adapters, views, forms, graph rendering, debugger behavior |
| P7 | Cross-plan wiring, real successful V5 routes, final generated artifacts, Compose/seed/readiness and Human-only E2E |
| P8 | Requirement derivation, matching, gaps, candidate ranking, governance evaluation and automatic invocation |
| P9 | Capture ingestion/projection, dataset curation/review, Shadow/Assisted/Active promotion and degradation |

## Explicit File Structure

### Contract source and tests

| Path | Action | Single responsibility |
|---|---|---|
| `contracts/python/agent_contracts/src/agent_contracts/v5_common.py` | Create | V5 references, canonical resource hashing, error envelope, public enums, event names, fixture/manifest models |
| `contracts/python/agent_contracts/src/agent_contracts/v5_workflow.py` | Create | Goal, Workflow, immutable WorkflowRevision, Stage, Action, StageFlow, validation, Workflow/StageFlow Patch and `WorkflowCandidateView` contracts |
| `contracts/python/agent_contracts/src/agent_contracts/v5_build.py` | Create | Build requests/review/compile job, Binding, Snapshot topology/Gates, registry item/version/transition/import, executor and Human template contracts |
| `contracts/python/agent_contracts/src/agent_contracts/v5_runtime.py` | Create | Run lifecycle, versioned ActionExecution, locked worker execution, Invocation lease/result, Human claim/submission, resume/cancel, queue/event/checkpoint and debugger contracts |
| `contracts/python/agent_contracts/src/agent_contracts/v5_governance.py` | Create | Resolution, Requirement, Gap, GovernanceDecision, Process Capture, metrics, Dataset review/adjudication and promotion/drift contracts |
| `contracts/python/agent_contracts/src/agent_contracts/__init__.py` | Modify | Export every frozen V5 public symbol |
| `contracts/python/agent_contracts/src/agent_contracts/v2.py` | Modify | Remove `CapabilitySpec.provider` and the legacy entrypoint/provider migration validator |
| `contracts/tests/test_v5_workflow_contracts.py` | Create | Revision/Candidate/Workflow/Stage/Action/Patch contract invariants and forbidden alias test |
| `contracts/tests/test_v5_build_contracts.py` | Create | Registry lifecycle/import, Build/compile and Snapshot topology/Gate invariants |
| `contracts/tests/test_v5_runtime_contracts.py` | Create | Runtime lifecycle, locked execution, claim/submission/debugger and Snapshot-only invariants |
| `contracts/tests/test_v5_governance_contracts.py` | Create | Resolution, policy, gap, capture/metrics, dataset review and promotion invariants |
| `contracts/tests/test_v2_contracts.py` | Modify | Assert semantic `CapabilitySpec` has no Provider and rejects legacy payloads |

### Persistence and migrations

| Path | Action | Single responsibility |
|---|---|---|
| `backend/packages/agent_sdk/src/agent_sdk/db/v5_models.py` | Create | Control/Runtime V5 ORM table skeletons |
| `backend/migrations/env.py` | Modify | Import V5 metadata into Control autogeneration |
| `backend/migrations/versions/0027_v5_foundation.py` | Create | Control/Runtime V5 tables, constraints, indexes, RLS and grants |
| `algorithm/services/algorithm_api/src/algorithm_api/v5_models.py` | Create | Algorithm V5 authoring/capture/dataset ORM table skeletons |
| `algorithm/services/algorithm_api/src/algorithm_api/database.py` | Modify | Set transaction-local Algorithm workspace scope |
| `algorithm/migrations/env.py` | Modify | Import V5 Algorithm metadata and compare all schemas |
| `algorithm/migrations/versions/0009_v5_foundation.py` | Create | Algorithm V5 tables, constraints, indexes, RLS and grants |
| `backend/tests/unit/test_v5_model_metadata.py` | Create | Table/column/constraint/index parity without a database |
| `backend/tests/integration/test_v5_foundation_migrations.py` | Create | Empty-database upgrades, one-head checks and cross-workspace RLS denial |

### API/version safety

| Path | Action | Single responsibility |
|---|---|---|
| `backend/services/control_api/src/control_api/v5.py` | Create | Public `/api/v5` schema-only router |
| `backend/services/runtime_api/src/runtime_api/v5.py` | Create | Internal `/internal/v5` Run/task/resume/cancel/debugger schema-only router |
| `algorithm/services/algorithm_api/src/algorithm_api/v5.py` | Create | Internal `/internal/v5` authoring schema-only router |
| `backend/services/capability_worker/src/capability_worker/v5.py` | Create | Internal `/internal/v5/invocations` locked-execution schema-only router |
| `backend/services/control_api/src/control_api/main.py` | Modify | Mount V5 router and replace V2/V3/V4 run starters with typed rejection |
| `backend/services/runtime_api/src/runtime_api/main.py` | Modify | Mount V5 router and reject internal V2/V3/V4 run starters |
| `algorithm/services/algorithm_api/src/algorithm_api/main.py` | Modify | Mount Algorithm V5 router |
| `backend/services/capability_worker/src/capability_worker/main.py` | Modify | Mount Worker V5 schema-only router |
| `backend/tests/unit/test_v5_api_skeleton.py` | Create | OpenAPI paths, `501` skeleton responses and zero behavior calls |
| `backend/tests/unit/test_legacy_run_rejection.py` | Create | Exact public/internal V2/V3/V4 `410` response and no queue/database calls |

### Reset, generation and freeze artifacts

| Path | Action | Single responsibility |
|---|---|---|
| `backend/scripts/v5_data_reset.py` | Create | Guarded irreversible non-production V2-V5 design/build/runtime data reset |
| `backend/tests/unit/test_v5_data_reset.py` | Create | Environment/head/maintenance/active-run/object deletion/reset-order safety |
| `Makefile` | Modify | Add `v5-data-reset`, deterministic generation and Foundation checks |
| `backend/scripts/export_contracts.py` | Modify | Export all V5 JSON Schemas and OpenAPI deterministically |
| `backend/scripts/freeze_v5_foundation.py` | Create | Canonical fixture manifests and Foundation hash attestation/check mode |
| `backend/tests/unit/test_freeze_v5_foundation.py` | Create | Canonical hashing, drift detection and Git-parent attestation rules |
| `frontend/console/package.json` | Modify | Add deterministic `generate:api` and `generate:api:check` scripts |
| `frontend/console/src/generated/control-api.ts` | Generate | Generated public API TypeScript |
| `frontend/console/src/generated/runtime-api.ts` | Generate | Generated internal Runtime TypeScript used by P6 mocks/debugger |
| `frontend/console/src/generated/algorithm-api.ts` | Generate | Generated internal Algorithm TypeScript used by P6 mocks |
| `frontend/console/src/generated/capability-worker.ts` | Generate | Generated locked worker TypeScript used by seam tests |
| `contracts/schemas/*.v5.json` | Generate | One JSON Schema per frozen V5 top-level model |
| `contracts/openapi/{control-api,runtime-api,algorithm-api,capability-worker}.json` | Generate | OpenAPI including every schema-only V5 route |
| `contracts/fixtures/v5/foundation/workflow-graph.v5.json` | Create | Minimal valid one-Stage/one-Action Workflow contract fixture |
| `contracts/fixtures/v5/foundation/workflow-revision.v5.json` | Create | Confirmed immutable WorkflowRevision wrapping the Workflow fixture |
| `contracts/fixtures/v5/foundation/human-build-candidate.v5.json` | Create | Minimal Human-primary Build Candidate fixture |
| `contracts/fixtures/v5/foundation/execution-plan-snapshot.v5.json` | Create | Minimal immutable Human-only Snapshot fixture consumed by P4/P6 |
| `contracts/fixtures/v5/foundation/process-capture.v5.json` | Create | Reference Process Capture envelope fixture consumed by P9 |
| `contracts/fixtures/v5/foundation/locked-provider-execution.v5.json` | Create | Fully locked worker request/result fixture consumed by P5/P8 |
| `contracts/fixtures/v5/foundation/runtime-debugger.v5.json` | Create | Queue/event/submission/checkpoint/debugger fixture consumed by P4/P6 |
| `contracts/fixtures/v5/foundation/reference-dataset.v5.json` | Create | Governed Reference Dataset/items/review fixture consumed by P9A/P9B |
| `contracts/fixtures/v5/foundation/promotion-evaluation.v5.json` | Create | Offline pending promotion with metric/policy locks consumed by P9B |
| `contracts/fixtures/v5/foundation-manifest.json` | Generate | Canonical fixture path/schema/hash manifest |
| `contracts/foundation/v5-foundation.json` | Generate | Foundation commit, heads and aggregate hashes |

## Frozen Persistence Inventory

All JSON payload columns validate against the named public contract before writes in downstream repositories. P1 does not add database triggers that duplicate Pydantic behavior.

### Control/Runtime database

| Schema/table | ORM class | Required non-mixin columns | Exact uniqueness/index contract |
|---|---|---|---|
| `control.workflow_build_candidates_v5` | `WorkflowBuildCandidateRecordV5` | `workspace_id uuid`, `workflow_revision_id uuid`, `workflow_revision_hash char(64)`, `candidate_version int`, `status varchar(30)`, `content jsonb`, `content_hash char(64)`, `confirmed_by uuid null`, `confirmed_at timestamptz null`, timestamps | unique `(workspace_id,workflow_revision_id,candidate_version)`; unique `(workspace_id,content_hash)`; `(workspace_id,status)` |
| `control.execution_binding_proposals_v5` | `ExecutionBindingProposalRecordV5` | `workspace_id`, `build_candidate_id uuid FK`, `stage_id text`, `action_id text`, `proposal_version int`, `status`, `proposal jsonb`, `content_hash`, confirmation audit, timestamps | unique `(workspace_id,build_candidate_id,action_id,proposal_version)`; `(workspace_id,status)` |
| `control.execution_bindings_v5` | `ExecutionBindingRecordV5` | `workspace_id`, `build_candidate_id uuid FK`, `stage_id text`, `action_id text`, `version int`, `strategy varchar(40)`, `binding jsonb`, `content_hash`, `created_by uuid`, timestamps | unique `(workspace_id,build_candidate_id,action_id,version)`; `(workspace_id,action_id)` |
| `control.human_provider_templates_v5` | `HumanProviderTemplateRecord` | `workspace_id`, `template_key text`, `version int`, `status`, `action_contract_sha256`, `template jsonb`, `content_sha256`, `created_by uuid` | unique `(workspace_id,template_key,version)`; `(workspace_id,status)` |
| `control.capability_definitions_v5` | `CapabilityDefinitionRecord` | `workspace_id`, `capability_key text`, `version int`, `status`, `definition jsonb`, `content_sha256`, `created_by uuid` | unique `(workspace_id,capability_key,version)`; `(workspace_id,status)` |
| `control.provider_definitions_v5` | `ProviderDefinitionRecord` | `workspace_id`, `provider_key text`, `version int`, `kind varchar(20)`, `status`, `definition jsonb`, `content_sha256`, `created_by uuid` | unique `(workspace_id,provider_key,version)`; `(workspace_id,kind,status)` |
| `control.capability_provider_bindings_v5` | `CapabilityProviderBindingRecord` | `workspace_id`, `binding_key text`, `version int`, `status`, `capability_ref jsonb`, `provider_ref jsonb`, `binding jsonb`, `content_sha256`, `created_by uuid` | unique `(workspace_id,binding_key,version)`; `(workspace_id,status)` |
| `control.provider_executors_v5` | `ProviderExecutorRecord` | `workspace_id`, `executor_key text`, `version int`, `kind varchar(40)`, `status`, `executor jsonb`, `config_sha256`, `artifact_sha256`, `content_sha256`, `created_by uuid` | unique `(workspace_id,executor_key,version)`; `(workspace_id,kind,status)` |
| `control.capability_requirements_v5` | `CapabilityRequirementRecord` | `workspace_id`, `workflow_revision_id uuid`, `stage_id text`, `action_id text`, `version int`, `requirement jsonb`, `content_sha256`, `created_by uuid`, timestamps | unique `(workspace_id,workflow_revision_id,action_id,version)`; `(workspace_id,action_id)` |
| `control.capability_gaps_v5` | `CapabilityGapRecord` | `workspace_id`, `dedupe_key char(64)`, `requirement_id uuid FK`, `workflow_revision_id uuid`, `stage_id`, `action_id`, `resolution_outcome`, `human_covered bool`, `status`, `version int`, `priority`, `owner_id uuid null`, `missing_reason`, `expected_contract jsonb`, `constraints jsonb`, `resolution jsonb null`, `created_by uuid`, timestamps | unique `(workspace_id,dedupe_key)`; `(workspace_id,status,priority)`; `(workspace_id,workflow_revision_id,action_id)` |
| `control.execution_plan_snapshots_v5` | `ExecutionPlanSnapshotRecord` | `workspace_id`, `workflow_revision_id uuid`, `workflow_revision_hash char(64)`, `build_candidate_id uuid FK`, `build_candidate_hash char(64)`, `snapshot_version int`, `content jsonb`, `content_hash char(64)`, `created_by uuid`, `created_at` | unique `(workspace_id,workflow_revision_id,build_candidate_id,snapshot_version)`; unique `(workspace_id,content_hash)` |
| `control.workflow_releases_v5` | `WorkflowReleaseRecordV5` | `workspace_id`, `version int`, `workflow_revision_id uuid`, `workflow_revision_hash`, `build_candidate_id uuid FK`, `build_candidate_hash`, `snapshot_id uuid FK`, `snapshot_hash`, `manifest jsonb`, `manifest_hash`, `package_sha256`, `object_key`, `compiler_version`, `status`, `published_by uuid`, `published_at` | unique `(workspace_id,workflow_revision_id,version)`; unique `object_key`; `(workspace_id,status)` |
| `control.workflow_compile_jobs_v5` | `WorkflowCompileJobRecordV5` | `workspace_id`, `build_candidate_id uuid FK`, `build_candidate_hash`, `workflow_revision_id uuid`, `workflow_revision_hash`, `requested_version int`, `compiler_version`, `idempotency_key`, `status`, `attempts int`, `available_at`, `lease_expires_at null`, `claimed_by null`, `result_release_id uuid null`, `error jsonb null`, `requested_by uuid`, timestamps | unique `(workspace_id,idempotency_key)`; `(workspace_id,status,available_at)`; `(workspace_id,lease_expires_at)` |
| `control.registry_lifecycle_events_v5` | `RegistryLifecycleEventRecord` | `workspace_id`, `resource_type`, `resource_id`, `resource_version int`, `sequence int`, `from_status null`, `to_status`, `actor_id uuid`, `reason`, `source_event_id`, `occurred_at` | unique `(workspace_id,resource_type,resource_id,resource_version,sequence)`; unique `(workspace_id,source_event_id)`; `(workspace_id,resource_type,occurred_at)` |
| `control.registry_imports_v5` | `RegistryImportRecord` | `workspace_id`, `bundle_id`, `bundle_version int`, `bundle_hash`, `status`, `resource_refs jsonb`, `idempotency_key`, `error jsonb null`, `imported_by uuid`, timestamps | unique `(workspace_id,bundle_id,bundle_version)`; unique `(workspace_id,idempotency_key)`; `(workspace_id,status)` |
| `runtime.workflow_runs_v5` | `WorkflowRunV5Record` | `workspace_id`, `release_id uuid FK`, `snapshot_id uuid FK`, `snapshot_sha256`, `version int`, `status`, `input jsonb`, `output jsonb null`, `error jsonb null`, `idempotency_key text`, `trace_id text`, `created_by text`, `started_at/finished_at null`, timestamps | unique `(workspace_id,idempotency_key)`; unique `(workspace_id,trace_id)`; `(workspace_id,status)` |
| `runtime.workflow_run_queue_v5` | `WorkflowRunQueueV5Record` | `workspace_id`, `run_id uuid FK`, `attempts int`, `available_at`, `lease_expires_at null`, `claimed_by null`, timestamps | unique `(workspace_id,run_id)`; `(workspace_id,available_at,lease_expires_at)` |
| `runtime.action_executions_v5` | `ActionExecutionRecord` | `workspace_id`, `run_id uuid FK`, `stage_id text`, `action_id text`, `snapshot_id uuid`, `strategy`, `status`, `version int`, `attempt int`, `input jsonb`, `standard_output jsonb null`, `validation_result jsonb null`, `error jsonb null`, timestamps | unique `(workspace_id,run_id,stage_id,action_id,attempt)`; `(workspace_id,run_id,status)` |
| `runtime.invocations_v5` | `InvocationRecord` | `workspace_id`, `action_execution_id uuid FK`, `candidate_index int`, `attempt int`, `provider_ref jsonb`, `executor_ref jsonb`, `governance_decision_id uuid FK`, `idempotency_key text`, `request_sha256 char(64)`, `request jsonb`, `result jsonb null`, `result_sha256 char(64) null`, `status`, `attempts int`, `available_at`, `lease_expires_at null`, `claimed_by null`, `error jsonb null`, `started_at/finished_at null`, timestamps | unique `(workspace_id,idempotency_key)`; `(workspace_id,action_execution_id,status)`; `(workspace_id,available_at,lease_expires_at)` |
| `runtime.human_tasks_v5` | `HumanTaskV5Record` | `workspace_id`, `action_execution_id uuid null FK`, `run_id uuid FK`, `stage_id`, `action_id null`, `gate_id null`, `kind varchar(30)`, `template_ref jsonb null`, `status`, `version int`, request/submission/validation JSON, assignment/claim/SLA audit | check exact-one target: `(kind='ACTION_WORK' AND action_id IS NOT NULL AND gate_id IS NULL) OR (kind='GATE_DECISION' AND action_id IS NULL AND gate_id IS NOT NULL)`; unique `(workspace_id,run_id,stage_id,coalesce(action_id,gate_id),version)` via expression index; `(workspace_id,status,assigned_to)` |
| `runtime.stage_checkpoints_v5` | `StageCheckpointRecord` | `workspace_id`, `run_id uuid FK`, `stage_id text`, `sequence int`, `snapshot_id uuid`, `snapshot_sha256`, `state jsonb`, `output_refs jsonb`, `validator_result jsonb`, `content_sha256`, `created_at` | unique `(workspace_id,run_id,stage_id,sequence)`; `(workspace_id,run_id)` |
| `runtime.governance_decisions_v5` | `GovernanceDecisionRecord` | `workspace_id`, `run_id uuid FK`, `action_execution_id uuid FK`, `candidate_index int`, `outcome`, `decision jsonb`, `policy_ref jsonb`, `content_sha256`, `decided_at` | unique `(workspace_id,action_execution_id,candidate_index,content_sha256)`; `(workspace_id,outcome)` |
| `runtime.human_task_submissions_v5` | `HumanTaskSubmissionRecord` | `workspace_id`, `human_task_id uuid FK`, `submission_id text`, `expected_task_version int`, `kind`, `request_sha256`, `submission jsonb`, `validation_result jsonb null`, `result_task jsonb`, `created_by uuid`, `created_at` | unique `(workspace_id,human_task_id,submission_id)`; `(workspace_id,human_task_id,created_at)` |
| `runtime.runtime_events_v5` | `RuntimeEventV5Record` | `workspace_id`, `aggregate_type varchar(50)`, `aggregate_id uuid`, `run_id uuid`, `event_name varchar(100)`, `sequence bigint`, `source_event_id text`, `payload jsonb`, `occurred_at` | unique `(workspace_id,aggregate_type,aggregate_id,sequence)`; unique `(workspace_id,run_id,source_event_id)`; `(workspace_id,run_id,event_name,sequence)` |
| `runtime.process_capture_events_v5` | `ProcessCaptureEventRecord` | `workspace_id`, `source_event_id`, `run_id`, `action_execution_id null`, `event_name`, `sequence bigint`, Workflow/Stage/Action/Template/Binding/Provider/Snapshot refs, minimized summaries, evidence/latency/validation/revision/fallback/handoff/escalation facts, purpose/consent/redaction/retention fields, `occurred_at` | unique `(workspace_id,source_event_id)`; unique `(workspace_id,run_id,sequence)`; `(workspace_id,event_name,occurred_at)` |

### Algorithm database

All V5 Algorithm `workspace_id` columns are PostgreSQL `uuid`, replacing the old unconstrained string convention for new tables only.

| Table | ORM class | Required non-mixin columns | Exact uniqueness/index contract |
|---|---|---|---|
| `workflow_definitions_v5` | `WorkflowDefinitionRecordV5` | `id uuid`, `workspace_id uuid`, `workflow_key text`, `name text`, `current_revision int`, `business_maturity`, `created_by text`, timestamps | unique `(workspace_id,workflow_key)`; `(workspace_id,business_maturity)` |
| `workflow_revisions_v5` | `WorkflowRevisionRecordV5` | `id`, `workspace_id`, `workflow_id text`, `revision int`, `status`, `graph jsonb`, `content_hash`, `created_from_patch_id uuid null`, `confirmed_by text null`, `confirmed_at null`, `created_by text`, `created_at` | unique `(workspace_id,workflow_id,revision)`; unique `(workspace_id,content_hash)` |
| `workflow_patches_v5` | `WorkflowPatchRecordV5` | `id`, `workspace_id`, `workflow_id`, `base_revision`, `base_content_hash`, `status`, `patch jsonb`, `content_hash`, `validation_report jsonb`, `candidate jsonb`, `candidate_content_hash`, `supersedes_patch_id uuid null`, source/audit timestamps | unique `(workspace_id,workflow_id,content_hash)`; partial unique one pending per workflow for `PROPOSED,VALIDATING,VALIDATED`; `(workspace_id,status)` |
| `stage_flow_patches_v5` | `StageFlowPatchRecordV5` | same patch fields plus `stage_id text` | unique `(workspace_id,workflow_id,stage_id,content_hash)`; partial unique one pending per workflow/stage; `(workspace_id,status)` |
| `process_metric_observations_v5` | `ProcessMetricObservationRecord` | `id`, `workspace_id`, Workflow Revision/Stage/Action Contract/Binding/Provider/Dataset/Snapshot refs and hashes, `window_version int`, `metric_name`, `metric_value double precision null`, `sample_count int`, `dimensions jsonb`, `window_start/end`, `content_sha256`, `recorded_at` | unique complete version-dimension key plus `(metric_name,window_start,window_version)`; `(workspace_id,workflow_revision_id,metric_name,window_start)` |
| `reference_datasets_v5` | `ReferenceDatasetRecord` | `id`, `workspace_id`, `dataset_key text`, `version int`, `kind`, `status`, `action_contract_ref jsonb`, `purpose`, `consent_policy_ref jsonb`, `redaction_policy_ref jsonb`, `retention_until`, `access_policy_ref jsonb`, `selection_query_sha256`, `governance jsonb`, `quality_statement jsonb null`, `content_sha256`, `created_by`, timestamps | unique `(workspace_id,dataset_key,version)`; `(workspace_id,kind,status)` |
| `dataset_items_v5` | `DatasetItemRecord` | `id`, `workspace_id`, `dataset_id uuid FK`, `source_capture_event_id uuid`, `source_event_sha256`, `item_sha256`, `input_ref jsonb`, `output_ref jsonb`, `provenance jsonb`, `review_status`, `included bool`, `retention_until`, `created_at` | unique `(workspace_id,dataset_id,item_sha256)`; `(workspace_id,dataset_id,review_status)` |
| `dataset_reviews_v5` | `DatasetReviewRecord` | `id`, `workspace_id`, `dataset_item_id uuid FK`, `reviewer_id text`, `review_round int`, `decision`, `rationale`, `evidence jsonb`, `independent bool`, `created_at` | unique `(workspace_id,dataset_item_id,reviewer_id,review_round)`; `(workspace_id,decision)` |
| `dataset_adjudications_v5` | `DatasetAdjudicationRecord` | `id`, `workspace_id`, `dataset_item_id uuid FK`, `review_ids jsonb`, `adjudicator_id text`, `decision`, `rationale`, `evidence jsonb`, `created_at` | unique `(workspace_id,dataset_item_id)`; `(workspace_id,decision)` |
| `promotion_evaluations_v5` | `PromotionEvaluationRecord` | `id`, `workspace_id`, `provider_ref/hash`, `binding_ref/hash`, `dataset_ref/hash`, `policy_ref/hash`, baseline/current metric-window refs/hashes, `from_mode`, `proposed_mode`, `status`, `criteria jsonb`, aggregate/per-slice `metrics jsonb`, `reason_codes jsonb`, `decision jsonb null`, `new_binding_ref jsonb null`, `new_release_ref jsonb null`, `drift_action null`, `target_strategy null`, `allow_fallback bool`, `content_sha256`, timestamps | unique `(workspace_id,provider_ref_hash,binding_ref_hash,dataset_ref_hash,proposed_mode,content_sha256)`; `(workspace_id,status,proposed_mode)` |

---

### Task 1: Freeze V5 Common Types, Statuses, Errors, Events, and Hash Rules

**Files:**
- Create: `contracts/python/agent_contracts/src/agent_contracts/v5_common.py`
- Modify: `contracts/python/agent_contracts/src/agent_contracts/__init__.py`
- Create: `contracts/tests/test_v5_workflow_contracts.py`

**Interfaces:**
- Consumes: `StrictModel`, `JsonObject`, `Sha256`, `SemanticVersion`, `canonical_json`, and `content_sha256` from `agent_contracts.base`.
- Produces: `ResourceRefV5(id: str, version: int, content_sha256: Sha256)`, `resource_content_sha256(model: BaseModel) -> str`, `V5ErrorDetail`, `V5ErrorResponse`, all frozen enums below, `FixtureEntryV5`, `FixtureManifestV5`, and `FoundationManifestV5`.

Freeze these exact enum values:

```python
class V5ErrorCode(StrEnum):
    FOUNDATION_BEHAVIOR_NOT_IMPLEMENTED = "FOUNDATION_BEHAVIOR_NOT_IMPLEMENTED"
    UNSUPPORTED_WORKFLOW_VERSION = "UNSUPPORTED_WORKFLOW_VERSION"
    CONTRACT_VALIDATION_FAILED = "CONTRACT_VALIDATION_FAILED"
    STALE_BASE_REVISION = "STALE_BASE_REVISION"
    CONTENT_HASH_MISMATCH = "CONTENT_HASH_MISMATCH"
    SNAPSHOT_MISMATCH = "SNAPSHOT_MISMATCH"
    BUILD_CANDIDATE_NOT_CONFIRMED = "BUILD_CANDIDATE_NOT_CONFIRMED"
    EXECUTION_COVERAGE_MISSING = "EXECUTION_COVERAGE_MISSING"
    POLICY_BLOCKED = "POLICY_BLOCKED"
    GOVERNANCE_DENIED = "GOVERNANCE_DENIED"
    IDEMPOTENCY_CONFLICT = "IDEMPOTENCY_CONFLICT"
    INVALID_STATE_TRANSITION = "INVALID_STATE_TRANSITION"
    WORKSPACE_SCOPE_MISMATCH = "WORKSPACE_SCOPE_MISMATCH"

class PatchStatus(StrEnum):
    PROPOSED = "PROPOSED"
    VALIDATING = "VALIDATING"
    VALIDATED = "VALIDATED"
    INVALID = "INVALID"
    CONFIRMED = "CONFIRMED"
    REJECTED = "REJECTED"
    SUPERSEDED = "SUPERSEDED"

class ActionExecutionStrategy(StrEnum):
    HUMAN_PRIMARY = "HUMAN_PRIMARY"
    HUMAN_ASSISTED = "HUMAN_ASSISTED"
    AUTO_WITH_HUMAN_FALLBACK = "AUTO_WITH_HUMAN_FALLBACK"
    AGENT_WITH_HUMAN_FALLBACK = "AGENT_WITH_HUMAN_FALLBACK"

class ResolutionOutcome(StrEnum):
    EXACT_MATCH = "EXACT_MATCH"
    ADAPTABLE = "ADAPTABLE"
    COMPOSABLE = "COMPOSABLE"
    HUMAN_COVERED = "HUMAN_COVERED"
    GAP = "GAP"
    POLICY_BLOCKED = "POLICY_BLOCKED"

class PromotionMode(StrEnum):
    OFFLINE = "OFFLINE"
    SHADOW = "SHADOW"
    ASSISTED = "ASSISTED"
    ACTIVE = "ACTIVE"
    DEGRADED = "DEGRADED"
    SUSPENDED = "SUSPENDED"
```

Also freeze `BusinessMaturity={DRAFT,DEFINED,VALIDATED,OPERATIONALLY_PROVEN}`, `ExecutionCoverage={HUMAN_ONLY,ASSISTED,PARTIALLY_AUTOMATED,MOSTLY_AUTOMATED,AGENTIC,POLICY_BLOCKED}`, `BuildCandidateStatus={DRAFT,VALIDATED,CONFIRMED,REJECTED,SUPERSEDED}`, `RegistryStatus={DRAFT,REVIEWED,VERIFIED,TESTED,APPROVED,ACTIVE,DEGRADED,SUSPENDED,DEPRECATED,RETIRED}`, `ProviderKind={FUNCTION,HTTP,MODEL,AGENT,HUMAN}`, `HumanTaskKind={ACTION_WORK,GATE_DECISION}`, `HumanTaskStatus={PENDING,AVAILABLE,ASSIGNED,CLAIMED,SUBMITTED,NEEDS_REVISION,COMPLETED,ESCALATED,CANCELLED}`, `ActionExecutionStatus={PENDING,RESOLVING,RUNNING,WAITING_FOR_HUMAN,VALIDATING,COMPLETED,NEEDS_REVISION,FAILED,ESCALATED,CANCELLED}`, `InvocationStatus={PENDING,RUNNING,SUCCEEDED,FAILED,DENIED,CANCELLED}`, `GovernanceOutcome={ALLOWED,DENIED}`, `GapStatus={OPEN,TRIAGED,PLANNED,IN_PROGRESS,VERIFIED,CLOSED,WONT_FIX}`, `DatasetKind={REFERENCE,GOLD}`, `DatasetStatus={DRAFT,REVIEWING,APPROVED,RETIRED}`, and `DataClassification={PUBLIC,INTERNAL,CONFIDENTIAL,RESTRICTED}`.

- [ ] **Step 1: Write the failing common-contract tests**

```python
def test_v5_resource_ref_and_error_are_strict() -> None:
    ref = ResourceRefV5(id="workflow.review", version=1, content_sha256="0" * 64)
    assert ref.model_dump(mode="json") == {
        "id": "workflow.review", "version": 1, "content_sha256": "0" * 64
    }
    with pytest.raises(ValidationError):
        V5ErrorResponse.model_validate({
            "error": {"code": "UNKNOWN", "message": "x", "retryable": False, "details": {}},
            "extra": True,
        })

def test_policy_blocked_and_human_covered_are_distinct_resolution_outcomes() -> None:
    assert ResolutionOutcome.POLICY_BLOCKED != ResolutionOutcome.HUMAN_COVERED
    assert V5ErrorCode.POLICY_BLOCKED.value == "POLICY_BLOCKED"

def test_v5_public_event_names_are_unique_and_versioned() -> None:
    values = [item.value for item in V5EventName]
    assert len(values) == len(set(values))
    assert all(value.startswith("v5.") for value in values)

def test_resource_hash_excludes_only_frozen_top_level_lifecycle_fields() -> None:
    first = HashProbe(id="x", version=1, content_sha256="0" * 64, status="DRAFT",
                      created_at=datetime(2026, 8, 12, tzinfo=UTC), payload={"status": "kept"})
    second = first.model_copy(update={"status": "ACTIVE", "created_at": datetime.now(UTC)})
    assert resource_content_sha256(first) == resource_content_sha256(second)
    assert resource_content_sha256(first) != resource_content_sha256(
        first.model_copy(update={"payload": {"status": "changed"}})
    )
```

Define `V5EventName` with these exact values: `v5.workflow.patch.proposed`, `v5.workflow.patch.validated`, `v5.workflow.patch.confirmed`, `v5.workflow.patch.rejected`, `v5.workflow.revision.created`, `v5.build_candidate.created`, `v5.build_candidate.confirmed`, `v5.release.published`, `v5.run.created`, `v5.run.started`, `v5.run.completed`, `v5.run.failed`, `v5.run.cancelled`, `v5.action_execution.started`, `v5.action_execution.waiting_for_human`, `v5.action_execution.validating`, `v5.action_execution.completed`, `v5.action_execution.needs_revision`, `v5.action_execution.failed`, `v5.invocation.started`, `v5.invocation.completed`, `v5.invocation.failed`, `v5.human_task.created`, `v5.human_task.claimed`, `v5.human_task.submitted`, `v5.human_task.completed`, `v5.human_task.escalated`, `v5.stage_checkpoint.created`, `v5.governance.decision.recorded`, `v5.capability_gap.opened`, `v5.capability_gap.closed`, `v5.process_capture.recorded`, `v5.dataset.item.reviewed`, `v5.promotion.evaluated`.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest contracts/tests/test_v5_workflow_contracts.py -v`

Expected: FAIL during collection with `ImportError: cannot import name 'ResourceRefV5' from 'agent_contracts'`.

- [ ] **Step 3: Implement the exact common models and exports**

```python
class ResourceRefV5(StrictModel):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9._:-]*$")
    version: int = Field(ge=1)
    content_sha256: Sha256

RESOURCE_HASH_EXCLUDED_FIELDS = frozenset({
    "content_sha256", "content_hash", "request_sha256", "result_sha256", "status",
    "validation_errors", "created_by", "created_at", "updated_by", "updated_at",
    "confirmed_by", "confirmed_at",
})

def resource_content_sha256(model: BaseModel) -> str:
    payload = model.model_dump(mode="json", exclude=RESOURCE_HASH_EXCLUDED_FIELDS)
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()

class V5ErrorDetail(StrictModel):
    code: V5ErrorCode
    message: str = Field(min_length=1, max_length=2_000)
    retryable: bool = False
    details: JsonObject = Field(default_factory=dict)

class V5ErrorResponse(StrictModel):
    error: V5ErrorDetail

class FixtureEntryV5(StrictModel):
    path: str = Field(pattern=r"^contracts/fixtures/v5/.+\.json$")
    schema_id: str
    content_sha256: Sha256

class FixtureManifestV5(StrictModel):
    schema_version: Literal["foundation.fixture-manifest.v5"] = "foundation.fixture-manifest.v5"
    foundation_commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    generated_by_plan: Literal["P1"] = "P1"
    files: list[FixtureEntryV5] = Field(min_length=1)

class FoundationManifestV5(StrictModel):
    schema_version: Literal["foundation.manifest.v5"] = "foundation.manifest.v5"
    foundation_commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    contract_schema_hash: Sha256
    control_database_migration_head: Literal["0027_v5_foundation"]
    algorithm_database_migration_head: Literal["0009_v5_foundation"]
    openapi_schema_hash: Sha256
    typescript_generated_types_hash: Sha256
    foundation_fixture_manifest_hash: Sha256
```

Use one `StrEnum` class per frozen enum and export every symbol from `agent_contracts.__init__` and `__all__`.

- [ ] **Step 4: Run common-contract tests**

Run: `uv run pytest contracts/tests/test_v5_workflow_contracts.py -v`

Expected: PASS for the three common tests.

- [ ] **Step 5: Commit the common contract vocabulary**

```bash
git add contracts/python/agent_contracts/src/agent_contracts/v5_common.py contracts/python/agent_contracts/src/agent_contracts/__init__.py contracts/tests/test_v5_workflow_contracts.py
git diff --cached --check
git commit -m "feat(contracts): freeze V5 common vocabulary"
```

### Task 2: Freeze Goal, Workflow, Stage, Action, StageFlow, and Patch Contracts

**Files:**
- Create: `contracts/python/agent_contracts/src/agent_contracts/v5_workflow.py`
- Modify: `contracts/python/agent_contracts/src/agent_contracts/__init__.py`
- Modify: `contracts/tests/test_v5_workflow_contracts.py`

**Interfaces:**
- Consumes: `ResourceRefV5`, `PatchStatus`, `BusinessMaturity`, `DataClassification`, `JsonObject`, `Sha256`, `StrictModel`.
- Produces: `GoalDefinition`, `AcceptanceCriterion`, `ActionContract`, `ActionDefinition`, `StageFlowEdge`, `StageFlowSpec`, `StageDefinition`, all V5 Workflow node/control/edge/entrypoint types, `WorkflowGraphV5`, immutable `WorkflowRevision`, `PatchValidationIssue`, `PatchValidationReport`, `PatchOperationV5`, `WorkflowPatch`, `StageFlowPatch`, `WorkflowCandidateView`, `StageFlowCandidateView`, `ConfirmWorkflowCandidateRequest`, and rejection request models. `WorkflowCandidate` and every other candidate alias are forbidden.

Freeze these exact top-level contracts:

```python
class GoalDefinition(StrictModel):
    outcome: str = Field(min_length=1, max_length=4_000)
    success_measures: list[str] = Field(min_length=1, max_length=50)
    constraints: list[str] = Field(default_factory=list, max_length=50)

class AcceptanceCriterion(StrictModel):
    id: str = Field(pattern=ID_PATTERN)
    description: str = Field(min_length=1, max_length=2_000)
    validator_ref: ResourceRefV5

class ActionContract(StrictModel):
    schema_version: Literal["action.contract.v5"] = "action.contract.v5"
    id: str = Field(pattern=ID_PATTERN)
    version: int = Field(ge=1)
    name: str = Field(min_length=1, max_length=300)
    objective: str = Field(min_length=1, max_length=4_000)
    input_schema: JsonObject
    standard_output_schema: JsonObject
    acceptance: list[AcceptanceCriterion] = Field(min_length=1)
    failure_semantics: list[str] = Field(min_length=1)
    data_classification: DataClassification
    risk_tags: list[str] = Field(default_factory=list)

class ActionDefinition(StrictModel):
    id: str = Field(pattern=ID_PATTERN)
    contract: ActionContract
    source_message_ids: list[str] = Field(min_length=1)
    metadata: JsonObject = Field(default_factory=dict)

class StageFlowEdge(StrictModel):
    id: str = Field(pattern=ID_PATTERN)
    source_action_id: str = Field(pattern=ID_PATTERN)
    target_action_id: str = Field(pattern=ID_PATTERN)
    condition: JsonObject | None = None

class StageFlowSpec(StrictModel):
    schema_version: Literal["stage.flow.v5"] = "stage.flow.v5"
    actions: list[ActionDefinition] = Field(min_length=1, max_length=100)
    edges: list[StageFlowEdge] = Field(default_factory=list, max_length=300)
    entry_action_ids: list[str] = Field(min_length=1)
    completion_action_ids: list[str] = Field(min_length=1)

class StageDefinition(StrictModel):
    id: str = Field(pattern=ID_PATTERN)
    name: str = Field(min_length=1, max_length=300)
    objective: str = Field(min_length=1, max_length=4_000)
    input_schema: JsonObject
    output_schema: JsonObject
    acceptance: list[AcceptanceCriterion] = Field(min_length=1)
    flow: StageFlowSpec
    checkpoint_policy: Literal["ON_STAGE_ACCEPTED"] = "ON_STAGE_ACCEPTED"
    handoff: JsonObject = Field(default_factory=dict)
    failure_policy: JsonObject = Field(default_factory=dict)
    source_message_ids: list[str] = Field(min_length=1)
```

Workflow nodes are a discriminated union with `kind`: `START`, `END`, `STAGE`, `ROUTER`, `JOIN`, `HUMAN_GATE`. `StageNodeV5` owns `stage: StageDefinition`; `HumanGateNodeV5` owns `title`, `instructions`, `decision_schema`, and `routes`; no other node owns a Human template. `WorkflowGraphV5` has `schema_version="workflow.graph.v5"`, `id`, `revision>=1`, `name`, `goal`, `business_maturity`, `entrypoints`, `nodes`, `edges`, and `metadata`. Local Pydantic validation enforces unique node/edge/action IDs, matching `StageNodeV5.id == stage.id`, known StageFlow edge/action references, exactly one `START`, at least one `END`, at least one `STAGE`, and valid Workflow edge/entrypoint references. Reachability, cycles, dataflow compatibility, Stage semantics, and Patch semantics remain P2 behavior.

Patches use deterministic RFC-6902-shaped operations without importing a JSON Patch library:

```python
class PatchOperationV5(StrictModel):
    op: Literal["add", "remove", "replace", "move", "copy", "test"]
    path: str = Field(pattern=r"^/(?:[^/~]|~0|~1)+(?:/(?:[^/~]|~0|~1)+)*$")
    value: object | None = None
    from_path: str | None = Field(default=None, alias="from")

class WorkflowPatch(StrictModel):
    schema_version: Literal["workflow.patch.v5"] = "workflow.patch.v5"
    id: str
    workflow_id: str
    base_revision: int = Field(ge=0)
    base_content_sha256: Sha256
    operations: list[PatchOperationV5] = Field(min_length=1, max_length=300)
    content_sha256: Sha256
    status: PatchStatus = PatchStatus.PROPOSED
    source_message_ids: list[str] = Field(min_length=1)
    validation_errors: list[str] = Field(default_factory=list)
    created_by: str
    created_at: datetime

class StageFlowPatch(WorkflowPatch):
    schema_version: Literal["stage-flow.patch.v5"] = "stage-flow.patch.v5"
    stage_id: str

class WorkflowRevision(StrictModel):
    schema_version: Literal["workflow.revision.v5"] = "workflow.revision.v5"
    id: UUID
    workspace_id: UUID
    workflow_id: str
    revision: int = Field(ge=1)
    graph: WorkflowGraphV5
    content_hash: Sha256
    status: Literal["CONFIRMED"] = "CONFIRMED"
    created_from_patch_id: UUID | None = None
    created_by: str
    created_at: datetime

class PatchValidationIssue(StrictModel):
    code: str
    path: str
    message: str
    severity: Literal["ERROR", "WARNING"]

class PatchValidationReport(StrictModel):
    schema_valid: bool
    semantic_valid: bool
    issues: list[PatchValidationIssue] = Field(default_factory=list)
    content_hash: Sha256
```

- [ ] **Step 1: Add failing model and separation tests**

```python
def test_workflow_v5_separates_stage_action_and_execution_implementation() -> None:
    graph = WorkflowGraphV5.model_validate(WORKFLOW_PAYLOAD)
    stage = next(node.stage for node in graph.nodes if node.kind == "STAGE")
    assert stage.flow.actions[0].contract.standard_output_schema == {"type": "object"}
    forbidden = {"provider", "executor", "prompt", "model_route", "capability"}
    assert forbidden.isdisjoint(ActionContract.model_fields)
    assert forbidden.isdisjoint(StageDefinition.model_fields)
    assert forbidden.isdisjoint(WorkflowGraphV5.model_fields)

def test_stage_flow_rejects_unknown_action_reference() -> None:
    payload = copy.deepcopy(WORKFLOW_PAYLOAD)
    payload["nodes"][1]["stage"]["flow"]["edges"] = [
        {"id": "bad", "source_action_id": "missing", "target_action_id": "review"}
    ]
    with pytest.raises(ValidationError, match="unknown Action"):
        WorkflowGraphV5.model_validate(payload)

def test_stage_flow_patch_freezes_base_revision_hash_and_source() -> None:
    patch = StageFlowPatch.model_validate(STAGE_PATCH_PAYLOAD)
    assert patch.base_revision == 1
    assert patch.base_content_sha256 == "1" * 64
    assert patch.source_message_ids == ["message-1"]

def test_workflow_revision_is_confirmed_and_candidate_has_one_canonical_name() -> None:
    revision = WorkflowRevision.model_validate(REVISION_PAYLOAD)
    assert revision.content_hash == resource_content_sha256(revision.graph)
    assert WorkflowCandidateView.__name__ == "WorkflowCandidateView"
    assert not hasattr(agent_contracts, "WorkflowCandidate")
```

Set `WORKFLOW_PAYLOAD` to one START, one STAGE containing one `review` Action, and one END. Its Stage acceptance and Action acceptance each reference `validator.schema@1` with a 64-character hash. Set `STAGE_PATCH_PAYLOAD` to replace `/nodes/1/stage/flow/actions/0/contract/objective`.

- [ ] **Step 2: Verify the tests fail before implementation**

Run: `uv run pytest contracts/tests/test_v5_workflow_contracts.py -v`

Expected: FAIL with `ImportError: cannot import name 'WorkflowGraphV5'`.

- [ ] **Step 3: Implement all workflow models and local structural validators**

Add the exact fields above, the six discriminated node variants, `WorkflowControlV5(type: SUCCESS|CONDITION|HUMAN_DECISION, route, default, expression)`, `WorkflowEdgeV5(id, source, target, control)`, and `WorkflowEntrypointV5(id, start_node, input_schema, output_schema, input_ui_schema)`. Add candidate contracts:

```python
class WorkflowCandidateView(StrictModel):
    schema_version: Literal["workflow.candidate-view.v5"] = "workflow.candidate-view.v5"
    candidate_id: UUID
    workflow_id: str
    committed_revision: int = Field(ge=0)
    committed_revision_ref: ResourceRefV5 | None
    committed_graph: WorkflowGraphV5 | None
    candidate_graph: WorkflowGraphV5
    pending_patch: WorkflowPatch
    validation_report: PatchValidationReport
    diff: list[PatchOperationV5]
    content_hash: Sha256

class StageFlowCandidateView(StrictModel):
    workflow_id: str
    stage_id: str
    base_revision: int = Field(ge=0)
    committed_flow: StageFlowSpec
    candidate_flow: StageFlowSpec
    pending_patch: StageFlowPatch
    diff: list[PatchOperationV5]

class ConfirmWorkflowCandidateRequest(StrictModel):
    candidate_id: UUID
    base_revision: int = Field(ge=0)
    base_content_sha256: Sha256
    patch_id: UUID
    patch_content_sha256: Sha256
    candidate_content_sha256: Sha256

class RejectPatchV5Request(StrictModel):
    reason: str = Field(min_length=1, max_length=2_000)
```

- [ ] **Step 4: Run workflow contract tests**

Run: `uv run pytest contracts/tests/test_v5_workflow_contracts.py -v`

Expected: PASS, including provider/executor/prompt absence and unknown Action rejection.

- [ ] **Step 5: Commit the workflow contract boundary**

```bash
git add contracts/python/agent_contracts/src/agent_contracts/v5_workflow.py contracts/python/agent_contracts/src/agent_contracts/__init__.py contracts/tests/test_v5_workflow_contracts.py
git diff --cached --check
git commit -m "feat(contracts): freeze V5 workflow and patch models"
```

### Task 3: Freeze Registry, Human Template, Build Candidate, Binding, and Snapshot Contracts

**Files:**
- Create: `contracts/python/agent_contracts/src/agent_contracts/v5_build.py`
- Modify: `contracts/python/agent_contracts/src/agent_contracts/__init__.py`
- Create: `contracts/tests/test_v5_build_contracts.py`

**Interfaces:**
- Consumes: `ActionExecutionStrategy`, `ProviderKind`, `RegistryStatus`, `BuildCandidateStatus`, `ResourceRefV5`, `ActionContract`, `JsonObject`, `Sha256`.
- Produces: versioned `CapabilityDefinition`, `ProviderDefinition`, `CapabilityProviderBinding`, `ProviderExecutor`, `HumanProviderTemplate`, their five registry views, `RegistryItemV5`, `RegistryVersionV5`, `RegistryVersionListV5`, `RegistryStatusTransitionRequest`, `RegistryLifecycleEvent`, `RegistryImportRequest`, `RegistryImportResult`, `CreateHumanFirstBuildCandidateRequest`, `ConfirmWorkflowBuildCandidateRequest`, `WorkflowBuildReview`, `PublishWorkflowReleaseRequest`, `WorkflowCompileJobViewV5`, `ExecutionBindingProposal`, `ExecutionBinding`, `ActionBuildCandidate`, `WorkflowBuildCandidate`, `LockedProviderCandidate`, `ActionExecutionPlan`, `WorkflowTopologySnapshot`, `HumanGateExecutionPlan`, `ExecutionPlanSnapshot`, and `WorkflowReleaseV5`.

Freeze these exact separation boundaries:

```python
class CapabilityDefinition(StrictModel):
    schema_version: Literal["capability.definition.v5"] = "capability.definition.v5"
    id: str
    version: int = Field(ge=1)
    name: str
    description: str
    semantic_input_schema: JsonObject
    semantic_output_schema: JsonObject
    constraints: JsonObject = Field(default_factory=dict)
    content_sha256: Sha256

class ProviderDefinition(StrictModel):
    schema_version: Literal["provider.definition.v5"] = "provider.definition.v5"
    id: str
    version: int = Field(ge=1)
    kind: ProviderKind
    implementation: JsonObject
    required_executor_kind: str
    content_sha256: Sha256

class CapabilityProviderBinding(StrictModel):
    schema_version: Literal["capability-provider.binding.v5"] = "capability-provider.binding.v5"
    id: str
    version: int = Field(ge=1)
    capability_ref: ResourceRefV5
    provider_ref: ResourceRefV5
    input_adapter_ref: ResourceRefV5 | None = None
    output_adapter_ref: ResourceRefV5 | None = None
    compatibility: JsonObject
    allowed_executor_kinds: list[str] = Field(min_length=1)
    content_sha256: Sha256

class ProviderExecutor(StrictModel):
    schema_version: Literal["provider.executor.v5"] = "provider.executor.v5"
    id: str
    version: int = Field(ge=1)
    kind: str
    supported_provider_kinds: list[ProviderKind] = Field(min_length=1)
    config_sha256: Sha256
    artifact_sha256: Sha256
    deployment_allowlist: list[str] = Field(min_length=1)
    content_sha256: Sha256
```

`HumanProviderTemplate` has `id`, `version`, `action_contract_ref`, `task_instructions`, `eligible_roles`, `assignment_policy={SHARED_TASK_POOL,ROLE_ROUTED,LOAD_BALANCED,DIRECT_ASSIGNMENT}`, `output_ui_schema`, `sla_seconds`, `escalation_policy`, `revision_policy`, `rejection_semantics`, `notification_policy`, and `content_sha256`. It does not repeat Action input/output/acceptance and does not name a concrete assignee.

Mutable registry lifecycle is exposed only through these wrappers; use a concrete wrapper per resource so generated OpenAPI has no unresolved generic:

```python
class CapabilityDefinitionView(StrictModel):
    resource: CapabilityDefinition
    status: RegistryStatus
    created_by: UUID
    created_at: datetime
    updated_by: UUID
    updated_at: datetime

class ProviderDefinitionView(StrictModel):
    resource: ProviderDefinition
    status: RegistryStatus
    created_by: UUID
    created_at: datetime
    updated_by: UUID
    updated_at: datetime

class CapabilityProviderBindingView(StrictModel):
    resource: CapabilityProviderBinding
    status: RegistryStatus
    created_by: UUID
    created_at: datetime
    updated_by: UUID
    updated_at: datetime

class ProviderExecutorView(StrictModel):
    resource: ProviderExecutor
    status: RegistryStatus
    created_by: UUID
    created_at: datetime
    updated_by: UUID
    updated_at: datetime

class HumanProviderTemplateView(StrictModel):
    resource: HumanProviderTemplate
    status: RegistryStatus
    created_by: UUID
    created_at: datetime
    updated_by: UUID
    updated_at: datetime

class RegistryStatusTransitionRequest(StrictModel):
    expected_status: RegistryStatus
    target_status: RegistryStatus
    reason: str = Field(min_length=1, max_length=2_000)
    source_event_id: str = Field(min_length=1, max_length=200)

class RegistryLifecycleEvent(StrictModel):
    id: UUID
    resource_type: Literal["CAPABILITY", "PROVIDER", "BINDING", "EXECUTOR", "HUMAN_TEMPLATE"]
    resource_id: str
    resource_version: int = Field(ge=1)
    sequence: int = Field(ge=1)
    from_status: RegistryStatus | None = None
    to_status: RegistryStatus
    actor_id: UUID
    reason: str
    source_event_id: str
    occurred_at: datetime

class RegistryVersionV5(StrictModel):
    resource_type: Literal["CAPABILITY", "PROVIDER", "BINDING", "EXECUTOR", "HUMAN_TEMPLATE"]
    resource: CapabilityDefinition | ProviderDefinition | CapabilityProviderBinding | ProviderExecutor | HumanProviderTemplate
    status: RegistryStatus
    created_by: UUID
    created_at: datetime
    updated_by: UUID
    updated_at: datetime

class RegistryItemV5(StrictModel):
    resource_type: Literal["CAPABILITY", "PROVIDER", "BINDING", "EXECUTOR", "HUMAN_TEMPLATE"]
    resource_id: str
    latest_version: int = Field(ge=1)
    versions: list[ResourceRefV5] = Field(min_length=1)

class RegistryVersionListV5(StrictModel):
    items: list[RegistryVersionV5]
    next_cursor: str | None = None

class RegistryImportRequest(StrictModel):
    bundle_id: str
    bundle_version: int = Field(ge=1)
    bundle_hash: Sha256
    idempotency_key: str = Field(min_length=1, max_length=300)
    capabilities: list[CapabilityDefinition]
    providers: list[ProviderDefinition]
    bindings: list[CapabilityProviderBinding]
    human_provider_templates: list[HumanProviderTemplate] = Field(default_factory=list)

class RegistryImportResult(StrictModel):
    import_id: UUID
    status: Literal["IMPORTED", "REPLAYED"]
    bundle_id: str
    bundle_version: int
    bundle_hash: Sha256
    resource_refs: list[ResourceRefV5]
```

P1 freezes the request but does not encode allowed transition edges; P5 owns the state machine and optimistic conflict behavior.

`ExecutionBindingProposal` and confirmed `ExecutionBinding` freeze `action_id`, `action_contract_ref`, explicit `strategy`, optional `human_template_ref`, ordered `capability_binding_refs`, `fallback_order`, timeout/retry/cost/delegation limits, governance policy ref, validator refs, `version`, and `content_sha256`. Proposal adds `status`; confirmed Binding does not reuse mutable proposal status.

```python
class ExecutionBindingProposal(StrictModel):
    schema_version: Literal["execution-binding.proposal.v5"] = "execution-binding.proposal.v5"
    id: UUID
    version: int = Field(ge=1)
    stage_id: str
    action_id: str
    action_contract_ref: ResourceRefV5
    strategy: ActionExecutionStrategy
    human_template_ref: ResourceRefV5 | None = None
    capability_binding_refs: list[ResourceRefV5] = Field(default_factory=list)
    fallback_order: list[int] = Field(default_factory=list)
    limits: JsonObject
    governance_policy_ref: ResourceRefV5
    action_validator_refs: list[ResourceRefV5] = Field(min_length=1)
    stage_validator_refs: list[ResourceRefV5] = Field(min_length=1)
    resolution_outcome: ResolutionOutcome
    capability_gap_ref: ResourceRefV5 | None = None
    status: Literal["PROPOSED", "CONFIRMED", "REJECTED"] = "PROPOSED"
    content_hash: Sha256

class ExecutionBinding(StrictModel):
    schema_version: Literal["execution-binding.v5"] = "execution-binding.v5"
    id: UUID
    version: int = Field(ge=1)
    stage_id: str
    action_id: str
    action_contract_ref: ResourceRefV5
    strategy: ActionExecutionStrategy
    human_template_ref: ResourceRefV5 | None = None
    capability_binding_refs: list[ResourceRefV5] = Field(default_factory=list)
    fallback_order: list[int] = Field(default_factory=list)
    limits: JsonObject
    governance_policy_ref: ResourceRefV5
    action_validator_refs: list[ResourceRefV5]
    stage_validator_refs: list[ResourceRefV5]
    content_hash: Sha256

class ActionBuildCandidate(StrictModel):
    stage_id: str
    action_id: str
    action_contract_ref: ResourceRefV5
    proposal: ExecutionBindingProposal
    coverage: ResolutionOutcome

class WorkflowBuildCandidate(StrictModel):
    schema_version: Literal["workflow.build-candidate.v5"] = "workflow.build-candidate.v5"
    id: UUID
    version: int = Field(ge=1)
    workflow_revision_ref: ResourceRefV5
    status: BuildCandidateStatus
    actions: list[ActionBuildCandidate] = Field(min_length=1)
    human_provider_templates: list[HumanProviderTemplate] = Field(min_length=1)
    human_gate_ids: list[str] = Field(default_factory=list)
    content_hash: Sha256
    confirmed_by: UUID | None = None
    confirmed_at: datetime | None = None
```

Freeze build orchestration DTOs rather than allowing P3 to invent transport shapes:

```python
class CreateHumanFirstBuildCandidateRequest(StrictModel):
    workflow_revision_id: UUID
    workflow_revision_hash: Sha256
    default_eligible_roles: list[str] = Field(default_factory=lambda: ["workflow_operator"])

class ConfirmWorkflowBuildCandidateRequest(StrictModel):
    candidate_id: UUID
    candidate_content_hash: Sha256
    workflow_revision_id: UUID
    workflow_revision_hash: Sha256

class WorkflowBuildReview(StrictModel):
    candidate_ref: ResourceRefV5
    workflow_revision_ref: ResourceRefV5
    actions: list[ActionBuildCandidate]
    human_gate_ids: list[str]
    execution_coverage: ExecutionCoverage
    blocking_errors: list[V5ErrorDetail]

class PublishWorkflowReleaseRequest(StrictModel):
    workflow_revision_id: UUID
    workflow_revision_hash: Sha256
    build_candidate_id: UUID
    build_candidate_hash: Sha256
    requested_version: int = Field(ge=1)
    idempotency_key: str = Field(min_length=1, max_length=300)

class WorkflowCompileJobViewV5(StrictModel):
    id: UUID
    workflow_revision_ref: ResourceRefV5
    build_candidate_ref: ResourceRefV5
    requested_version: int
    compiler_version: str
    status: Literal["PENDING", "PROCESSING", "SUCCEEDED", "FAILED"]
    attempts: int = Field(ge=0)
    available_at: datetime
    lease_expires_at: datetime | None = None
    claimed_by: str | None = None
    result_release_id: UUID | None = None
    error: V5ErrorDetail | None = None
```

`WorkflowBuildCandidate` has `schema_version="workflow.build-candidate.v5"`, UUID `id`, integer `version`, `workflow_revision_ref`, `status`, one `ActionBuildCandidate` per ordinary Action, `human_provider_templates`, `content_hash`, confirmation audit, and no Snapshot. It carries `human_gate_ids` for review but creates no binding/template for them.

- [ ] **Step 1: Write failing separation and Snapshot closure tests**

```python
def test_registry_resources_are_independent() -> None:
    assert "provider" not in CapabilityDefinition.model_fields
    assert "capability" not in ProviderDefinition.model_fields
    assert "executor_ref" not in ProviderDefinition.model_fields
    assert {"capability_ref", "provider_ref"} <= CapabilityProviderBinding.model_fields.keys()
    assert "status" not in CapabilityDefinition.model_fields
    assert "status" in CapabilityDefinitionView.model_fields

def test_registry_transition_import_and_compile_seams_are_frozen() -> None:
    assert {"expected_status", "target_status", "reason", "source_event_id"} == (
        RegistryStatusTransitionRequest.model_fields.keys()
    )
    assert {"bundle_hash", "idempotency_key", "capabilities", "providers", "bindings"} <= (
        RegistryImportRequest.model_fields.keys()
    )
    assert {"workflow_revision_ref", "build_candidate_ref", "lease_expires_at",
            "claimed_by", "result_release_id"} <= WorkflowCompileJobViewV5.model_fields.keys()

def test_human_template_references_contract_without_redefining_it() -> None:
    forbidden = {"input_schema", "standard_output_schema", "acceptance", "assignee"}
    assert forbidden.isdisjoint(HumanProviderTemplate.model_fields)
    assert "action_contract_ref" in HumanProviderTemplate.model_fields

def test_snapshot_is_closed_and_human_gate_is_not_a_provider() -> None:
    snapshot = ExecutionPlanSnapshot.model_validate(SNAPSHOT_PAYLOAD)
    assert "catalog" not in ExecutionPlanSnapshot.model_fields
    assert snapshot.action_plans[0].strategy is ActionExecutionStrategy.HUMAN_PRIMARY
    assert snapshot.workflow_topology.human_gates[0].gate_id == "approve"
    assert {task["kind"] for task in snapshot.human_tasks} == {"ACTION_WORK", "GATE_DECISION"}
    with pytest.raises(ValidationError, match="HUMAN_GATE"):
        LockedProviderCandidate.model_validate({**HUMAN_CANDIDATE, "target_kind": "HUMAN_GATE"})
```

- [ ] **Step 2: Run tests to verify missing contracts**

Run: `uv run pytest contracts/tests/test_v5_build_contracts.py -v`

Expected: FAIL during collection with `ImportError: cannot import name 'ExecutionPlanSnapshot'`.

- [ ] **Step 3: Implement complete build and Snapshot models**

Use this exact Snapshot candidate shape:

```python
class LockedProviderCandidate(StrictModel):
    ordinal: int = Field(ge=0)
    target_kind: Literal["ACTION"] = "ACTION"
    provider_ref: ResourceRefV5
    capability_binding_ref: ResourceRefV5 | None = None
    executor_ref: ResourceRefV5
    input_adapter_ref: ResourceRefV5 | None = None
    output_adapter_ref: ResourceRefV5 | None = None
    prompt_ref: ResourceRefV5 | None = None
    model_route_ref: ResourceRefV5 | None = None
    governance_policy_ref: ResourceRefV5
    timeout_seconds: int = Field(gt=0, le=3_600)
    max_attempts: int = Field(ge=1, le=10)
    max_cost: float | None = Field(default=None, ge=0)

class ActionExecutionPlan(StrictModel):
    stage_id: str
    action_id: str
    action_contract_ref: ResourceRefV5
    execution_binding_ref: ResourceRefV5
    strategy: ActionExecutionStrategy
    candidates: list[LockedProviderCandidate] = Field(min_length=1)
    human_template_ref: ResourceRefV5 | None = None
    fallback_order: list[int] = Field(min_length=1)
    action_validator_refs: list[ResourceRefV5] = Field(min_length=1)
    stage_validator_refs: list[ResourceRefV5] = Field(min_length=1)

class HumanGateExecutionPlan(StrictModel):
    gate_id: str
    title: str
    instructions: str
    decision_schema: JsonObject
    routes: list[str] = Field(min_length=1)

class WorkflowTopologySnapshot(StrictModel):
    entrypoint_id: str
    start_node_id: str
    nodes: list[JsonObject] = Field(min_length=3)
    edges: list[JsonObject] = Field(min_length=2)
    stages: list[StageDefinition] = Field(min_length=1)
    human_gates: list[HumanGateExecutionPlan] = Field(default_factory=list)

class ExecutionPlanSnapshot(StrictModel):
    schema_version: Literal["execution-plan.snapshot.v5"] = "execution-plan.snapshot.v5"
    id: str
    version: int = Field(ge=1)
    workflow_revision_ref: ResourceRefV5
    build_candidate_ref: ResourceRefV5
    workflow_topology: WorkflowTopologySnapshot
    action_plans: list[ActionExecutionPlan] = Field(min_length=1)
    human_tasks: list[JsonObject] = Field(default_factory=list)
    workflow_validator_refs: list[ResourceRefV5] = Field(min_length=1)
    compiler_version: str
    created_at: datetime
    content_sha256: Sha256

class WorkflowReleaseV5(StrictModel):
    schema_version: Literal["workflow.release.v5"] = "workflow.release.v5"
    id: UUID
    version: int = Field(ge=1)
    workflow_revision_ref: ResourceRefV5
    build_candidate_ref: ResourceRefV5
    snapshot_ref: ResourceRefV5
    manifest: JsonObject
    manifest_hash: Sha256
    package_sha256: Sha256
    object_key: str
    compiler_version: str
    status: Literal["PUBLISHED", "RETIRED"]
    published_by: UUID
    published_at: datetime
```

Add validators that require unique candidate ordinals, `fallback_order` to be an exact permutation of candidate ordinals, a `human_template_ref` for `HUMAN_PRIMARY` and both fallback strategies, no HUMAN candidate without the same template ref, and no `human_template_ref` for an Action plan whose candidates are all non-HUMAN under a non-fallback strategy. Require topology Human Gate IDs to be unique, present in topology nodes, absent from Action plans, and represented in `human_tasks` with `kind="GATE_DECISION"`; require Human Action plans to have an `ACTION_WORK` descriptor. Do not evaluate registry status or coverage in P1.

- [ ] **Step 4: Run build-contract tests**

Run: `uv run pytest contracts/tests/test_v5_build_contracts.py -v`

Expected: PASS for separation, Human template, Snapshot closure, fallback ordering and HUMAN_GATE rejection.

- [ ] **Step 5: Commit build and registry contracts**

```bash
git add contracts/python/agent_contracts/src/agent_contracts/v5_build.py contracts/python/agent_contracts/src/agent_contracts/__init__.py contracts/tests/test_v5_build_contracts.py
git diff --cached --check
git commit -m "feat(contracts): freeze V5 build and registry models"
```

### Task 4: Freeze Runtime, Governance, Gap, Process Capture, Dataset, and Promotion Contracts

**Files:**
- Create: `contracts/python/agent_contracts/src/agent_contracts/v5_runtime.py`
- Create: `contracts/python/agent_contracts/src/agent_contracts/v5_governance.py`
- Modify: `contracts/python/agent_contracts/src/agent_contracts/__init__.py`
- Create: `contracts/tests/test_v5_runtime_contracts.py`
- Create: `contracts/tests/test_v5_governance_contracts.py`

**Interfaces:**
- Consumes: all common enums/references and `ExecutionPlanSnapshot`.
- Produces: `CreateWorkflowRunV5Request`, `WorkflowRunV5View`, `ResumeWorkflowRunV5Request`, `CancelWorkflowRunV5Request/Response`, versioned `ActionExecution`, leased/result-bearing `Invocation`, `LockedProviderExecutionRequest/Result`, `HumanTaskV5`, `ClaimHumanTaskV5Request`, `SubmitHumanTaskV5Request`, `HumanTaskSubmissionV5`, `StageCheckpoint`, `RuntimeEventV5`, `WorkflowRunQueueV5View`, `RuntimeDebuggerV5View`, `CapabilityRequirement`, `CapabilityGap`, `GovernanceDecision`, `ProcessCaptureEvent`, `ProcessMetricObservation`, `ReferenceDataset`, `DatasetItem`, `DatasetReview`, `DatasetAdjudication`, and `PromotionEvaluation`.

Freeze exact runtime identities:

```python
class CreateWorkflowRunV5Request(StrictModel):
    schema_version: Literal["workflow-run.create.v5"] = "workflow-run.create.v5"
    workspace_id: UUID
    release_ref: ResourceRefV5
    snapshot: ExecutionPlanSnapshot
    input: JsonObject
    idempotency_key: str = Field(min_length=1, max_length=300)

class WorkflowRunV5View(StrictModel):
    schema_version: Literal["workflow-run.v5"] = "workflow-run.v5"
    id: UUID
    workspace_id: UUID
    release_ref: ResourceRefV5
    snapshot_ref: ResourceRefV5
    version: int = Field(ge=1)
    status: Literal["PENDING", "RUNNING", "WAITING_FOR_HUMAN", "COMPLETED", "FAILED", "CANCELLED"]
    input: JsonObject
    output: JsonObject | None = None
    error: V5ErrorDetail | None = None
    trace_id: str
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None

class ActionExecution(StrictModel):
    schema_version: Literal["action-execution.v5"] = "action-execution.v5"
    id: UUID
    workspace_id: UUID
    run_id: UUID
    stage_id: str
    action_id: str
    snapshot_ref: ResourceRefV5
    strategy: ActionExecutionStrategy
    status: ActionExecutionStatus
    version: int = Field(ge=1)
    attempt: int = Field(ge=1)
    input: JsonObject
    standard_output: JsonObject | None = None
    validation_result: JsonObject | None = None
    error: V5ErrorDetail | None = None
    created_at: datetime
    updated_at: datetime

class Invocation(StrictModel):
    schema_version: Literal["invocation.v5"] = "invocation.v5"
    id: UUID
    action_execution_id: UUID
    candidate_ordinal: int = Field(ge=0)
    attempt: int = Field(ge=1)
    provider_ref: ResourceRefV5
    executor_ref: ResourceRefV5
    governance_decision_id: UUID
    idempotency_key: str
    request_sha256: Sha256
    status: InvocationStatus
    attempts: int = Field(ge=0)
    available_at: datetime
    lease_expires_at: datetime | None = None
    claimed_by: str | None = None
    input_sha256: Sha256
    output_sha256: Sha256 | None = None
    result: JsonObject | None = None
    error: V5ErrorDetail | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None

class HumanTaskV5(StrictModel):
    schema_version: Literal["human-task.v5"] = "human-task.v5"
    id: UUID
    workspace_id: UUID
    run_id: UUID
    action_execution_id: UUID | None = None
    stage_id: str
    action_id: str | None = None
    gate_id: str | None = None
    kind: HumanTaskKind
    template_ref: ResourceRefV5 | None = None
    request: JsonObject
    status: HumanTaskStatus
    version: int = Field(ge=1)
    assigned_to: UUID | None = None
    claimed_by: UUID | None = None
    submission: JsonObject | None = None
    validation_errors: list[JsonObject] = Field(default_factory=list)
    deadline_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

class StageCheckpoint(StrictModel):
    schema_version: Literal["stage-checkpoint.v5"] = "stage-checkpoint.v5"
    id: UUID
    workspace_id: UUID
    run_id: UUID
    stage_id: str
    sequence: int = Field(ge=1)
    snapshot_ref: ResourceRefV5
    state: JsonObject
    output_refs: list[ResourceRefV5]
    validator_result: JsonObject
    content_sha256: Sha256
    created_at: datetime

class LockedProviderExecutionRequest(StrictModel):
    schema_version: Literal["locked-provider-execution.request.v5"] = "locked-provider-execution.request.v5"
    workspace_id: UUID
    run_id: UUID
    action_execution_id: UUID
    invocation_id: UUID
    idempotency_key: str = Field(min_length=1, max_length=300)
    release_ref: ResourceRefV5
    snapshot_ref: ResourceRefV5
    action_contract_ref: ResourceRefV5
    capability: CapabilityDefinition
    provider: ProviderDefinition
    binding: CapabilityProviderBinding
    executor: ProviderExecutor
    candidate: LockedProviderCandidate
    input: JsonObject
    request_sha256: Sha256

class LockedProviderExecutionResult(StrictModel):
    schema_version: Literal["locked-provider-execution.result.v5"] = "locked-provider-execution.result.v5"
    invocation_id: UUID
    idempotency_key: str
    status: Literal["SUCCEEDED", "FAILED"]
    output: JsonObject = Field(default_factory=dict)
    output_sha256: Sha256 | None = None
    error: V5ErrorDetail | None = None
    metrics: JsonObject = Field(default_factory=dict)
    completed_at: datetime
    result_sha256: Sha256
```

`LockedProviderExecutionRequest` validators require all Capability/Provider/Binding/Executor refs and hashes to equal `candidate`, require `binding` to connect the exact Capability and Provider, require `provider.required_executor_kind == executor.kind`, and require `request_sha256 == resource_content_sha256(request)` under the common exclusion rule. It has no Catalog/discovery field. Result validation requires output/hash with `SUCCEEDED`, error with `FAILED`, and `result_sha256` over the normalized result.

`HumanTaskV5` contains task `kind`, `action_execution_id`/`action_id` for `ACTION_WORK`, or `gate_id` for `GATE_DECISION`; validators require exactly one branch. It includes `template_ref`, `request`, `status`, optimistic `version`, assignment/claim audit, `submission`, `validation_errors`, `deadline_at`, and timestamps. Freeze these mutation contracts and durable result:

```python
class ClaimHumanTaskV5Request(StrictModel):
    expected_version: int = Field(ge=1)
    idempotency_key: str = Field(min_length=1, max_length=300)

class SubmitHumanTaskV5Request(StrictModel):
    submission_id: str = Field(min_length=1, max_length=200)
    expected_version: int = Field(ge=1)
    output: JsonObject | None = None
    decision_id: str | None = None
    selected_route: str | None = None
    comment: str | None = Field(default=None, max_length=2_000)
    attachment_ids: list[str] = Field(default_factory=list)

class HumanTaskSubmissionV5(StrictModel):
    human_task_id: UUID
    submission_id: str
    request_sha256: Sha256
    task: HumanTaskV5
    replayed: bool
    created_at: datetime

class ResumeWorkflowRunV5Request(StrictModel):
    expected_run_version: int = Field(ge=1)
    checkpoint_ref: ResourceRefV5
    source_event_id: str = Field(min_length=1, max_length=200)

class CancelWorkflowRunV5Request(StrictModel):
    expected_run_version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=2_000)
    source_event_id: str = Field(min_length=1, max_length=200)

class CancelWorkflowRunV5Response(StrictModel):
    run: WorkflowRunV5View
    cancelled_action_execution_ids: list[UUID]
    cancelled_human_task_ids: list[UUID]
```

`StageCheckpoint` freezes `run_id`, `stage_id`, `sequence`, `snapshot_ref`, state, output refs, validator result, hash and timestamp.

```python
class RuntimeEventV5(StrictModel):
    schema_version: Literal["runtime-event.v5"] = "runtime-event.v5"
    id: UUID
    workspace_id: UUID
    aggregate_type: Literal["WORKFLOW", "BUILD_CANDIDATE", "RELEASE", "RUN", "ACTION_EXECUTION", "INVOCATION", "HUMAN_TASK", "CAPABILITY_GAP", "DATASET", "PROMOTION"]
    aggregate_id: UUID
    run_id: UUID | None = None
    event_name: V5EventName
    sequence: int = Field(ge=1)
    source_event_id: str = Field(min_length=1, max_length=200)
    payload: JsonObject
    occurred_at: datetime

class WorkflowRunQueueV5View(StrictModel):
    run_id: UUID
    attempts: int = Field(ge=0)
    available_at: datetime
    lease_expires_at: datetime | None = None
    claimed_by: str | None = None

class RuntimeDebuggerV5View(StrictModel):
    run: WorkflowRunV5View
    snapshot_ref: ResourceRefV5
    workflow_topology: WorkflowTopologySnapshot
    action_executions: list[ActionExecution]
    invocations: list[Invocation]
    human_tasks: list[HumanTaskV5]
    checkpoints: list[StageCheckpoint]
    governance_decisions: list[GovernanceDecision]
    events: list[RuntimeEventV5]
    next_event_sequence: int
```

This envelope is P4/P8/P9 audit storage; P1 defines no event producer or consumer.

Freeze governance/process interfaces:

```python
class CapabilityRequirement(StrictModel):
    schema_version: Literal["capability.requirement.v5"] = "capability.requirement.v5"
    id: str
    version: int = Field(ge=1)
    workflow_revision_ref: ResourceRefV5
    stage_id: str
    action_id: str
    action_contract_ref: ResourceRefV5
    required_semantics: list[str] = Field(min_length=1)
    compatibility: JsonObject
    risk_constraints: JsonObject
    non_functional_constraints: JsonObject
    content_sha256: Sha256

class CapabilityResolutionReport(StrictModel):
    schema_version: Literal["capability-resolution.report.v5"] = "capability-resolution.report.v5"
    requirement: CapabilityRequirement
    outcome: ResolutionOutcome
    ordered_candidates: list[LockedProviderCandidate] = Field(default_factory=list)
    rejected_candidates: list[JsonObject] = Field(default_factory=list)
    human_template_ref: ResourceRefV5 | None = None
    gap_required: bool
    reason_codes: list[str]
    content_sha256: Sha256

class GovernanceDecision(StrictModel):
    schema_version: Literal["governance.decision.v5"] = "governance.decision.v5"
    id: UUID
    workspace_id: UUID
    run_id: UUID
    action_execution_id: UUID
    candidate_ordinal: int = Field(ge=0)
    provider_ref: ResourceRefV5
    policy_ref: ResourceRefV5
    outcome: GovernanceOutcome
    reason_codes: list[str] = Field(min_length=1)
    evaluated_facts: JsonObject
    decided_at: datetime
    content_sha256: Sha256

class ProcessCaptureEvent(StrictModel):
    schema_version: Literal["process-capture.event.v5"] = "process-capture.event.v5"
    id: UUID
    workspace_id: UUID
    run_id: UUID
    action_execution_id: UUID | None = None
    event_name: V5EventName
    sequence: int = Field(ge=1)
    source_event_id: str = Field(min_length=1, max_length=200)
    workflow_revision_ref: ResourceRefV5
    stage_id: str
    action_contract_ref: ResourceRefV5
    human_template_ref: ResourceRefV5 | None = None
    binding_ref: ResourceRefV5 | None = None
    provider_ref: ResourceRefV5 | None = None
    snapshot_ref: ResourceRefV5
    input_summary: JsonObject
    output_summary: JsonObject
    suggestion_summary: JsonObject | None = None
    human_edit_summary: JsonObject | None = None
    evidence_refs: list[ResourceRefV5] = Field(default_factory=list)
    queue_duration_ms: int | None = Field(default=None, ge=0)
    work_duration_ms: int | None = Field(default=None, ge=0)
    end_to_end_duration_ms: int | None = Field(default=None, ge=0)
    validation_errors: list[JsonObject] = Field(default_factory=list)
    revision_count: int = Field(default=0, ge=0)
    rejection_reason: str | None = None
    fallback_reason: str | None = None
    handoff: JsonObject | None = None
    escalation: JsonObject | None = None
    interruption: JsonObject | None = None
    data_classification: DataClassification
    purpose: str
    consent_policy_ref: ResourceRefV5
    redaction_policy_ref: ResourceRefV5
    occurred_at: datetime
    retention_until: datetime
    dataset_eligible: bool = False

class ProcessMetricObservation(StrictModel):
    schema_version: Literal["process-metric.observation.v5"] = "process-metric.observation.v5"
    id: UUID
    workflow_revision_ref: ResourceRefV5
    stage_id: str
    action_contract_ref: ResourceRefV5 | None = None
    binding_ref: ResourceRefV5 | None = None
    provider_ref: ResourceRefV5 | None = None
    dataset_ref: ResourceRefV5 | None = None
    snapshot_ref: ResourceRefV5
    window_version: int = Field(ge=1)
    metric_name: str
    metric_value: float | None = None
    sample_count: int = Field(ge=0)
    dimensions: JsonObject
    window_start: datetime
    window_end: datetime
    content_sha256: Sha256

class DatasetItem(StrictModel):
    id: UUID
    source_capture_event_id: UUID
    source_event_sha256: Sha256
    item_sha256: Sha256
    input_ref: ResourceRefV5
    output_ref: ResourceRefV5
    provenance: JsonObject
    review_status: Literal["UNREVIEWED", "IN_REVIEW", "APPROVED", "REJECTED", "ADJUDICATED"]
    included: bool
    retention_until: datetime

class DatasetReview(StrictModel):
    id: UUID
    dataset_item_id: UUID
    reviewer_id: str
    review_round: int = Field(ge=1)
    decision: Literal["APPROVE", "REJECT", "ABSTAIN"]
    rationale: str
    evidence: JsonObject
    independent: bool = True
    created_at: datetime

class DatasetAdjudication(StrictModel):
    id: UUID
    dataset_item_id: UUID
    review_ids: list[UUID] = Field(min_length=2)
    adjudicator_id: str
    decision: Literal["APPROVE", "REJECT"]
    rationale: str
    evidence: JsonObject
    created_at: datetime

class ReferenceDataset(StrictModel):
    schema_version: Literal["reference-dataset.v5"] = "reference-dataset.v5"
    id: UUID
    dataset_key: str
    version: int = Field(ge=1)
    kind: DatasetKind
    status: DatasetStatus
    action_contract_ref: ResourceRefV5
    purpose: str
    consent_policy_ref: ResourceRefV5
    redaction_policy_ref: ResourceRefV5
    access_policy_ref: ResourceRefV5
    retention_until: datetime
    selection_query_sha256: Sha256
    item_hashes: list[Sha256] = Field(min_length=1)
    quality_statement: JsonObject | None = None
    review_ids: list[UUID] = Field(default_factory=list)
    adjudication_ids: list[UUID] = Field(default_factory=list)
    content_sha256: Sha256
```

`CapabilityResolutionReport` validates all six outcomes: `POLICY_BLOCKED` has no allowed/fallback candidate; `HUMAN_COVERED` requires a Human template and `gap_required=true` when no automatic coverage exists; exact/adaptable/composable reports carry locked candidates. `CapabilityGap` freezes Requirement provenance, workflow/stage/action identity, dedupe hash, missing reason, expected contract, constraints, priority, owner, optimistic version, lifecycle status and optional resolution; it allows `HUMAN_COVERED` metadata to coexist and rejects `resolution_outcome=POLICY_BLOCKED` as a Gap. Gold `ReferenceDataset` requires non-empty quality statement, review IDs, and approved/adjudicated items; Reference data does not.

- [ ] **Step 1: Write failing runtime invariants**

```python
def test_run_creation_embeds_snapshot_and_has_no_catalog() -> None:
    assert "snapshot" in CreateWorkflowRunV5Request.model_fields
    assert "catalog" not in CreateWorkflowRunV5Request.model_fields
    assert "provider_candidates" not in CreateWorkflowRunV5Request.model_fields

def test_human_work_and_gate_decision_are_disjoint() -> None:
    HumanTaskV5.model_validate(ACTION_WORK_PAYLOAD)
    HumanTaskV5.model_validate(GATE_DECISION_PAYLOAD)
    with pytest.raises(ValidationError, match="exactly one"):
        HumanTaskV5.model_validate({**ACTION_WORK_PAYLOAD, "gate_id": "approve"})

def test_invocation_is_bound_to_governance_and_locked_candidate() -> None:
    invocation = Invocation.model_validate(INVOCATION_PAYLOAD)
    assert invocation.candidate_ordinal == 0
    assert invocation.governance_decision_id == UUID(int=4)
    assert invocation.request_sha256 == REQUEST_HASH
    assert invocation.lease_expires_at is None

def test_locked_execution_and_runtime_lifecycle_contracts_are_complete() -> None:
    request = LockedProviderExecutionRequest.model_validate(LOCKED_REQUEST_PAYLOAD)
    assert request.candidate.executor_ref.id == request.executor.id
    assert "catalog" not in LockedProviderExecutionRequest.model_fields
    assert "version" in ActionExecution.model_fields
    assert {"expected_version", "idempotency_key"} == ClaimHumanTaskV5Request.model_fields.keys()
    assert {"submission_id", "expected_version"} <= SubmitHumanTaskV5Request.model_fields.keys()
    assert "workflow_topology" in RuntimeDebuggerV5View.model_fields
```

- [ ] **Step 2: Write failing governance and dataset invariants**

```python
def test_policy_blocked_cannot_be_recorded_as_capability_gap() -> None:
    with pytest.raises(ValidationError, match="POLICY_BLOCKED"):
        CapabilityGap.model_validate({**GAP_PAYLOAD, "resolution_outcome": "POLICY_BLOCKED"})

def test_capture_is_reference_data_not_automatic_gold() -> None:
    event = ProcessCaptureEvent.model_validate(CAPTURE_PAYLOAD)
    assert event.dataset_eligible is False
    assert "dataset_kind" not in ProcessCaptureEvent.model_fields

def test_gold_dataset_requires_quality_statement_and_reviewed_items() -> None:
    with pytest.raises(ValidationError, match="Gold Dataset"):
        ReferenceDataset.model_validate({**REFERENCE_DATASET_PAYLOAD, "kind": "GOLD"})

def test_promotion_creates_a_decision_without_mutating_binding() -> None:
    assert "new_binding_ref" in PromotionEvaluation.model_fields
    assert "mutate_binding" not in PromotionEvaluation.model_fields

def test_capture_dataset_and_promotion_have_all_governance_dimensions() -> None:
    assert {"source_event_id", "workflow_revision_ref", "human_template_ref", "provider_ref",
            "input_summary", "output_summary", "queue_duration_ms", "work_duration_ms",
            "validation_errors", "revision_count", "purpose", "consent_policy_ref",
            "redaction_policy_ref", "retention_until"} <= ProcessCaptureEvent.model_fields.keys()
    assert {"purpose", "consent_policy_ref", "redaction_policy_ref", "access_policy_ref",
            "selection_query_sha256", "review_ids", "adjudication_ids"} <= (
        ReferenceDataset.model_fields.keys()
    )
    assert {"policy_ref", "baseline_metric_refs", "current_metric_refs", "drift_action",
            "target_strategy", "allow_fallback"} <= PromotionEvaluation.model_fields.keys()
```

- [ ] **Step 3: Run both files to verify missing contracts**

Run: `uv run pytest contracts/tests/test_v5_runtime_contracts.py contracts/tests/test_v5_governance_contracts.py -v`

Expected: FAIL during collection for missing `ActionExecution` and `CapabilityRequirement`.

- [ ] **Step 4: Implement the runtime contracts**

Add `WorkflowRunV5View` with `release_ref`, `snapshot_ref`, `status={PENDING,RUNNING,WAITING_FOR_HUMAN,COMPLETED,FAILED,CANCELLED}`, input/output/error, trace and timestamps. Implement the Human Task exact-one validator and StageCheckpoint. Do not add transition methods.

- [ ] **Step 5: Implement governance, gap, capture, dataset and promotion contracts**

Use these exact promotion fields:

```python
class PromotionEvaluation(StrictModel):
    schema_version: Literal["promotion.evaluation.v5"] = "promotion.evaluation.v5"
    id: UUID
    provider_ref: ResourceRefV5
    current_binding_ref: ResourceRefV5
    dataset_ref: ResourceRefV5
    policy_ref: ResourceRefV5
    baseline_metric_refs: list[ResourceRefV5] = Field(default_factory=list)
    current_metric_refs: list[ResourceRefV5] = Field(default_factory=list)
    from_mode: PromotionMode
    proposed_mode: PromotionMode
    criteria: JsonObject
    metrics: JsonObject
    decision: Literal["PENDING", "APPROVED", "REJECTED"]
    reason_codes: list[str] = Field(default_factory=list)
    drift_action: Literal["NONE", "DEGRADE", "DEMOTE", "SUSPEND"] = "NONE"
    target_strategy: ActionExecutionStrategy | None = None
    allow_fallback: bool = False
    new_binding_ref: ResourceRefV5 | None = None
    new_release_ref: ResourceRefV5 | None = None
    content_sha256: Sha256
```

Require approved promotions to identify both a new Binding and new Release; pending/rejected promotions identify neither. Require `OFFLINE -> SHADOW -> ASSISTED -> ACTIVE` for promotion, permit `DEGRADED`/`SUSPENDED` only with drift action and baseline/current metrics, and force `allow_fallback=false` for policy reason codes. Require a Gold Dataset to have a non-empty quality statement and at least one reviewed or adjudicated item hash.

- [ ] **Step 6: Run runtime and governance contract tests**

Run: `uv run pytest contracts/tests/test_v5_runtime_contracts.py contracts/tests/test_v5_governance_contracts.py -v`

Expected: PASS for Snapshot-only runtime, task disjointness, governance binding, Gap policy, Reference/Gold and promotion immutability tests.

- [ ] **Step 7: Commit runtime and future-phase contracts**

```bash
git add contracts/python/agent_contracts/src/agent_contracts/v5_runtime.py contracts/python/agent_contracts/src/agent_contracts/v5_governance.py contracts/python/agent_contracts/src/agent_contracts/__init__.py contracts/tests/test_v5_runtime_contracts.py contracts/tests/test_v5_governance_contracts.py
git diff --cached --check
git commit -m "feat(contracts): freeze V5 runtime and governance models"
```

### Task 5: Remove Embedded Provider and Reject Legacy Capability Adaptation

**Files:**
- Modify: `contracts/python/agent_contracts/src/agent_contracts/v2.py:181-222`
- Modify: `contracts/tests/test_v2_contracts.py`
- Modify: `algorithm/capabilities/src/builtin_capabilities/sdk.py:220-241`
- Modify: `algorithm/capabilities/src/builtin_capabilities/bundle.py:70-90`
- Modify: `backend/scripts/seed_development.py:48-94`
- Modify: `backend/services/capability_worker/src/capability_worker/v2.py:1-80`
- Modify: direct `CapabilitySpec(...)` test factories returned by `rg -l 'CapabilitySpec\(' contracts algorithm backend --glob '*.py'`

**Interfaces:**
- Consumes: semantic `CapabilitySpec` fields already present in V2 and new separated V5 Provider contracts.
- Produces: `CapabilitySpec` with no `provider`; legacy `entrypoint`, `runtime`, `runtime_compatibility`, and `provider` payloads fail strict validation; `/internal/v2` capability execution returns typed unsupported-version rejection rather than dereferencing `capability.provider`.

- [ ] **Step 1: Replace the old migration expectation with failing rejection tests**

```python
def test_capability_spec_has_no_provider_field() -> None:
    assert "provider" not in CapabilitySpec.model_fields

@pytest.mark.parametrize("legacy_field", ["provider", "entrypoint", "runtime", "runtime_compatibility"])
def test_capability_spec_rejects_legacy_execution_fields(legacy_field: str) -> None:
    payload = semantic_capability_payload()
    payload[legacy_field] = {"kind": "function"} if legacy_field == "provider" else "legacy"
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        CapabilitySpec.model_validate(payload)
```

- [ ] **Step 2: Run focused tests to see the embedded Provider failure**

Run: `uv run pytest contracts/tests/test_v2_contracts.py -k 'provider or legacy_execution' -v`

Expected: FAIL because `provider` remains in `CapabilitySpec.model_fields` and the migration validator accepts legacy input.

- [ ] **Step 3: Delete the field and adapter, then make all constructors semantic-only**

Delete `provider: AutomatedProviderSpec`, delete the entire `migrate_legacy_entrypoint` validator, and remove now-unused provider imports from `v2.py`. In builtin bundle/SDK/seed factories, stop injecting a Provider into `CapabilitySpec`; leave existing separate `provider_specs.py` data untouched for P5 migration, but do not connect it through `CapabilitySpec`.

- [ ] **Step 4: Replace V2 worker execution with explicit rejection**

```python
@router.post("/internal/v2/capabilities/{capability_id}/invoke")
async def invoke_v2_capability(capability_id: str) -> NoReturn:
    del capability_id
    raise HTTPException(
        status_code=410,
        detail=V5ErrorResponse(error=V5ErrorDetail(
            code=V5ErrorCode.UNSUPPORTED_WORKFLOW_VERSION,
            message="V2 capability execution is unsupported by the V5 program",
            retryable=False,
            details={"requested_version": "v2", "supported_version": "v5"},
        )).model_dump(mode="json"),
    )
```

Match the actual route decorator in `capability_worker/v2.py`; preserve the route path but remove execution behavior that accesses `capability.provider`.

- [ ] **Step 5: Update direct test constructors without adding compatibility data**

Run: `rg -l 'CapabilitySpec\(' contracts algorithm backend --glob '*.py'`

For each listed test factory, remove only `provider=...`; delete assertions that V2 runs execute the embedded Provider because run compatibility is intentionally rejected. Keep semantic capability assertions.

- [ ] **Step 6: Run semantic capability and collection checks**

Run: `uv run pytest contracts/tests/test_v2_contracts.py algorithm/capabilities/tests/test_sdk.py backend/tests/unit/test_v2_runtime_execution.py --collect-only`

Expected: collection succeeds with no `CapabilitySpec` validation error.

Run: `uv run pytest contracts/tests/test_v2_contracts.py -k 'provider or legacy_execution' -v`

Expected: PASS and all four legacy fields are rejected.

- [ ] **Step 7: Commit the breaking semantic separation**

```bash
git add contracts/python/agent_contracts/src/agent_contracts/v2.py contracts/tests/test_v2_contracts.py algorithm/capabilities/src/builtin_capabilities/sdk.py algorithm/capabilities/src/builtin_capabilities/bundle.py backend/scripts/seed_development.py backend/services/capability_worker/src/capability_worker/v2.py algorithm/tests/test_agent_design_orchestrator.py algorithm/tests/test_v2_orchestrator.py algorithm/tests/test_stage_provider_resolver.py algorithm/tests/test_v2_planning.py backend/tests/unit/test_v2_runtime_execution.py backend/tests/unit/test_business_stage_runtime.py backend/tests/unit/test_v2_release.py
git diff --cached --check
git commit -m "refactor(contracts): remove embedded capability providers"
```

### Task 6: Add Control and Runtime ORM Foundation Models

**Files:**
- Create: `backend/packages/agent_sdk/src/agent_sdk/db/v5_models.py`
- Modify: `backend/migrations/env.py:7-9`
- Create: `backend/tests/unit/test_v5_model_metadata.py`

**Interfaces:**
- Consumes: `Base`, `UUIDPrimaryKeyMixin`, `TimestampMixin`; public JSON contracts from Tasks 1-4 are not imported by ORM.
- Produces: the 25 Control/Runtime ORM classes and table/column/index/constraint names in the Frozen Persistence Inventory.

- [ ] **Step 1: Write failing metadata inventory tests**

```python
CONTROL_TABLES = {
    "workflow_build_candidates_v5", "execution_binding_proposals_v5",
    "execution_bindings_v5", "human_provider_templates_v5",
    "capability_definitions_v5", "provider_definitions_v5",
    "capability_provider_bindings_v5", "provider_executors_v5",
    "capability_requirements_v5", "capability_gaps_v5",
    "execution_plan_snapshots_v5", "workflow_releases_v5", "workflow_compile_jobs_v5",
    "registry_lifecycle_events_v5", "registry_imports_v5",
}
RUNTIME_TABLES = {
    "workflow_runs_v5", "workflow_run_queue_v5", "action_executions_v5", "invocations_v5",
    "human_tasks_v5", "stage_checkpoints_v5", "governance_decisions_v5",
    "human_task_submissions_v5", "runtime_events_v5", "process_capture_events_v5",
}

def test_control_and_runtime_v5_metadata_is_complete() -> None:
    tables = Base.metadata.tables
    assert {name.removeprefix("control.") for name in tables if name.startswith("control.")} >= CONTROL_TABLES
    assert {name.removeprefix("runtime.") for name in tables if name.startswith("runtime.")} >= RUNTIME_TABLES

def test_every_v5_tenant_table_starts_an_index_with_workspace() -> None:
    for table in _v5_tables(Base.metadata):
        assert "workspace_id" in table.c
        assert any(tuple(column.name for column in index.columns)[:1] == ("workspace_id",)
                   for index in table.indexes)

def test_downstream_runtime_and_worker_columns_are_frozen() -> None:
    assert {"version"} <= Base.metadata.tables["runtime.action_executions_v5"].c.keys()
    assert {"request_sha256", "request", "result", "result_sha256", "attempts",
            "available_at", "lease_expires_at", "claimed_by"} <= (
        Base.metadata.tables["runtime.invocations_v5"].c.keys()
    )
    assert {"workflow_revision_hash", "build_candidate_hash", "idempotency_key",
            "lease_expires_at", "claimed_by", "result_release_id"} <= (
        Base.metadata.tables["control.workflow_compile_jobs_v5"].c.keys()
    )
```

- [ ] **Step 2: Verify metadata tests fail**

Run: `uv run pytest backend/tests/unit/test_v5_model_metadata.py -v`

Expected: FAIL with missing Control/Runtime V5 table sets.

- [ ] **Step 3: Implement the Control model group**

Use one class per Control table. Follow this exact pattern, substituting every column and named uniqueness rule from the inventory:

```python
class CapabilityDefinitionRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "capability_definitions_v5"
    __table_args__ = (
        UniqueConstraint("workspace_id", "capability_key", "version",
                         name="uq_v5_capability_definition_version"),
        Index("ix_v5_capability_definition_workspace_status", "workspace_id", "status"),
        {"schema": "control"},
    )
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    capability_key: Mapped[str] = mapped_column(String(300), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    definition: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
```

All foreign keys use `ondelete="RESTRICT"` for immutable build/registry/snapshot provenance and `ondelete="CASCADE"` only for runtime children owned by a Run or ActionExecution.

- [ ] **Step 4: Implement the Runtime model group and Human Task check**

```python
CheckConstraint(
    "(kind = 'ACTION_WORK' AND action_id IS NOT NULL AND gate_id IS NULL) OR "
    "(kind = 'GATE_DECISION' AND action_id IS NULL AND gate_id IS NOT NULL)",
    name="human_task_v5_exactly_one_target",
)
```

Use JSONB for public payload/ref fields, `DateTime(timezone=True)` for all instants, and no ORM relationships or repository methods.

- [ ] **Step 5: Import V5 metadata in Alembic and rerun tests**

Add `from agent_sdk.db import v5_models  # noqa: F401` beside the existing model import in `backend/migrations/env.py`.

Run: `uv run pytest backend/tests/unit/test_v5_model_metadata.py -v`

Expected: PASS for table inventory, workspace columns, indexes, unique names, FKs and Human Task check.

- [ ] **Step 6: Commit Control/Runtime ORM skeletons**

```bash
git add backend/packages/agent_sdk/src/agent_sdk/db/v5_models.py backend/migrations/env.py backend/tests/unit/test_v5_model_metadata.py
git diff --cached --check
git commit -m "feat(db): add V5 control and runtime model skeletons"
```

### Task 7: Add Algorithm ORM Foundation Models and Workspace-Scoped Sessions

**Files:**
- Create: `algorithm/services/algorithm_api/src/algorithm_api/v5_models.py`
- Modify: `algorithm/services/algorithm_api/src/algorithm_api/database.py`
- Modify: `algorithm/migrations/env.py`
- Modify: `backend/tests/unit/test_v5_model_metadata.py`

**Interfaces:**
- Consumes: existing `AlgorithmBase` and Algorithm database URL.
- Produces: ten Algorithm ORM table skeletons from the inventory and `AlgorithmDatabase.session(*, workspace_id: UUID | None = None) -> AsyncIterator[AsyncSession]`.

- [ ] **Step 1: Add failing Algorithm metadata and session-scope tests**

```python
ALGORITHM_TABLES = {
    "workflow_definitions_v5", "workflow_revisions_v5", "workflow_patches_v5",
    "stage_flow_patches_v5", "process_metric_observations_v5",
    "reference_datasets_v5", "dataset_items_v5", "dataset_reviews_v5",
    "dataset_adjudications_v5", "promotion_evaluations_v5",
}

def test_algorithm_v5_metadata_is_complete_and_tenant_scoped() -> None:
    assert set(AlgorithmBase.metadata.tables) >= ALGORITHM_TABLES
    for name in ALGORITHM_TABLES:
        assert "workspace_id" in AlgorithmBase.metadata.tables[name].c

@pytest.mark.asyncio
async def test_algorithm_session_sets_local_workspace(monkeypatch: pytest.MonkeyPatch) -> None:
    session = fake_async_session()
    database = AlgorithmDatabase("postgresql+asyncpg://unused")
    database.sessions = fake_sessionmaker(session)
    async with database.session(workspace_id=UUID(int=1)):
        pass
    session.execute.assert_awaited_once_with(
        text("SELECT set_config('app.workspace_id', :workspace_id, true)"),
        {"workspace_id": str(UUID(int=1))},
    )
```

- [ ] **Step 2: Verify Algorithm tests fail**

Run: `uv run pytest backend/tests/unit/test_v5_model_metadata.py -k algorithm -v`

Expected: FAIL because V5 tables are missing and `AlgorithmDatabase.session` rejects `workspace_id`.

- [ ] **Step 3: Implement the Algorithm table classes**

Create all ten classes in the Algorithm inventory. Use PostgreSQL UUID for every ID/workspace/FK, named uniqueness and indexes, JSONB for public contracts, and a check `window_end > window_start` on metrics. For `promotion_evaluations_v5`, persist the explicit Provider/Binding/Dataset/Policy and metric-window ref hashes supplied by the contract-writing repository; do not implement generated SQL expressions or promotion logic in P1.

- [ ] **Step 4: Add transaction-local workspace scope**

```python
@asynccontextmanager
async def session(self, *, workspace_id: UUID | None = None) -> AsyncIterator[AsyncSession]:
    async with self.sessions() as session:
        async with session.begin():
            if workspace_id is not None:
                await session.execute(
                    text("SELECT set_config('app.workspace_id', :workspace_id, true)"),
                    {"workspace_id": str(workspace_id)},
                )
            yield session
```

Import `UUID` and `text`. Existing call sites may omit `workspace_id` until their P2/P9 repository changes; RLS makes V5 tables return no rows without scope.

- [ ] **Step 5: Register Algorithm metadata and enable schema comparison**

Import `algorithm_api.v5_models` in `algorithm/migrations/env.py`; set `include_schemas=True` in offline and online `context.configure` calls.

- [ ] **Step 6: Run Algorithm metadata/session tests**

Run: `uv run pytest backend/tests/unit/test_v5_model_metadata.py -v`

Expected: PASS for all Control, Runtime and Algorithm metadata/session assertions.

- [ ] **Step 7: Commit Algorithm ORM skeletons**

```bash
git add algorithm/services/algorithm_api/src/algorithm_api/v5_models.py algorithm/services/algorithm_api/src/algorithm_api/database.py algorithm/migrations/env.py backend/tests/unit/test_v5_model_metadata.py
git diff --cached --check
git commit -m "feat(algorithm): add tenant-scoped V5 foundation models"
```

### Task 8: Create the Single Control Alembic Head with Tables, RLS, and Grants

**Files:**
- Create: `backend/migrations/versions/0027_v5_foundation.py`
- Create: `backend/tests/integration/test_v5_foundation_migrations.py`

**Interfaces:**
- Consumes: head `0026_provider_execution_upgrade`, Control/Runtime ORM inventory.
- Produces: revision `0027_v5_foundation`, `down_revision="0026_provider_execution_upgrade"`, all 25 Control/Runtime tables, RLS policies, and service grants.

- [ ] **Step 1: Write the failing Control head and migration-shape tests**

```python
def test_control_migrations_have_one_v5_head() -> None:
    output = subprocess.check_output(["uv", "run", "alembic", "heads"], text=True)
    assert output.split() == ["0027_v5_foundation", "(head)"]

@pytest.mark.integration
async def test_control_v5_tables_are_rls_forced(control_migrated_engine: AsyncEngine) -> None:
    rows = await _rls_rows(control_migrated_engine, schemas=("control", "runtime"), suffix="_v5")
    assert rows
    assert all(row.rowsecurity and row.forcerowsecurity for row in rows)
```

- [ ] **Step 2: Verify the head test fails**

Run: `uv run pytest backend/tests/integration/test_v5_foundation_migrations.py::test_control_migrations_have_one_v5_head -v`

Expected: FAIL because `alembic heads` reports `0026_provider_execution_upgrade (head)`.

- [ ] **Step 3: Implement table creation exactly from ORM metadata**

Write explicit `op.create_table`, `op.create_index`, checks and foreign keys rather than calling `Base.metadata.create_all`. Keep the table order: registry/templates; registry lifecycle/import; Build Candidate/proposals/bindings/requirements/gaps; Snapshot/release/compile job; Run/queue; ActionExecution; GovernanceDecision; Invocation; HumanTask/submission; StageCheckpoint; RuntimeEvent; ProcessCaptureEvent.

- [ ] **Step 4: Enable and force RLS on every V5 table**

```python
for schema, table in V5_TENANT_TABLES:
    qualified = f"{schema}.{table}"
    policy = f"{schema}_{table}_workspace_isolation"
    op.execute(f"ALTER TABLE {qualified} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {qualified} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {policy} ON {qualified} "
        "USING (workspace_id = nullif(current_setting('app.workspace_id', true), '')::uuid) "
        "WITH CHECK (workspace_id = nullif(current_setting('app.workspace_id', true), '')::uuid)"
    )
```

Grant `SELECT,INSERT,UPDATE` on Control tables to `control_service`; grant `SELECT` on immutable registry/Snapshot/Release tables to `runtime_service` and `worker_service`; grant `SELECT,INSERT,UPDATE,DELETE` on Runtime tables to `runtime_service`; grant `SELECT,INSERT,UPDATE` on Invocation to `worker_service`. Do not grant DDL or `BYPASSRLS`.

- [ ] **Step 5: Implement reverse-order downgrade**

Drop policies before tables, then drop child tables before parents. The downgrade is schema-only and does not migrate V5 data to old tables.

- [ ] **Step 6: Verify the Control chain has exactly one head**

Run: `uv run alembic heads`

Expected: exactly `0027_v5_foundation (head)` and no second line.

Run: `uv run alembic history --verbose`

Expected: `0027_v5_foundation -> 0026_provider_execution_upgrade` in one linear chain.

- [ ] **Step 7: Run empty-database migration/RLS integration tests**

Run: `uv run pytest backend/tests/integration/test_v5_foundation_migrations.py -k control -m integration -v`

Expected: PASS; all Control/Runtime V5 tables exist, are forced-RLS, workspace A cannot read/write workspace B, and required service grants exist.

- [ ] **Step 8: Commit the Control migration head**

```bash
git add backend/migrations/versions/0027_v5_foundation.py backend/tests/integration/test_v5_foundation_migrations.py
git diff --cached --check
git commit -m "feat(db): create single V5 control migration head"
```

### Task 9: Create the Single Algorithm Alembic Head with RLS and Grants

**Files:**
- Create: `algorithm/migrations/versions/0009_v5_foundation.py`
- Modify: `backend/tests/integration/test_v5_foundation_migrations.py`

**Interfaces:**
- Consumes: head `0008_workflow_graph_v4`, Algorithm ORM inventory.
- Produces: revision `0009_v5_foundation`, `down_revision="0008_workflow_graph_v4"`, all ten Algorithm tables, forced tenant RLS and `algorithm_service` grants.

- [ ] **Step 1: Add the failing Algorithm head assertion**

```python
def test_algorithm_migrations_have_one_v5_head() -> None:
    output = subprocess.check_output(
        ["uv", "run", "alembic", "-c", "algorithm/alembic.ini", "heads"], text=True
    )
    assert output.split() == ["0009_v5_foundation", "(head)"]
```

- [ ] **Step 2: Verify the Algorithm head test fails**

Run: `uv run pytest backend/tests/integration/test_v5_foundation_migrations.py::test_algorithm_migrations_have_one_v5_head -v`

Expected: FAIL because the current head is `0008_workflow_graph_v4`.

- [ ] **Step 3: Implement explicit Algorithm table DDL**

Create tables in this order: WorkflowDefinition, WorkflowRevision, WorkflowPatch, StageFlowPatch, ProcessMetricObservation, ReferenceDataset, DatasetItem, DatasetReview, DatasetAdjudication, PromotionEvaluation. Reproduce every named unique/index/check contract from the inventory.

- [ ] **Step 4: Add forced RLS and least-privilege grants**

Apply the same exact workspace policy expression as Task 8 to all ten tables. Grant `SELECT,INSERT,UPDATE,DELETE` on them to `algorithm_service`; grant no Algorithm table access to Runtime or Worker roles.

- [ ] **Step 5: Implement reverse-order downgrade and verify one head**

Run: `uv run alembic -c algorithm/alembic.ini heads`

Expected: exactly `0009_v5_foundation (head)`.

Run: `uv run alembic -c algorithm/alembic.ini history --verbose`

Expected: `0009_v5_foundation -> 0008_workflow_graph_v4` in one linear chain.

- [ ] **Step 6: Run empty-database migration and cross-workspace RLS tests**

Run: `uv run pytest backend/tests/integration/test_v5_foundation_migrations.py -m integration -v`

Expected: PASS for both databases; without `app.workspace_id` V5 selects return zero rows, scope A cannot observe scope B, and inserts with a mismatched UUID fail with an RLS policy error.

- [ ] **Step 7: Commit the Algorithm migration head**

```bash
git add algorithm/migrations/versions/0009_v5_foundation.py backend/tests/integration/test_v5_foundation_migrations.py
git diff --cached --check
git commit -m "feat(algorithm): create single V5 migration head"
```

### Task 10: Mount Schema-Only V5 APIs and Reject V2/V3/V4 Run Starts

**Files:**
- Create: `backend/services/control_api/src/control_api/v5.py`
- Create: `backend/services/runtime_api/src/runtime_api/v5.py`
- Create: `algorithm/services/algorithm_api/src/algorithm_api/v5.py`
- Create: `backend/services/capability_worker/src/capability_worker/v5.py`
- Modify: `backend/services/control_api/src/control_api/main.py:135-139,1841-2026`
- Modify: `backend/services/runtime_api/src/runtime_api/main.py:85-96,116-178`
- Modify: `algorithm/services/algorithm_api/src/algorithm_api/main.py:280-284`
- Modify: `backend/services/capability_worker/src/capability_worker/main.py`
- Create: `backend/tests/unit/test_v5_api_skeleton.py`
- Create: `backend/tests/unit/test_legacy_run_rejection.py`

**Interfaces:**
- Consumes: V5 request/response models and `V5ErrorResponse`.
- Produces: OpenAPI operations for authoring revisions/candidates, Build/compile/release, Registry item/version/transition/import, Run/Runtime/Human Task/debugger, locked worker Invocation, resolution/Gap, Process metrics/Dataset review and Promotion resources; every V5 operation returns typed `501` in P1. Produces exact V2/V3/V4 run-start `410` errors.

Freeze these route signatures:

| Service | Method/path | Request model | Declared success model (P1 still returns `501`) |
|---|---|---|---|
| Algorithm | `POST /internal/v5/workflows/{workflow_id}/patches` | `WorkflowPatch` | `WorkflowCandidateView` |
| Algorithm | `POST /internal/v5/workflows/{workflow_id}/stages/{stage_id}/patches` | `StageFlowPatch` | `StageFlowCandidateView` |
| Algorithm | `GET /internal/v5/workflows/{workflow_id}/revisions/{revision}` | none | `WorkflowRevision` |
| Algorithm | `GET /internal/v5/workflows/{workflow_id}/candidate` | none | `WorkflowCandidateView` |
| Algorithm | `POST /internal/v5/workflows/{workflow_id}/candidates/{candidate_id}/confirm` | `ConfirmWorkflowCandidateRequest` | `WorkflowRevision` |
| Control | `POST /api/v5/workflow-build-candidates` | `CreateHumanFirstBuildCandidateRequest` | `WorkflowBuildCandidate` |
| Control | `GET /api/v5/workflow-build-candidates/{candidate_id}/review` | none | `WorkflowBuildReview` |
| Control | `POST /api/v5/workflow-build-candidates/{candidate_id}/confirm` | `ConfirmWorkflowBuildCandidateRequest` | `WorkflowBuildCandidate` |
| Control | `POST /api/v5/workflow-build-candidates/{candidate_id}/compile` | `PublishWorkflowReleaseRequest` | `WorkflowCompileJobViewV5` |
| Control | `GET /api/v5/workflow-compile-jobs/{job_id}` | none | `WorkflowCompileJobViewV5` |
| Control | `GET /api/v5/workflow-releases/{release_id}` | none | `WorkflowReleaseV5` |
| Control | `GET /api/v5/execution-plan-snapshots/{snapshot_id}` | none | `ExecutionPlanSnapshot` |
| Control | `GET/POST /api/v5/capabilities` | create uses `CapabilityDefinition` | `RegistryVersionListV5`/`CapabilityDefinitionView` |
| Control | `GET /api/v5/capabilities/{resource_id}` | none | `RegistryItemV5` |
| Control | `GET /api/v5/capabilities/{resource_id}/versions/{version}` | none | `CapabilityDefinitionView` |
| Control | `POST /api/v5/capabilities/{resource_id}/versions/{version}/transitions` | `RegistryStatusTransitionRequest` | `CapabilityDefinitionView` |
| Control | `GET/POST /api/v5/providers` | create uses `ProviderDefinition` | `RegistryVersionListV5`/`ProviderDefinitionView` |
| Control | `GET /api/v5/providers/{resource_id}` | none | `RegistryItemV5` |
| Control | `GET /api/v5/providers/{resource_id}/versions/{version}` | none | `ProviderDefinitionView` |
| Control | `POST /api/v5/providers/{resource_id}/versions/{version}/transitions` | `RegistryStatusTransitionRequest` | `ProviderDefinitionView` |
| Control | `GET/POST /api/v5/capability-provider-bindings` | create uses `CapabilityProviderBinding` | `RegistryVersionListV5`/`CapabilityProviderBindingView` |
| Control | `GET /api/v5/capability-provider-bindings/{resource_id}` | none | `RegistryItemV5` |
| Control | `GET /api/v5/capability-provider-bindings/{resource_id}/versions/{version}` | none | `CapabilityProviderBindingView` |
| Control | `POST /api/v5/capability-provider-bindings/{resource_id}/versions/{version}/transitions` | `RegistryStatusTransitionRequest` | `CapabilityProviderBindingView` |
| Control | `GET/POST /api/v5/provider-executors` | create uses `ProviderExecutor` | `RegistryVersionListV5`/`ProviderExecutorView` |
| Control | `GET /api/v5/provider-executors/{resource_id}` | none | `RegistryItemV5` |
| Control | `GET /api/v5/provider-executors/{resource_id}/versions/{version}` | none | `ProviderExecutorView` |
| Control | `POST /api/v5/provider-executors/{resource_id}/versions/{version}/transitions` | `RegistryStatusTransitionRequest` | `ProviderExecutorView` |
| Control | `GET/POST /api/v5/human-provider-templates` | create uses `HumanProviderTemplate` | `RegistryVersionListV5`/`HumanProviderTemplateView` |
| Control | `GET /api/v5/human-provider-templates/{resource_id}` | none | `RegistryItemV5` |
| Control | `GET /api/v5/human-provider-templates/{resource_id}/versions/{version}` | none | `HumanProviderTemplateView` |
| Control | `POST /api/v5/human-provider-templates/{resource_id}/versions/{version}/transitions` | `RegistryStatusTransitionRequest` | `HumanProviderTemplateView` |
| Control | `POST /api/v5/registry-imports` | `RegistryImportRequest` | `RegistryImportResult` |
| Algorithm | `POST /internal/v5/capability-requirements/derive` | `ActionContract` plus refs/NFR body | `CapabilityRequirement` |
| Algorithm | `POST /internal/v5/capability-requirements/{requirement_id}/resolve` | requirement plus registry snapshot body | `CapabilityResolutionReport` |
| Control | `POST /api/v5/workflow-build-candidates/{candidate_id}/resolution-proposals` | list of `CapabilityResolutionReport` | list of `ExecutionBindingProposal` |
| Control | `GET /api/v5/capability-gaps` | none | list of `CapabilityGap` |
| Control | `GET /api/v5/capability-gaps/{gap_id}` | none | `CapabilityGap` |
| Control | `POST /api/v5/capability-gaps/{gap_id}/transitions` | frozen Gap transition body | `CapabilityGap` |
| Algorithm | `GET /internal/v5/process-metrics` | version/window query | list of `ProcessMetricObservation` |
| Control | `GET/POST /api/v5/reference-datasets` | create uses `ReferenceDataset` | dataset or list |
| Control | `GET /api/v5/reference-datasets/{dataset_id}/versions/{version}` | none | `ReferenceDataset` |
| Control | `GET /api/v5/reference-datasets/{dataset_id}/versions/{version}/export` | none | frozen governed export manifest |
| Control | `POST /api/v5/reference-datasets/{dataset_id}/items/{item_id}/reviews` | `DatasetReview` | `DatasetReview` |
| Control | `POST /api/v5/reference-datasets/{dataset_id}/items/{item_id}/adjudications` | `DatasetAdjudication` | `DatasetAdjudication` |
| Algorithm | `GET /internal/v5/stage-boundary-suggestions` | metric-window query | list of frozen suggestion envelopes |
| Algorithm | `POST /internal/v5/stage-boundary-suggestions/{suggestion_id}/accept` | idempotency body | `WorkflowCandidateView` or `StageFlowCandidateView` |
| Control | `POST /api/v5/promotion-evaluations` | `PromotionEvaluation` | `PromotionEvaluation` |
| Control | `GET /api/v5/promotion-evaluations/{evaluation_id}` | none | `PromotionEvaluation` |
| Control | `POST /api/v5/workflow-releases/{release_id}/runs` | `CreateWorkflowRunV5Request` | `WorkflowRunV5View` |
| Control | `GET /api/v5/runs/{run_id}` | none | `WorkflowRunV5View` |
| Control | `GET /api/v5/human-tasks/{task_id}` | none | `HumanTaskV5` |
| Control | `POST /api/v5/human-tasks/{task_id}/claim` | `ClaimHumanTaskV5Request` | `HumanTaskV5` |
| Control | `POST /api/v5/human-tasks/{task_id}/submissions` | `SubmitHumanTaskV5Request` | `HumanTaskSubmissionV5` |
| Runtime | `POST /internal/v5/workflow-releases/{release_id}/runs` | `CreateWorkflowRunV5Request` | `WorkflowRunV5View` |
| Runtime | `GET /internal/v5/runs/{run_id}` | none | `WorkflowRunV5View` |
| Runtime | `GET /internal/v5/runs/{run_id}/action-executions` | none | list of `ActionExecution` |
| Runtime | `GET /internal/v5/runs/{run_id}/checkpoints` | none | list of `StageCheckpoint` |
| Runtime | `POST /internal/v5/human-tasks/{task_id}/claim` | `ClaimHumanTaskV5Request` | `HumanTaskV5` |
| Runtime | `POST /internal/v5/human-tasks/{task_id}/submissions` | `SubmitHumanTaskV5Request` | `HumanTaskSubmissionV5` |
| Runtime | `POST /internal/v5/runs/{run_id}/resume` | `ResumeWorkflowRunV5Request` | `WorkflowRunV5View` |
| Runtime | `POST /internal/v5/runs/{run_id}/cancel` | `CancelWorkflowRunV5Request` | `CancelWorkflowRunV5Response` |
| Runtime | `GET /internal/v5/runs/{run_id}/debugger` | none | `RuntimeDebuggerV5View` |
| Runtime | `GET /internal/v5/runs/{run_id}/events` | `after_sequence` query | list of `RuntimeEventV5` |
| Worker | `POST /internal/v5/invocations` | `LockedProviderExecutionRequest` | `LockedProviderExecutionResult` |

- [ ] **Step 1: Write failing OpenAPI skeleton tests**

```python
def test_all_services_publish_v5_skeleton_paths() -> None:
    assert "/api/v5/workflow-releases/{release_id}/runs" in control_app.openapi()["paths"]
    assert "/internal/v5/workflow-releases/{release_id}/runs" in runtime_app.openapi()["paths"]
    assert "/internal/v5/workflows/{workflow_id}/patches" in algorithm_app.openapi()["paths"]
    assert "/internal/v5/invocations" in worker_app.openapi()["paths"]
    assert "/internal/v5/runs/{run_id}/debugger" in runtime_app.openapi()["paths"]
    assert "/api/v5/capabilities/{resource_id}/versions/{version}" in control_app.openapi()["paths"]
    assert "/api/v5/providers/{resource_id}/versions/{version}/transitions" in control_app.openapi()["paths"]
    assert "/api/v5/reference-datasets/{dataset_id}/versions/{version}/export" in control_app.openapi()["paths"]

def test_v5_skeleton_never_claims_success_in_p1() -> None:
    response = TestClient(control_app).get("/api/v5/capability-gaps")
    assert response.status_code == 501
    assert response.json()["error"]["code"] == "FOUNDATION_BEHAVIOR_NOT_IMPLEMENTED"
```

- [ ] **Step 2: Write parameterized failing legacy run-rejection tests**

```python
@pytest.mark.parametrize("version", ["v2", "v3", "v4"])
def test_public_legacy_run_start_is_explicitly_gone(version: str, monkeypatch) -> None:
    service_request = AsyncMock()
    monkeypatch.setattr(control_main, "_service_request", service_request)
    response = authenticated_client.post(
        f"/api/{version}/workflow-releases/{UUID(int=1)}/runs", json=LEGACY_RUN_REQUEST
    )
    assert response.status_code == 410
    assert response.json()["error"] == {
        "code": "UNSUPPORTED_WORKFLOW_VERSION",
        "message": f"{version.upper()} workflow runs are unsupported by the V5 program",
        "retryable": False,
        "details": {"requested_version": version, "supported_version": "v5"},
    }
    service_request.assert_not_awaited()
```

Add the corresponding internal test for `/internal/v2`, `/internal/v3`, and `/internal/v4`; patch database session and queue enqueue mocks and assert neither is called.

- [ ] **Step 3: Run API tests to verify missing paths and old execution**

Run: `uv run pytest backend/tests/unit/test_v5_api_skeleton.py backend/tests/unit/test_legacy_run_rejection.py -v`

Expected: FAIL because V5 paths are absent and V3/V4 currently call `_start_workflow_run`.

- [ ] **Step 4: Implement one shared schema-only failure helper per service**

```python
def foundation_only(resource: str) -> JSONResponse:
    error = V5ErrorResponse(error=V5ErrorDetail(
        code=V5ErrorCode.FOUNDATION_BEHAVIOR_NOT_IMPLEMENTED,
        message=f"V5 {resource} behavior is assigned to a downstream implementation plan",
        retryable=False,
        details={"foundation_plan": "P1"},
    ))
    return JSONResponse(status_code=501, content=error.model_dump(mode="json"))
```

Declare every route with its frozen request, `response_model`, and `responses={501: {"model": V5ErrorResponse}}`; return only `foundation_only`. Do not import a repository, database, queue, compiler, resolver, worker or Catalog.

- [ ] **Step 5: Mount all four routers**

Create `APIRouter()` instances, then `app.include_router(v5_router)` after each FastAPI app is created. Mount Control, Runtime, Algorithm, and capability-worker routers; keep health/readiness paths unchanged.

- [ ] **Step 6: Replace V2/V3/V4 public and internal run starters with typed `410` handlers**

```python
def unsupported_run_version(version: str) -> JSONResponse:
    error = V5ErrorResponse(error=V5ErrorDetail(
        code=V5ErrorCode.UNSUPPORTED_WORKFLOW_VERSION,
        message=f"{version.upper()} workflow runs are unsupported by the V5 program",
        retryable=False,
        details={"requested_version": version, "supported_version": "v5"},
    ))
    return JSONResponse(status_code=410, content=error.model_dump(mode="json"))
```

Keep legacy paths present so callers receive explicit rejection instead of `404`. Add `responses={410: {"model": V5ErrorResponse}}`, return `unsupported_run_version(version)`, and remove calls to `_start_workflow_run`/`WorkflowRunRepository.create`. Do not delete read-only historical inspection routes in P1; P7 owns old route removal.

- [ ] **Step 7: Run API skeleton and rejection tests**

Run: `uv run pytest backend/tests/unit/test_v5_api_skeleton.py backend/tests/unit/test_legacy_run_rejection.py -v`

Expected: PASS; every V5 route returns `501`, every V2/V3/V4 start returns `410`, and behavior/database/queue mocks have zero calls.

- [ ] **Step 8: Commit API schemas and version rejection**

```bash
git add backend/services/control_api/src/control_api/v5.py backend/services/runtime_api/src/runtime_api/v5.py algorithm/services/algorithm_api/src/algorithm_api/v5.py backend/services/capability_worker/src/capability_worker/v5.py backend/services/control_api/src/control_api/main.py backend/services/runtime_api/src/runtime_api/main.py algorithm/services/algorithm_api/src/algorithm_api/main.py backend/services/capability_worker/src/capability_worker/main.py backend/tests/unit/test_v5_api_skeleton.py backend/tests/unit/test_legacy_run_rejection.py
git diff --cached --check
git commit -m "feat(api): publish V5 skeleton and reject legacy runs"
```

### Task 11: Implement the Guarded V5 Data Reset

**Files:**
- Create: `backend/scripts/v5_data_reset.py`
- Create: `backend/tests/unit/test_v5_data_reset.py`
- Modify: `Makefile`

**Interfaces:**
- Consumes: Control head `0027_v5_foundation`, Algorithm head `0009_v5_foundation`, `Settings`, `ArtifactObjectStore`.
- Produces: `async reset() -> None`, CLI `python -m backend.scripts.v5_data_reset`, and `make v5-data-reset`.

The reset preserves `platform.organizations`, `platform.workspaces`, `platform.users`, and `platform.memberships`. It deletes all old/V5 authoring, Build, Release, Run, Registry, capture, dataset and promotion rows. It deletes exact object keys read from artifact/release tables before database rows. It accepts only both empty databases as a no-op or exactly the two V5 heads as a reset; mixed, old, future, or multiple heads are rejected.

- [ ] **Step 1: Write failing head-selection and environment tests**

```python
def test_reset_action_accepts_only_empty_or_exact_v5_heads() -> None:
    assert _reset_action((), ()) == "skip"
    assert _reset_action(("0027_v5_foundation",), ("0009_v5_foundation",)) == "reset"
    with pytest.raises(RuntimeError, match="refuses unsupported database revisions"):
        _reset_action(("0026_provider_execution_upgrade",), ("0009_v5_foundation",))

@pytest.mark.asyncio
async def test_reset_rejects_production_before_creating_engines(monkeypatch) -> None:
    factory = Mock()
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setattr(reset_script, "create_async_engine", factory)
    with pytest.raises(RuntimeError, match="forbidden when APP_ENV=production"):
        await reset_script.reset()
    factory.assert_not_called()
```

- [ ] **Step 2: Write failing maintenance, active-run and deletion-order tests**

```python
@pytest.mark.asyncio
async def test_reset_requires_window_before_object_or_row_access(monkeypatch) -> None:
    configured = configure_exact_heads(monkeypatch)
    monkeypatch.delenv("MAINTENANCE_WINDOW", raising=False)
    with pytest.raises(RuntimeError, match="MAINTENANCE_WINDOW=1"):
        await reset_script.reset()
    configured.object_keys.assert_not_awaited()
    configured.delete_rows.assert_not_awaited()

@pytest.mark.asyncio
async def test_reset_refuses_active_runs_before_object_deletion(monkeypatch) -> None:
    configured = configure_exact_heads(monkeypatch, active_runs=1)
    monkeypatch.setenv("MAINTENANCE_WINDOW", "1")
    with pytest.raises(RuntimeError, match="refuses active workflow runs"):
        await reset_script.reset()
    configured.store.delete.assert_not_called()
    configured.delete_rows.assert_not_awaited()
```

- [ ] **Step 3: Verify the reset tests fail before the module exists**

Run: `uv run pytest backend/tests/unit/test_v5_data_reset.py -v`

Expected: FAIL during collection with `ImportError: cannot import name 'v5_data_reset'`.

- [ ] **Step 4: Implement guards in side-effect-safe order**

```python
async def reset() -> None:
    settings = Settings()
    if settings.app_env == "production":
        raise RuntimeError("V5 data reset is forbidden when APP_ENV=production")
    if os.environ.get("MAINTENANCE_WINDOW") != "1":
        raise RuntimeError("V5 data reset requires MAINTENANCE_WINDOW=1")
    main = create_async_engine(settings.database_url)
    algorithm = create_async_engine(_algorithm_url())
    try:
        heads = await asyncio.gather(_versions(main), _versions(algorithm))
        if _reset_action(*heads) == "skip":
            return
        if await _active_run_count(main):
            raise RuntimeError("V5 data reset refuses active workflow runs")
        keys = await _object_keys(main)
        store = ArtifactObjectStore(settings)
        for key in keys:
            store.delete(key)
        await _delete_rows(main, MAIN_DELETE_ORDER)
        await _delete_rows(algorithm, ALGORITHM_DELETE_ORDER)
    finally:
        await main.dispose()
        await algorithm.dispose()
```

Require active statuses from old and V5 Run tables: `QUEUED`, `PENDING`, `RUNNING`, `WAITING_USER`, `WAITING_EXTERNAL`, `WAITING_FOR_HUMAN`, `CANCELLING`.

- [ ] **Step 5: Freeze exact child-to-parent delete order**

`MAIN_DELETE_ORDER` is exact and child-first: `runtime.process_capture_events_v5`, `runtime.runtime_events_v5`, `runtime.human_task_submissions_v5`, old Human/run event tables, `runtime.stage_checkpoints_v5`, `runtime.human_tasks_v5`, `runtime.invocations_v5`, `runtime.governance_decisions_v5`, `runtime.action_executions_v5`, `runtime.workflow_run_queue_v5`, old queue/checkpoint tables, `runtime.workflow_runs_v5`, old Runs/artifacts, `control.workflow_compile_jobs_v5`, `control.workflow_releases_v5`, `control.execution_plan_snapshots_v5`, `control.capability_gaps_v5`, `control.capability_requirements_v5`, `control.execution_bindings_v5`, `control.execution_binding_proposals_v5`, `control.workflow_build_candidates_v5`, `control.registry_lifecycle_events_v5`, `control.registry_imports_v5`, then Provider/Capability/Binding/Executor/Human Template registries and old Agent/project/release records. `ALGORITHM_DELETE_ORDER` is `dataset_adjudications_v5`, `dataset_reviews_v5`, `dataset_items_v5`, `promotion_evaluations_v5`, `process_metric_observations_v5`, `stage_flow_patches_v5`, `workflow_patches_v5`, `reference_datasets_v5`, `workflow_revisions_v5`, `workflow_definitions_v5`, then old graph/session/planning/projection tables. Each table is existence-checked with `to_regclass`; use static tuple constants only, never user input.

- [ ] **Step 6: Add the Make target**

```make
.PHONY: v5-data-reset
v5-data-reset:
	uv run python -m backend.scripts.v5_data_reset
```

- [ ] **Step 7: Run reset tests**

Run: `uv run pytest backend/tests/unit/test_v5_data_reset.py -v`

Expected: PASS for production-before-engine, maintenance-before-read, exact-head, active-run, object-failure-before-row-deletion, child-first order, disposal and empty-database no-op cases.

- [ ] **Step 8: Commit the reset mechanism**

```bash
git add backend/scripts/v5_data_reset.py backend/tests/unit/test_v5_data_reset.py Makefile
git diff --cached --check
git commit -m "feat(ops): add guarded V5 data reset"
```

### Task 12: Export V5 JSON Schema/OpenAPI and Generate TypeScript Deterministically

**Files:**
- Modify: `backend/scripts/export_contracts.py`
- Modify: `frontend/console/package.json`
- Generate: `contracts/schemas/*.v5.json`
- Generate: `contracts/openapi/control-api.json`
- Generate: `contracts/openapi/runtime-api.json`
- Generate: `contracts/openapi/algorithm-api.json`
- Generate: `frontend/console/src/generated/control-api.ts`
- Generate: `frontend/console/src/generated/runtime-api.ts`
- Generate: `frontend/console/src/generated/algorithm-api.ts`
- Generate: `frontend/console/src/generated/capability-worker.ts`
- Modify: `Makefile`
- Create: `backend/tests/unit/test_v5_contract_export.py`

**Interfaces:**
- Consumes: all V5 top-level public models and four FastAPI apps.
- Produces: deterministic sorted JSON Schema/OpenAPI, generated TS, `render_typescript_inputs()`, `make contracts`, and drift-checking `make contracts-check`.

Export these schema names at minimum: `workflow-graph.v5`, `workflow-revision.v5`, `workflow-candidate-view.v5`, `stage-flow.v5`, `action-contract.v5`, `workflow-patch.v5`, `stage-flow-patch.v5`, `workflow-build-candidate.v5`, `workflow-build-review.v5`, `workflow-compile-job.v5`, `execution-binding-proposal.v5`, `execution-binding.v5`, `execution-plan-snapshot.v5`, `capability-definition.v5`, `provider-definition.v5`, `capability-provider-binding.v5`, `provider-executor.v5`, `human-provider-template.v5`, `registry-item.v5`, `registry-version.v5`, `registry-import.v5`, `action-execution.v5`, `invocation.v5`, `locked-provider-execution-request.v5`, `locked-provider-execution-result.v5`, `human-task.v5`, `human-task-submission.v5`, `stage-checkpoint.v5`, `runtime-event.v5`, `runtime-debugger.v5`, `capability-requirement.v5`, `capability-resolution-report.v5`, `capability-gap.v5`, `governance-decision.v5`, `process-capture-event.v5`, `process-metric-observation.v5`, `reference-dataset.v5`, `dataset-item.v5`, `dataset-review.v5`, `dataset-adjudication.v5`, and `promotion-evaluation.v5`.

- [ ] **Step 1: Write failing export inventory and drift tests**

```python
def test_export_contains_every_frozen_v5_schema() -> None:
    outputs = export_contracts.render()
    names = {path.name for path in outputs}
    assert REQUIRED_V5_SCHEMA_FILES <= names

def test_v5_openapi_contains_typed_error_and_skeleton_routes() -> None:
    control = json.loads(export_contracts.render()[CONTRACT_ROOT / "openapi/control-api.json"])
    assert "/api/v5/workflow-releases/{release_id}/runs" in control["paths"]
    assert "V5ErrorResponse" in control["components"]["schemas"]
```

- [ ] **Step 2: Run export tests to verify missing outputs**

Run: `uv run pytest backend/tests/unit/test_v5_contract_export.py -v`

Expected: FAIL listing all missing `.v5.json` schemas.

- [ ] **Step 3: Register every V5 top-level model in `MODELS`**

Import each model from `agent_contracts`, add the exact schema keys above, retain `json.dumps(..., ensure_ascii=False, indent=2, sort_keys=True) + "\n"`, and keep stale-file deletion restricted to generated `contracts/schemas` and `contracts/openapi` roots.

- [ ] **Step 4: Add deterministic TypeScript generation scripts**

```json
{
  "scripts": {
    "generate:api": "openapi-typescript ../../contracts/openapi/control-api.json -o src/generated/control-api.ts && openapi-typescript ../../contracts/openapi/runtime-api.json -o src/generated/runtime-api.ts && openapi-typescript ../../contracts/openapi/algorithm-api.json -o src/generated/algorithm-api.ts && openapi-typescript ../../contracts/openapi/capability-worker.json -o src/generated/capability-worker.ts",
    "generate:api:check": "npm run generate:api && git diff --exit-code -- src/generated"
  }
}
```

Do not hand-edit generated `.ts` files and do not export V5 types from `frontend/console/src/types.ts`; P6 imports generated operation/schema types directly.

- [ ] **Step 5: Split generation and checks in Make**

```make
.PHONY: contracts contracts-check
contracts:
	uv run python -m backend.scripts.export_contracts
	cd frontend/console && npm run generate:api

contracts-check:
	uv run python -m backend.scripts.export_contracts --check
	cd frontend/console && npm run generate:api:check
```

Add `$(MAKE) contracts-check` to `check`; do not invoke a mutating generator from `check` except the TypeScript script's generate-then-diff check.

- [ ] **Step 6: Generate schemas, OpenAPI, and TypeScript**

Run: `make contracts`

Expected: command exits 0; V5 schema files and four generated TypeScript files are created; OpenAPI includes all V5 skeleton routes.

- [ ] **Step 7: Verify deterministic regeneration**

Run: `make contracts-check`

Expected: exit 0 with no `generated contract drift` and no Git diff under `frontend/console/src/generated`.

- [ ] **Step 8: Run export and frontend type checks**

Run: `uv run pytest backend/tests/unit/test_v5_contract_export.py -v`

Expected: PASS.

Run: `cd frontend/console && npm run typecheck`

Expected: PASS with generated V5 schema names available in each `components["schemas"]` type.

- [ ] **Step 9: Commit all generated contracts together**

```bash
git add backend/scripts/export_contracts.py backend/tests/unit/test_v5_contract_export.py frontend/console/package.json frontend/console/src/generated contracts/schemas contracts/openapi Makefile
git diff --cached --check
git commit -m "build(contracts): generate frozen V5 API types"
```

### Task 13: Add Foundation Fixtures, Canonical Manifests, and Hash Verification

**Files:**
- Create: `contracts/fixtures/v5/foundation/workflow-graph.v5.json`
- Create: `contracts/fixtures/v5/foundation/workflow-revision.v5.json`
- Create: `contracts/fixtures/v5/foundation/human-build-candidate.v5.json`
- Create: `contracts/fixtures/v5/foundation/execution-plan-snapshot.v5.json`
- Create: `contracts/fixtures/v5/foundation/process-capture.v5.json`
- Create: `contracts/fixtures/v5/foundation/locked-provider-execution.v5.json`
- Create: `contracts/fixtures/v5/foundation/runtime-debugger.v5.json`
- Create: `contracts/fixtures/v5/foundation/reference-dataset.v5.json`
- Create: `contracts/fixtures/v5/foundation/promotion-evaluation.v5.json`
- Create: `backend/scripts/freeze_v5_foundation.py`
- Create: `backend/tests/unit/test_freeze_v5_foundation.py`
- Generate: `contracts/fixtures/v5/foundation-manifest.json`
- Generate: `contracts/foundation/v5-foundation.json`
- Modify: `Makefile`

**Interfaces:**
- Consumes: canonical JSON from `agent_contracts.base`, V5 models, Git, Alembic heads, generated schemas/OpenAPI/TypeScript.
- Produces: `canonical_file_set_hash(paths: Sequence[Path]) -> Sha256`, `render_fixture_manifest(foundation_commit: str) -> str`, `render_foundation_manifest(foundation_commit: str) -> str`, `write(foundation_commit: str) -> None`, and `check(expected_parent: str | None = None) -> None`.

Aggregate hashes use this exact algorithm: normalize each generated JSON file by parsing and serializing with `sort_keys=True,separators=(",", ":"),ensure_ascii=False`; generated TypeScript uses exact UTF-8 bytes after normalizing CRLF to LF; compute each file SHA-256; sort repository-relative POSIX paths; hash UTF-8 lines `"{path}\0{file_sha256}\n"`. The Fixture manifest hash is the SHA-256 of its canonical JSON bytes.

- [ ] **Step 1: Write failing canonical-hash tests**

```python
def test_file_set_hash_is_path_sorted_and_json_format_independent(tmp_path: Path) -> None:
    write_json(tmp_path / "b.json", {"b": 2, "a": 1}, indent=4)
    write_json(tmp_path / "a.json", {"z": 0}, indent=None)
    first = canonical_file_set_hash([tmp_path / "b.json", tmp_path / "a.json"], root=tmp_path)
    write_json(tmp_path / "b.json", {"a": 1, "b": 2}, indent=1)
    second = canonical_file_set_hash([tmp_path / "a.json", tmp_path / "b.json"], root=tmp_path)
    assert first == second

def test_manifest_freezes_required_fields() -> None:
    manifest = FoundationManifestV5.model_validate_json(
        render_foundation_manifest("a" * 40)
    )
    assert manifest.control_database_migration_head == "0027_v5_foundation"
    assert manifest.algorithm_database_migration_head == "0009_v5_foundation"
```

- [ ] **Step 2: Verify freeze tests fail before implementation**

Run: `uv run pytest backend/tests/unit/test_freeze_v5_foundation.py -v`

Expected: FAIL during collection with `ModuleNotFoundError: backend.scripts.freeze_v5_foundation`.

- [ ] **Step 3: Create nine complete validated fixtures**

Use fixed IDs and timestamps for deterministic output: UUIDs `00000000-0000-0000-0000-000000000001` upward, resource hashes `0` through `f` repeated 64 times, and `2026-08-12T00:00:00Z`. The Workflow fixture has START -> one Stage -> explicit HUMAN_GATE -> END and one `review_submission` Action; the Revision fixture is confirmed and hashes that graph. The Build Candidate binds only the Action with `HUMAN_PRIMARY` and lists the Gate without a binding. The Snapshot stores full Workflow topology, the Gate decision schema/routes, an `ACTION_WORK` descriptor, a `GATE_DECISION` descriptor, one HUMAN Provider candidate using `human.task-center`, and no Catalog. The locked-execution fixture includes exact Capability/Provider/Binding/Executor/candidate refs, canonical request hash and terminal result hash. The debugger fixture includes one queue lease, versioned ActionExecution, idempotent Human submission, ordered Runtime events and checkpoint. The Capture fixture references the same Revision/Action Contract/Binding/Snapshot, includes source event, minimized summaries, evidence, latency/revision/handoff dimensions, policy refs, uses `v5.process_capture.recorded`, has `dataset_eligible=false`, and contains no Gold claim. The Reference Dataset fixture includes purpose/consent/redaction/access/retention/provenance, one unreviewed item and remains `REFERENCE`; the pending Offline Promotion fixture locks Provider/Binding/Dataset/Policy/metric refs and has no new Binding/Release.

Validate each loaded JSON against its public model in the fixture-manifest generator before hashing.

- [ ] **Step 4: Implement canonical file-set hashing and head checks**

```python
def canonical_file_set_hash(paths: Sequence[Path], *, root: Path = PROJECT_ROOT) -> str:
    lines: list[bytes] = []
    for path in sorted(paths, key=lambda item: item.relative_to(root).as_posix()):
        data = canonical_json_bytes(path) if path.suffix == ".json" else normalized_bytes(path)
        digest = hashlib.sha256(data).hexdigest()
        relative = path.relative_to(root).as_posix()
        lines.append(f"{relative}\0{digest}\n".encode())
    return hashlib.sha256(b"".join(lines)).hexdigest()
```

Call Alembic through `subprocess.run(..., check=True, capture_output=True, text=True)` and require exactly one parsed head matching each literal. Reject dirty generated artifacts in `check` by comparing rendered content to disk, not by rewriting.

- [ ] **Step 5: Implement the fixture and Foundation manifest renderers**

Fixture entries are sorted by path and contain `path`, the fixture's literal `schema_version`, and canonical content hash. Foundation fields are exactly those in `FoundationManifestV5`; aggregate schema hash includes only `contracts/schemas/*.v5.json`, OpenAPI hash includes the four API JSON files, and TypeScript hash includes the four generated files.

- [ ] **Step 6: Add Make targets for pre-attestation checks**

```make
.PHONY: v5-foundation-write v5-foundation-check
v5-foundation-write:
	test -n "$(FOUNDATION_COMMIT)"
	uv run python -m backend.scripts.freeze_v5_foundation --write --foundation-commit "$(FOUNDATION_COMMIT)"

v5-foundation-check:
	uv run python -m backend.scripts.freeze_v5_foundation --check
```

- [ ] **Step 7: Run fixture/hash tests**

Run: `uv run pytest backend/tests/unit/test_freeze_v5_foundation.py -v`

Expected: PASS for normalization, path sorting, fixture validation, one-head enforcement, drift reporting and exact manifest fields.

- [ ] **Step 8: Commit fixtures and freeze tooling as the Foundation payload commit**

```bash
git add contracts/fixtures/v5/foundation backend/scripts/freeze_v5_foundation.py backend/tests/unit/test_freeze_v5_foundation.py Makefile
git diff --cached --check
git commit -m "feat(foundation): add V5 fixtures and freeze tooling"
```

Record the resulting full 40-character hash:

Run: `git rev-parse HEAD`

Expected: one lowercase 40-character SHA; this is the immutable Foundation payload commit recorded in both manifests.

- [ ] **Step 9: Generate both manifests from the payload commit**

Run: `make v5-foundation-write FOUNDATION_COMMIT="$(git rev-parse HEAD)"`

Expected: creates `contracts/fixtures/v5/foundation-manifest.json` and `contracts/foundation/v5-foundation.json`; both `foundation_commit` fields equal the current payload commit.

- [ ] **Step 10: Verify manifests before attestation**

Run: `make v5-foundation-check`

Expected: PASS; all six required hashes/heads and the Fixture manifest validate against disk.

- [ ] **Step 11: Commit only the generated attestation manifests**

```bash
git add contracts/fixtures/v5/foundation-manifest.json contracts/foundation/v5-foundation.json
git diff --cached --check
git commit -m "chore(foundation): attest V5 foundation hashes"
```

This manifest-only attestation commit is the common branch point for P2-P5. `foundation_commit` intentionally records its parent payload commit because a Git commit cannot contain its own hash. Downstream verification requires `git rev-parse HEAD^` to equal the recorded payload hash at the branch point; all P2-P5 branches start from the same attestation commit.

### Task 14: Run P1 Acceptance, Drift, and Scope Verification

**Files:**
- Verify: `contracts/foundation/v5-foundation.json`
- Verify: `contracts/fixtures/v5/foundation-manifest.json`

**Interfaces:**
- Consumes: complete P1 implementation and attestation.
- Produces: reproducible evidence that contracts, migrations, RLS, reset safety, API skeletons, run rejection, generated files, fixtures and hashes are frozen without implementing P2-P9 behavior.

- [ ] **Step 1: Verify no placeholder or compatibility language remains in P1 source**

Run: `rg -n 'migrate_legacy_entrypoint|CapabilitySpec.*provider|historical releases remain executable|placeholder implementation|freeze-manifest|WorkflowCandidate[^V]|ConfirmPatchV5Request|RunDebuggerView' contracts backend algorithm frontend/console/src/generated Makefile`

Expected: no matches. `FOUNDATION_BEHAVIOR_NOT_IMPLEMENTED` is an intentional public error code, not a source placeholder. The only manifest paths are `contracts/foundation/v5-foundation.json` and `contracts/fixtures/v5/foundation-manifest.json`.

- [ ] **Step 2: Verify V5 contract-focused tests**

Run: `uv run pytest contracts/tests/test_v5_workflow_contracts.py contracts/tests/test_v5_build_contracts.py contracts/tests/test_v5_runtime_contracts.py contracts/tests/test_v5_governance_contracts.py contracts/tests/test_v2_contracts.py -v`

Expected: PASS.

- [ ] **Step 3: Verify model, API, reset, export and freeze unit tests**

Run: `uv run pytest backend/tests/unit/test_v5_model_metadata.py backend/tests/unit/test_v5_api_skeleton.py backend/tests/unit/test_legacy_run_rejection.py backend/tests/unit/test_v5_data_reset.py backend/tests/unit/test_v5_contract_export.py backend/tests/unit/test_freeze_v5_foundation.py -v`

Expected: PASS.

- [ ] **Step 4: Verify formatting, lint and strict typing**

Run: `uv run ruff check contracts backend algorithm tests`

Expected: PASS.

Run: `uv run mypy`

Expected: PASS.

- [ ] **Step 5: Verify both fresh database migrations and RLS**

Run: `uv run pytest backend/tests/integration/test_v5_foundation_migrations.py -m integration -v`

Expected: PASS against disposable PostgreSQL databases.

- [ ] **Step 6: Verify exactly two single heads, one per database**

Run: `uv run alembic heads`

Expected: exactly `0027_v5_foundation (head)`.

Run: `uv run alembic -c algorithm/alembic.ini heads`

Expected: exactly `0009_v5_foundation (head)`.

- [ ] **Step 7: Verify generated artifacts and frontend compilation**

Run: `make contracts-check`

Expected: PASS with no generated drift.

Run: `cd frontend/console && npm run typecheck && npm run test && npm run build`

Expected: all commands PASS.

- [ ] **Step 8: Verify Foundation attestation parent and hashes**

Run: `test "$(git rev-parse HEAD^)" = "$(uv run python -c 'import json; print(json.load(open("contracts/foundation/v5-foundation.json"))["foundation_commit"])')"`

Expected: exit 0 at the attestation branch point.

Run: `make v5-foundation-check`

Expected: PASS and report these exact heads: `0027_v5_foundation`, `0009_v5_foundation`.

- [ ] **Step 9: Inspect changed files for P1-only scope**

Run: `git diff --name-only HEAD~14..HEAD`

Expected: every path appears in the Explicit File Structure; there are no P2-P9 repositories, compilers, runtime state machines, registry services, resolver algorithms, console views/stores, or promotion workers.

- [ ] **Step 10: Record the branch point without making another commit**

Run: `git status --short`

Expected: clean worktree.

Run: `git rev-parse HEAD`

Expected: the common attestation commit from which P2-P5 create branches. Do not amend it. This acceptance step does not reserve or describe any post-P1 contract/schema correction; all P2-P9 seams are present before attestation.

## P1 Completion Gate

P1 is accepted only when all of the following are simultaneously true:

- Every model named in the Goal and Frozen Persistence Inventory imports from `agent_contracts` and has a generated `.v5.json` schema where specified; `WorkflowCandidateView` is the only Workflow candidate view name and no alias is exported.
- `WorkflowGraphV5`, immutable `WorkflowRevision`, StageFlow, Action Contract, validation report and Patch types contain no implementation binding.
- Build Candidate/review/confirmation/compile job/release seams are frozen; Snapshot is immutable-hash-addressable, stores full Workflow topology and Human Gate data, and contains no open Catalog.
- Capability, Provider, CapabilityProviderBinding, ProviderExecutor and HumanProviderTemplate are separate public resources/tables with item/version/transition/import contracts, lifecycle events and import idempotency.
- ActionExecution has optimistic `version`; Run queue, Runtime events and Human submissions have durable idempotency tables; claim/submit/resume/cancel/debugger routes and contracts are frozen with `ACTION_WORK` and `GATE_DECISION` disjoint.
- Invocation freezes request hash, request/result payloads, attempts, availability, lease and claimant; `LockedProviderExecutionRequest/Result` and `/internal/v5/invocations` are exported without Catalog access.
- CapabilityRequirement, six-outcome Resolution report, CapabilityGap and GovernanceDecision preserve `POLICY_BLOCKED` as non-fallback and expose schema-only P8 routes.
- Process Capture, complete version-partitioned metrics, governed Reference/Gold Dataset items/reviews/adjudications/export and Promotion/drift contracts/tables/routes exist without capture ingestion or promotion behavior.
- Control and Algorithm databases each have one Alembic head and every V5 tenant table has forced RLS.
- Control, Algorithm, Runtime and capability-worker V5 routes are visible in OpenAPI but return typed `501` only.
- Public and internal V2/V3/V4 run starts return typed `410` and perform no database, queue, compiler or worker call.
- `CapabilitySpec.provider` and the legacy execution-field adapter are absent and tested as rejected input.
- `v5-data-reset` rejects production before side effects, requires an explicit maintenance window, rejects unsupported heads/active Runs, and deletes object keys before rows.
- Generated JSON Schema, OpenAPI and TypeScript pass drift checks.
- Nine Foundation fixtures validate against public contracts; canonical `contracts/foundation/v5-foundation.json` and `contracts/fixtures/v5/foundation-manifest.json` pass hash verification, and no alternate manifest path exists.
- The attestation commit is the single common P2-P5 branch point and already contains every P2-P9 public contract, base table, route schema, generated type and fixture seam.
