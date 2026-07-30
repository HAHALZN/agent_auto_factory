# Agent Auto Factory V2

Agent Auto Factory turns an incomplete business goal into an immutable,
executable Workflow Graph. V2 deliberately uses a thin frontend and a thin
control plane; requirement reasoning and topology decisions belong to the
Algorithm Orchestrator.

```text
Vue Console
  -> Control API (auth, tenant, packages, artifacts, release/run trigger)
  -> Algorithm Orchestrator (ledger, clarification, retrieval, risk, planning)
  -> Workflow Graph Draft
  -> Runtime (validation, LangGraph compilation, durable run, pause/resume)
  -> Capability Runtime (function, HTTP, MCP or container package)
```

The active source-of-truth chain is:

```text
RequirementContextRevision
  -> AgentSolution
  -> WorkflowDraft (workflow.graph.v2)
  -> Sandbox result
  -> immutable WorkflowRelease + CapabilityPackage lock
  -> durable WorkflowRun + events/checkpoint
```

The model may extract facts and explain a result. It cannot invent capability
IDs, graph nodes, graph edges, permissions, or safety decisions. The sole graph
authority is `GoalCompiler -> CandidateRetriever -> BeamSearchPlanner ->
GraphValidator` in the Algorithm Orchestrator.

`GoalCompiler` accepts either an ordered business-step list or an explicit
dependency DAG. Search applies workspace/package/permission/data-policy filters
and cumulative budget/latency limits before deterministic ranking. Production
outcomes can adjust only the quality feature, never the safety filters.

## Repository layout

```text
frontend/console/                 thin Vue projection and confirmation UI
backend/services/control_api/     authentication, tenant data and triggers
algorithm/services/algorithm_api/ requirement dialogue and planning API
algorithm/core/                   ledger, retrieval, risk and GraphPlanner
algorithm/workflow_core/          runtime-neutral Graph IR validation/compiler
backend/services/runtime_api/     durable workflow execution and pause/resume
backend/services/capability_worker/ version-locked Capability Package runtime
contracts/                        V2 schemas and active OpenAPI documents
```

## Start locally

```bash
cp .env.example .env
docker compose up -d --build
docker compose ps
```

Endpoints:

```text
Control API       http://127.0.0.1:18106/health
Runtime API       http://127.0.0.1:18002/health
Capability Runtime http://127.0.0.1:18003/internal/health
Web Console       http://127.0.0.1:17700
MinIO Console     http://127.0.0.1:19001
```

## Verify

```bash
uv sync --all-packages --all-extras
uv run ruff check .
uv run mypy
uv run pytest
uv run python -m backend.scripts.export_contracts --check

cd frontend/console
npm test -- --run
npm run build
```

See [V2 architecture](docs/v2-architecture.md) and
[operations](docs/operations.md).
