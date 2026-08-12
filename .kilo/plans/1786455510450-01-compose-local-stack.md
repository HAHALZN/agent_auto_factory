# Compose 本地栈实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use `subagent-driven-development` or `executing-plans`. Track every checkbox and preserve unrelated working-tree changes.

**Goal:** 让全新本地环境通过可重复命令启动基础栈，同时把 seed、reset 和 LLM 服务移出默认启动路径。

**Architecture:** PostgreSQL、Redis、MinIO 先通过 healthcheck，随后执行角色初始化和两套 Alembic migration，再启动 worker/API/compiler/web。一次性任务用 Compose profiles 和 `service_completed_successfully` 编排，默认端口只绑定回环地址。

**Tech Stack:** Docker Compose v2、Dockerfile multi-stage、PostgreSQL 16、Redis 7.4、MinIO、Python 3.11、Node 22/Vite。

## Global Constraints

- 不执行 `docker compose down -v`，除非用户明确选择清空本地数据。
- 不把 `.env` 或密钥复制进镜像/build context。
- 默认 `docker compose up` 不包含 `seed`、`v4-data-reset`、`agent-runtime`。
- Python 源码不做 bind mount；源码变化后必须重新 build。

---

### Task 1: 固定默认服务图

**Files:**
- Modify: `docker-compose.yml:1-377`
- Verify: `infra/postgres/init/001-service-roles.sh`

**Interfaces:**
- Produces: 默认服务集合 `postgres redis minio database-init migrate algorithm-migrate algorithm-api control-api runtime-api capability-worker agent-compiler web`。
- Produces: `seed@tools`、`v4-data-reset@maintenance`、`agent-runtime@llm`。

- [ ] 运行 `docker compose config --quiet`，确认当前 YAML/变量插值无错误。
- [ ] 运行 `docker compose config --services`，记录实际默认服务；若出现 profile 服务，先修正再继续。
- [ ] 核对 `database-init -> postgres:healthy`，两套 migrate 均只依赖 `database-init:completed_successfully`。
- [ ] 核对每个长期服务只等待真实依赖：runtime 等 worker，control 等 algorithm/runtime，web 等 control。
- [ ] 为 HTTP 服务保留 `interval: 5s`、`timeout: 3s`、`start_period: 30s`；Web 保留 `start_period: 120s`。
- [ ] 再运行 `docker compose --profile tools --profile maintenance --profile llm config --services`，确认三个 profile 服务均可被显式发现。

### Task 2: 验证环境变量和网络暴露

**Files:**
- Modify: `.env.example`
- Modify: `.dockerignore`
- Modify: `docker-compose.yml:13-77,79-125,351-372`

**Interfaces:**
- Consumes: `HOST_BIND_ADDRESS`、`WEB_BIND_ADDRESS`、`PUBLIC_HOST_IP`。
- Produces: Control `18106`、Runtime `18002`、Capability `18003`、MinIO `19000/19001`、Web `17700` 的回环绑定。

- [ ] 对照 Compose 插值清单核对 `.env.example`，必须包含三类数据库密码、算法数据库密码、MinIO、LLM、embedding、service JWT 和 bind address。
- [ ] 确认 `.dockerignore` 排除 `.env`、`.env.*`，只通过否定规则放行 `.env.example`。
- [ ] 运行 `docker compose config` 并检查所有宿主端口前缀为 `127.0.0.1`，除非用户显式覆盖。
- [ ] 检查运行服务的 `DATABASE_URL` 被清空，业务服务只能使用各自最小权限 URL。
- [ ] 运行 `git diff --check -- .env.example .dockerignore docker-compose.yml`。

### Task 3: 固化启动和停止命令

**Files:**
- Modify: `Makefile:1-45`
- Modify: `README.md`
- Modify: `docs/operations.md`

**Interfaces:**
- Produces: `make compose-up` = build revision → build → seed → `up -d --wait`。
- Produces: `make compose-down` 保留 volumes；`make compose-destroy-volumes` 显式销毁 volumes。

- [ ] 核对 `.PHONY` 包含 `seed compose-up compose-down compose-destroy-volumes compose-diagnose`。
- [ ] 保持 `compose-up` 顺序：以 `git rev-parse --short=12 HEAD` 设置 `BUILD_REVISION`、完成 build、运行 `docker compose run --rm seed`、最后 `docker compose up -d --wait`。
- [ ] 文档分别给出首次初始化、普通重启、完整 LLM 栈、停止、清空和日志命令。
- [ ] 文档注明一次性容器 `Exited (0)` 正常，Python 源码变更后普通 `up` 不会重建镜像。
- [ ] 运行 `make -n compose-up compose-down compose-destroy-volumes`，确认命令顺序且无隐式 `down -v`。

### Task 4: 在隔离 project 中验收

**Files:**
- No source changes expected.

- [ ] 设置独立 project name 执行 `docker compose -p agent-auto-factory-plan config --quiet`。
- [ ] 执行 `docker compose -p agent-auto-factory-plan build`，确认共享 Python runtime 构建成功。
- [ ] 执行 `docker compose -p agent-auto-factory-plan run --rm seed`，确认 init、两套 migration、seed 均为 0。
- [ ] 执行 `docker compose -p agent-auto-factory-plan up -d --wait`，确认默认长期服务 healthy/running。
- [ ] 再次执行 `up -d --wait`，确认没有运行 seed/reset，已有 sentinel 数据保持不变。
- [ ] 执行 `docker compose -p agent-auto-factory-plan down`，确认 named volumes 仍存在；验收结束后仅在确认隔离 project 后执行 `down -v`。

## Completion Criteria

- 默认服务列表不含三个 profile 服务。
- 全新隔离环境可 build、seed、up、重复 up、down。
- `.env` 不进入 build context，默认端口只监听回环地址。
- README、operations 和 Makefile 命令一致。
