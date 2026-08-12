# 端到端验收实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` after subplans 01-06 are complete. This plan validates integration and permits only minimal fixes tied to a failing acceptance criterion.

**Goal:** 在全新隔离环境中证明 Compose、V4 数据、论文需求规划、默认规划面板和真实阶段进度能够协同工作。

**Architecture:** 先运行静态/单元门禁，再建立独立 Compose project，最后使用真实浏览器完成创建与确认流程。失败场景单独验证，不通过修改测试放宽行为。

**Tech Stack:** Ruff、mypy、pytest、contract exporter、Vue typecheck/Vitest/build、Docker Compose、Playwright。

## Global Constraints

- 不使用用户当前 `agent-auto-factory` project 做破坏性验收。
- 验收 project name 固定为 `agent-auto-factory-acceptance`，避免端口和 volume 混淆。
- 不跳过 failing test、healthcheck 或 contract drift。
- 验收修复必须回到对应子计划的源测试，不在 E2E 中添加特殊分支。

---

### Task 1: 合同生成门禁

**Files:**
- Modify if missing: `frontend/console/package.json`
- Generate: `frontend/console/src/generated/control-api.ts`
- Verify: `backend/scripts/export_contracts.py`
- Verify: `contracts/openapi/*.json`
- Verify: `contracts/schemas/*.json`

- [ ] 运行 `uv run python -m backend.scripts.export_contracts --check`；若 drift，先运行 exporter 并审查只包含预期合同变化。
- [ ] 确认 `package.json` 定义 `generate:api`：`openapi-typescript ../../contracts/openapi/control-api.json -o src/generated/control-api.ts`。
- [ ] 运行 `npm run generate:api`，确认目标目录存在且生成文件可被 Git/CI 检查。
- [ ] 复制生成文件到 `/tmp/kilo/control-api.ts.first`，再次运行 `npm run generate:api`，再用 `cmp -s /tmp/kilo/control-api.ts.first src/generated/control-api.ts` 证明生成确定性。
- [ ] 运行 `uv run pytest contracts/tests -q`。

### Task 2: 静态和单元门禁

**Files:**
- No planned source changes.

- [ ] 运行 `uv lock --check`。
- [ ] 运行 `uv run ruff check contracts backend algorithm tests`。
- [ ] 运行 `uv run mypy`。
- [ ] 运行 `uv run pytest -m "not integration and not e2e"`。
- [ ] 在 `frontend/console` 运行 `npm run typecheck`。
- [ ] 运行 `npm run test`。
- [ ] 运行 `npm run build`。
- [ ] 任一命令失败时记录首个根因，回到负责该文件的子计划修复并重跑该任务全部命令。

### Task 3: 创建隔离 Compose 环境

**Files:**
- No planned source changes.

**Environment:**
- `COMPOSE_PROJECT_NAME=agent-auto-factory-acceptance`
- 使用不冲突的 `WEB_PORT`；其他宿主端口冲突时通过 acceptance 专用 env override 指定，不修改默认端口。

- [ ] 运行 `docker compose -p agent-auto-factory-acceptance config --quiet`。
- [ ] 运行 `docker compose -p agent-auto-factory-acceptance down -v`，只清理同名隔离 project。
- [ ] 使用当前 Git SHA 运行 build，记录 Python image revision 和构建耗时。
- [ ] 运行 `docker compose -p agent-auto-factory-acceptance run --rm seed`。
- [ ] 运行 `docker compose -p agent-auto-factory-acceptance up -d --wait`。
- [ ] 运行 `docker compose -p agent-auto-factory-acceptance ps -a`，长期服务应 healthy/running，一次性服务应 `Exited (0)`。
- [ ] 查询两套 `alembic_version`，断言 heads 为 `0025_hybrid_stage_v4`、`0008_workflow_graph_v4`。
- [ ] 容器内断言 `AgentSessionView.graph_candidate` 和 `_attach_initial_graph_candidate` 存在。

