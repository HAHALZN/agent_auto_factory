# LLM Runtime 与镜像一致性实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use `subagent-driven-development` or `executing-plans`. Preserve current Compose and runtime changes unless a test proves they violate this plan.

**Goal:** 让基础栈在无外部模型时正常启动，完整 LLM 栈严格检查配置，并能快速诊断运行容器是否来自当前源码。

**Architecture:** `agent-runtime` 使用 `llm` profile；`/health` 只表示进程存活，`/ready` 表示三项模型配置已在启动时初始化。Python 镜像写入 Git revision，诊断命令同时检查镜像 revision、合同字段和两套数据库 revision。

**Tech Stack:** FastAPI、pytest、Dockerfile OCI labels、Docker Compose profiles、Makefile、Node/Vite。

## Global Constraints

- 不在日志、诊断输出或 health detail 中打印 API key。
- 无 LLM 的默认栈必须 healthy；启用 `llm` profile 且配置缺失时必须明确 unhealthy。
- 不通过 `docker compose up` 假设 Python 源码自动更新。

---

### Task 1: 固定 Agent Runtime readiness 语义

**Files:**
- Modify: `backend/services/agent_runtime/src/agent_runtime_service/main.py`
- Test: `backend/tests/unit/test_agent_runtime_readiness.py`

**Interfaces:**
- Produces: `GET /health -> 200 {status: ok, service: agent-runtime}`。
- Produces: `GET /ready -> 200` 仅当 `LLM_BASE_URL`、`LLM_API_KEY`、`LLM_MODEL` 均非空且全局 runtime 已初始化。

- [ ] 运行 `uv run pytest backend/tests/unit/test_agent_runtime_readiness.py -q`，记录当前基线。
- [ ] 保留 health 与模型配置解耦测试。
- [ ] 保留 ready 缺少单项配置返回 503 的参数化覆盖；detail 只能列变量名，不含变量值。
- [ ] 保留“环境后来补齐但启动时 runtime 为 None”返回 503，防止 readiness 假阳性。
- [ ] 运行 `uv run pytest backend/tests/unit/test_agent_runtime_readiness.py backend/tests/unit/test_agent_runtime_v4.py -q`。

### Task 2: 核对 llm profile 和调用失败语义

**Files:**
- Modify: `docker-compose.yml:285-310`
- Verify: `backend/services/runtime_api/src/runtime_api/v2_runs.py`
- Verify: `backend/services/control_api/src/control_api/agent_runtime.py`
- Modify: `.env.example`

- [ ] 运行 `docker compose config --services`，确认不含 `agent-runtime`。
- [ ] 运行 `docker compose --profile llm config --services` 确认 runtime 已启用，再检查 `docker compose --profile llm config` 输出中的 healthcheck 使用 `/ready`。
- [ ] 确认 runtime-api 不以 `depends_on` 硬依赖 profiled service。
- [ ] 无 profile 时调用 Agent provider 应转换为可诊断上游不可用错误，而不是阻止非 Agent workflow。
- [ ] 缺少任意 LLM 变量启动 `--profile llm --wait`，确认该服务 unhealthy；使用测试配置时确认 ready。

### Task 3: 固定镜像 revision

**Files:**
- Modify: `Dockerfile:1-35`
- Modify: `docker-compose.yml:3-50`
- Modify: `Makefile:27-42`

**Interfaces:**
- Consumes: Docker build arg `BUILD_REVISION`。
- Produces: OCI label `org.opencontainers.image.revision` 和容器环境 `BUILD_REVISION`。

- [ ] 运行 `docker build --target runtime --build-arg BUILD_REVISION=plan-test -t agent-auto-factory:plan-test .`。
- [ ] 运行 `docker image inspect agent-auto-factory:plan-test --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}'`，期望 `plan-test`。
- [ ] 运行该镜像打印 `$BUILD_REVISION`，期望 `plan-test`。
- [ ] 确认 Compose 的 app/algorithm anchors 都传递相同 build arg。
- [ ] 确认 `make compose-up` 使用当前 Git SHA，而非固定 `development`。

### Task 4: 减少 Web 重启时重复安装

**Files:**
- Create: `frontend/console/scripts/docker-dev-entrypoint.sh`
- Modify: `docker-compose.yml:351-368`
- Test: `frontend/console/package-lock.json` 作为 checksum 输入。

**Interfaces:**
- Produces: marker `/web/node_modules/.agent-factory-lock.sha256`。

```sh
#!/bin/sh
set -eu
lock_hash="$(sha256sum package-lock.json | cut -d ' ' -f 1)"
marker="node_modules/.agent-factory-lock.sha256"
if [ ! -f "$marker" ] || [ "$(cat "$marker")" != "$lock_hash" ]; then
  npm ci
  printf '%s\n' "$lock_hash" > "$marker"
fi
exec npm run dev -- --host 0.0.0.0
```

- [ ] 编写脚本测试策略：空 `node_modules` 时运行 `npm ci` 并写入 `sha256sum package-lock.json`；marker 匹配时直接 `exec npm run dev -- --host 0.0.0.0`；lock 变化时重新安装。
- [ ] 脚本使用 `set -eu`，只有 `npm ci` 成功后才写 marker，最后使用 `exec` 保证信号传递。
- [ ] 将 Web command 改为 `sh /web/scripts/docker-dev-entrypoint.sh`，保留 named volume。
- [ ] 在临时目录/volume 分别运行首次、第二次、修改 lock 三种场景，断言只有首次和 lock 变化执行安装。
- [ ] 运行 `docker compose up -d web` 两次，第二次日志不得再次出现完整 `npm ci` 安装。

### Task 5: 完成诊断命令

**Files:**
- Modify: `Makefile:38-42`
- Modify: `docs/operations.md`

- [ ] `compose-diagnose` 打印 control/algorithm 的 `BUILD_REVISION`。
- [ ] 容器内断言 `AgentSessionView.model_fields` 包含 `graph_candidate`，Algorithm 模块包含 `_attach_initial_graph_candidate`。
- [ ] 查询主库和算法库 `alembic_version`，分别要求 `0025_hybrid_stage_v4`、`0008_workflow_graph_v4`。
- [ ] 任一断言失败时 target 非零退出。
- [ ] 文档把“前端最新但后端旧镜像”列为流程图缺失的首要排查项。

## Completion Criteria

- 默认栈无需 LLM；llm profile readiness 不产生假阳性。
- 镜像和容器均可追踪到 build revision。
- Web 第二次启动不重复安装未变化的依赖。
- `make compose-diagnose` 能发现旧合同、旧迁移和旧镜像。
