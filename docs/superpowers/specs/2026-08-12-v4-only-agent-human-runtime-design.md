# V4-only Agent/Human Runtime Design

## Goal

Retire the legacy capability-composition model. Workflow topology is determined
only by the V4 Stage-first compiler from explicitly captured `goal.steps`.
Business stages execute through an Agent provider when available and otherwise
become auditable human tasks.

## Scope

- Remove capability catalog planning, candidate retrieval, beam search, and
  capability-derived preview/clarification behavior from the agent-creation
  path.
- Remove Capability Package persistence/synchronization APIs, builtin capability
  seed data, and the capability-worker service from the local stack.
- Remove direct capability-provider execution. Runtime resolution retains Agent
  and human-provider paths only.
- Treat locally persisted legacy capability workflows as unsupported. Development
  data may be cleared during migration.

## Planning Flow

1. Extract only explicit business facts, including ordered `goal.steps`.
2. Build the read-only preview from those business steps.
3. Ask only for missing user-owned facts such as `output.fields` and explicitly
   declared initial inputs. Never ask for generated intermediate outputs.
4. On confirmation, compile a V4 `WorkflowGraphV4` from the business steps.
5. Persist the confirmed initial graph revision and workflow draft atomically.

The topology compiler does not inspect capability packages, capability schemas,
or semantic catalog results.

## Runtime Flow

1. A `BUSINESS_STAGE` attempts a constrained Agent provider when the `llm`
   profile is configured and the provider satisfies stage policy.
2. If no eligible Agent provider exists, or Agent execution exhausts eligible
   attempts, the runtime dispatches an external human task.
3. The human task records input, output contract, provider-resolution evidence,
   and completion result before the run resumes.

No direct packaged capability provider is available after this change.

## Service And Contract Changes

- Remove `capability-worker` from Compose, health dependencies, public ports,
  local documentation, and development startup.
- Retire capability catalog and package routes, schema exports, frontend views,
  seed routines, and catalog projection code that are used only by legacy
  planning/execution.
- Add a migration that clears local legacy package/projection data and explicitly
  rejects execution of non-V4 legacy workflows.

## Verification

- A paper-analysis request with three explicit steps shows exactly those three
  preview stages while `output.fields` is pending.
- Confirmation creates a V4 graph containing those three business stages.
- Default Compose has no capability-worker or capability catalog seed.
- With no LLM Agent provider, a run creates a human task instead of requesting a
  capability-produced intermediate value or failing silently.
- With a configured Agent provider, stage invocation and failure fallback are
  covered by unit/integration tests.