### Task 4: 基础访问和重启验收

- [ ] 请求 Web 根地址、Control `/ready`、Runtime `/ready`、Capability `/internal/ready`、MinIO ready，全部成功。
- [ ] 使用 local-token 登录，确认 cookie 后可访问创建页面。
- [ ] 写入 PostgreSQL sentinel 和 MinIO sentinel object。
- [ ] 再次执行 `up -d --wait`，确认 seed/reset 未运行，两个 sentinel 保留。
- [ ] 重启 Web，日志确认 package-lock 未变化时跳过完整 `npm ci`。
- [ ] 运行 `make compose-diagnose` 的等价 acceptance project 命令，确认 image/contract/migration 一致。

### Task 5: 论文分析成功路径

**Files:**
- Test/Modify only if acceptance is missing: `frontend/console/tests/e2e/workflow.spec.ts`

- [ ] 桌面浏览器进入页面，断言右侧规划空态默认可见。
- [ ] 输入原句“你好，我想创建一个论文分析的流程，包括论文爬取，论文理解，论文存储”。
- [ ] 点击发送后、completed 前断言欢迎标题消失、用户 bubble 立即出现、真实 stage label 可见。
- [ ] 观察 status 顺序不倒退：routing → catalog → intent → requirement → graph → persistence。
- [ ] completed 后断言父流程预览按顺序显示论文爬取、论文理解、论文存储。
- [ ] 系统询问最终输出字段时提交明确字段，例如 `title, authors, abstract, analysis, storage_uri`。
- [ ] 点击确认方案，断言一次请求后 session confirmed、candidate 清空、正式 Graph Workspace 出现三阶段图。
- [ ] 刷新页面/会话后状态保持一致，不重复创建 patch 或 feedback。

### Task 6: 失败和恢复矩阵

- [ ] 模拟 Algorithm 在 requirement stage 返回 error：页面保持 builder、显示错误和可重试输入、无 session 半成品。
- [ ] 在 graph stage 中断浏览器请求：Control/Algorithm 任务取消，数据库无未提交 session/patch。
- [ ] 在数据库提交后丢弃 completed 帧，再用相同 client session/message ID 重试：返回原 session，不新增记录。
- [ ] 模拟 graph confirm 冲突：solution、candidate、draft、feedback 全部保持确认前状态。
- [ ] 无 LLM profile 运行非 Agent 路径应成功；Agent provider 路径应给出明确上游不可用。
- [ ] 缺 LLM 配置启用 profile 时 agent-runtime `/health=200`、`/ready=503`。

### Task 7: 响应式和可访问性

- [ ] 390px viewport 初始 planning drawer 关闭且无水平滚动。
- [ ] 打开抽屉，断言 role/dialog、aria-modal、关闭按钮和遮罩存在。
- [ ] Escape 关闭后焦点回到打开按钮。
- [ ] 对话进行中打开抽屉，activity label 与左侧 stage 同步。
- [ ] completed 和 confirmed 后抽屉内容分别切换为父流程预览和正式图。

### Task 8: 最终证据和清理

- [ ] 保存各门禁命令退出码、Compose `ps -a`、migration heads、关键 E2E 截图和失败矩阵结果到执行会话总结，不新增仓库报告文件。
- [ ] 运行 `git diff --check`。
- [ ] 运行 `git status --short`，确认没有测试生成的临时文件或 secrets。
- [ ] 执行 `docker compose -p agent-auto-factory-acceptance down -v` 清理隔离环境。
- [ ] 不停止或修改用户原有 Compose project。

## Completion Criteria

- 所有静态、单元、合同、构建和 E2E 门禁通过。
- 全新 Compose 环境和第二次启动均符合数据安全要求。
- 论文需求从首帧进度到正式三阶段图完整通过。
- 错误、断连、幂等恢复、无 LLM 和窄屏路径均有验证证据。
