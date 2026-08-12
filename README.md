# Agent Auto Factory V2

> **Architecture entry:** [Top-down Human-first Agent Workflow 目标架构](docs/top-down-workflow-architecture.md) 定义项目面向未来的业务目标驱动、Human-first、契约优先与渐进自动化架构。本文 README 与 [V2 architecture](docs/v2-architecture.md) 主要描述当前及历史实现。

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

The default Compose stack is a local development environment. It runs the Vue
console with the Vite development server, source mounts, hot reload, and local
authentication. It is not a production deployment.

For the first start, copy the environment template and run the reproducible
build, migration, seed, and startup sequence:

```bash
cp .env.example .env
make compose-up
docker compose ps
```

For an ordinary restart that preserves PostgreSQL, Redis, and MinIO data and
does not run the seed or V4 reset jobs:

```bash
docker compose up -d --wait
```

Only the Vite frontend source is bind-mounted. Python source is copied into the
shared runtime image, so backend or algorithm changes require `docker compose
build` before restart; `make compose-up` always performs that build first.

The base stack starts without external LLM credentials and supports the UI,
APIs, deterministic planning, and non-Agent features. To execute Agent Stages,
set `LLM_BASE_URL`, `LLM_API_KEY`, and `LLM_MODEL` in `.env`, then start the LLM
profile:

```bash
docker compose --profile llm up -d --wait
```

Endpoints:

```text
Control API       http://127.0.0.1:18106/health
Runtime API       http://127.0.0.1:18002/health
Capability Runtime http://127.0.0.1:18003/internal/health
Web Console       http://127.0.0.1:17700
MinIO Console     http://127.0.0.1:19001
```

Host ports bind to `127.0.0.1` by default because the console uses local-token
authentication. Production static hosting, OIDC/TLS, and a reverse proxy are
outside this Compose setup. See
[operations](docs/operations.md) for one-shot jobs, logs, maintenance migration,
and destructive cleanup.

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

Architecture and operations documents:

- [Top-down Human-first Agent Workflow 目标架构](docs/top-down-workflow-architecture.md) — 首要架构入口与目标规范。
- [V2 architecture](docs/v2-architecture.md) — 当前状态及历史实现说明。
- [Business Stage execution](docs/business-stage-execution.md) — Stage Runtime 子设计。
- [Operations](docs/operations.md) — 本地运行、维护与清理。
