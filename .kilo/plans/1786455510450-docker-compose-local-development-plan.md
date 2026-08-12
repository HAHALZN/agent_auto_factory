# Docker Compose 与 Agent 创建体验实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use `subagent-driven-development` (recommended) or `executing-plans` to implement this plan task-by-task. Steps use checkboxes for tracking.

**Goal:** 建立可重复、安全的本地 Compose 环境，并修复 Agent 首次对话、流程预览、确认和真实阶段进度链路。

**Architecture:** Python 服务使用共享构建镜像，基础设施和一次性任务由 Compose health/condition/profile 编排。创建对话采用前端乐观 turn、Control API 鉴权与统一事件排序、Algorithm API 真实阶段回调、单事务 session 提交，最终以 `session.completed` 替换乐观状态。

**Tech Stack:** Docker Compose、Python 3.11、FastAPI、httpx、PostgreSQL/Alembic、Redis、MinIO、Vue 3、Pinia、Vite、Vitest、Playwright。

## Global Constraints

- 不覆盖或回退工作区中并发存在的未提交修改。
- 默认启动不得执行 seed 或任何数据 reset；破坏性操作必须显式 profile/命令触发。
- 正式 Workflow Draft 只在用户确认方案后显示；进度事件不得伪造成业务完成、图节点或 token stream。
- SSE 业务成功只能由 `session.completed` 表示，HTTP 200 仅代表流连接建立。
- 实施遵循 TDD：先增加可暂停流的失败测试，再做最小修复，最后运行相关回归和完整检查。

---

## 详细子计划

本文件保留总体目标、约束和验收摘要。实施时按下表进入对应子计划，不要直接把本文件的 10 个摘要步骤当作单次修改批次。

| 顺序 | 子计划 | 依赖 | 可并行性 |
|---|---|---|---|
| 1 | [Compose 本地栈](./1786455510450-01-compose-local-stack.md) | 无 | 可与 2、4、5 并行审阅 |
| 2 | [V4 数据安全](./1786455510450-02-v4-data-safety.md) | Compose 的 maintenance profile 约定 | 可与 1 同步开发，集成时后合并 |
| 3 | [LLM Runtime 与镜像一致性](./1786455510450-03-llm-runtime-image-coherence.md) | 1 | 可与 4、5 并行 |
| 4 | [需求提取与图确认](./1786455510450-04-requirement-graph-confirmation.md) | V4 合同和迁移源码已存在 | 可与 1、5 并行 |
| 5 | [默认规划面板](./1786455510450-05-planning-panel-responsive.md) | 无 | 可与 1、4 并行 |
| 6 | [真实阶段进度流](./1786455510450-06-real-progress-stream.md) | 4 的 session/确认合同稳定 | 合同任务先完成，前后端可再并行 |
| 7 | [端到端验收](./1786455510450-07-end-to-end-acceptance.md) | 1-6 | 最后执行 |

执行门禁：

1. 子计划 1、2 完成后建立安全且可重复的基础环境。
2. 子计划 4 稳定 `AgentSessionView`、`graph_candidate` 和原子确认语义。
3. 子计划 6 再扩展 SSE 进度合同，避免并发修改同一 V2 contract。
4. 子计划 7 只做跨组件验收和必要的小型修复，不重新设计前述接口。

## 文件边界

- Compose/runtime：`docker-compose.yml`、`Dockerfile`、`.dockerignore`、`.env.example`、`Makefile`。
- 数据维护：`backend/scripts/reset_hybrid_v4_data.py` 及新增 `backend/tests/unit/test_reset_hybrid_v4_data.py`。
- 进度合同：`contracts/python/agent_contracts/src/agent_contracts/v2.py`、`contracts/python/agent_contracts/src/agent_contracts/__init__.py`、`contracts/tests/test_v2_contracts.py`、导出的 OpenAPI/前端类型。
- Algorithm 进度源：`algorithm/core/src/algorithm_core/v2_orchestrator.py`、`algorithm/services/algorithm_api/src/algorithm_api/main.py`、`algorithm/tests/test_v2_orchestrator.py`、`algorithm/tests/test_agent_design_api.py`。
- Control 流代理：`backend/services/control_api/src/control_api/main.py` 及新增 `backend/tests/unit/test_agent_session_stream.py`。
- 前端首轮状态：`frontend/console/src/stores/agent-creation.ts`、`frontend/console/src/types.ts`、`frontend/console/src/pages/AgentCreationPage.vue`、`frontend/console/src/components/conversation/ChatWorkspace.vue`、`frontend/console/src/components/workflow/AgentDesignPanel.vue`。
- 前端验证：`frontend/console/tests/agent-creation-store.test.ts`、`frontend/console/tests/agent-creation-page.test.ts`、`frontend/console/tests/api.test.ts`、`frontend/console/tests/e2e/workflow.spec.ts`。
- 操作文档：`README.md`、`docs/operations.md`。

`AgentSessionProgressStage`、`AgentSessionStatusData` 和 `AgentSessionErrorData` 由 `agent_contracts.v2` 定义并导出。Algorithm progress callback 只产生机器可读 stage；Control 将自身阶段与 Algorithm 阶段映射为统一 `AgentSessionStatusData`，分配浏览器可见 sequence 和 label。

## 目标与决策

- 面向本地开发，保留 Vue/Vite 热更新、源码挂载和 local auth，不把当前 Compose 当作生产部署方案。
- 默认启动不得删除已有数据库或对象存储数据；V4 reset 只允许显式维护操作。
- 默认栈在未配置外部 LLM 时仍可启动，用于 UI、API、确定性规划和非 Agent 能力调试；完整 Agent Stage 执行通过 `llm` profile 启用。
- PostgreSQL、Redis、MinIO 使用 named volumes；Python 服务继续共享当前多阶段 `Dockerfile` 产出的非 root runtime 镜像。
- 不改服务模块名和入口：`control_api`、`runtime_api`、`capability_worker`、`agent_compiler`、`algorithm_api`、`agent_runtime_service`。
- 当前本地数据允许清空；首次切换到本计划时删除旧 volumes，避免当前运行中的主库 `0022`、算法库 `0007` 与 V4 源码混用。
- 产品交互保持“需求澄清/父流程预览 → 用户确认 → 正式流程图”，但用户明确给出的业务步骤必须立即出现在预览中，确认操作必须可靠生成正式 `draft`。
- 桌面端进入创建页即常驻右侧规划区：无会话时显示引导空态，提问后显示父流程预览，确认后在原位切换正式图；`780px` 以下默认收起为可打开的全屏规划抽屉。
- 首次提交必须立即离开 welcome 状态并展示用户输入；创建流程采用真实阶段进度流，不使用完整结果切成短字符串的伪 token streaming。

## 修改步骤

1. [ ] **整理 `docker-compose.yml` 的默认服务图。**
   - 保留 `postgres`、`redis`、`minio` 及其 healthcheck。
   - 让 `database-init` 只依赖 PostgreSQL healthy；`migrate` 和 `algorithm-migrate` 直接依赖 `database-init` 成功，不再依赖 `v4-data-reset`。
   - 按服务真实依赖显式声明 `depends_on`，不要依赖 YAML anchor 对映射做深度合并：API/worker 分别等待对应迁移、Redis、MinIO 或下游 HTTP 服务 healthy。
   - `runtime-api` 增加 `capability-worker` healthy 依赖；`control-api` 继续等待 `algorithm-api` 与 `runtime-api` ready；`web` 最后等待 `control-api` ready。
   - 为首次 `npm ci` 和 Python API 启动设置合理 `start_period`，避免初始化期间被误判 unhealthy。

2. [ ] **把一次性或危险任务移出默认启动。**
   - 给 `seed` 添加 `tools` profile，只通过 `docker compose run --rm seed` 或 Makefile 初始化命令显式执行，避免每次 `up` 重写开发数据。
   - 给 `v4-data-reset` 添加 `maintenance` profile，删除 `MAINTENANCE_WINDOW` 的默认值；只有调用方明确传入 `MAINTENANCE_WINDOW=1` 时才可运行。
   - 本地数据不需要保留时，文档统一使用 `docker compose down -v` 后重建；需要保留旧 V3 数据时，要求先停应用、备份 PostgreSQL 与 MinIO，再执行 maintenance profile、两套迁移和 seed。

3. [ ] **使 V4 reset 失败时保持安全。**
   - 修改 `backend/scripts/reset_hybrid_v4_data.py`，只接受三种明确状态：两个全新数据库时跳过 reset；两个都在当前 head 时 no-op；主库 `0024_business_stage_human_tasks` 且算法库 `0007_asset_governance_projections` 时允许显式 reset。
   - 对混合新旧库、未知 revision、未来 revision 和多 head 一律在连接对象存储或删除数据前失败。
   - 保留 `APP_ENV=production` 禁止执行和 `MAINTENANCE_WINDOW=1` 双重保护；错误信息打印检测到的两个 revision，便于恢复。
   - 增加 reset 单元测试，覆盖新库、当前 head、唯一允许的旧版本组合、混合版本、未来版本、缺少维护确认及对象删除失败不删数据库行。

4. [ ] **区分基础启动与 LLM 完整执行。**
   - 将 `agent-runtime` 放入 `llm` profile，避免空 `LLM_BASE_URL`、`LLM_API_KEY`、`LLM_MODEL` 时默认栈显示“可执行 Agent”但实际返回 503。
   - 在 `backend/services/agent_runtime/src/agent_runtime_service/main.py` 保留 `/health` 作为进程存活检查，新增 `/ready` 校验三项 LLM 配置并在缺失时返回 503；Compose healthcheck 改用 `/ready`。
   - `runtime-api` 不硬依赖 profiled service；调用 Agent provider 时仍通过 `AGENT_RUNTIME_BASE_URL` 访问，未启用 profile 的失败应保留为明确的上游不可用错误。
   - 文档给出两条启动路径：无 LLM 的基础本地栈，以及填写 LLM 配置后使用 `--profile llm` 的完整执行栈。

5. [ ] **对齐环境变量与构建上下文。**
   - 更新 `.env.example`，增加 Compose 真正插值的 `CONTROL_DB_PASSWORD`、`RUNTIME_DB_PASSWORD`、`WORKER_DB_PASSWORD`、`AGENT_RUNTIME_BASE_URL`、`RUNTIME_SERVICE_AUDIENCE`、`AGENT_LIFECYCLE_ENABLED`、完整 embedding 配置和 `BUSINESS_SERVICE_JWT_PRIVATE_KEY`。
   - 删除或明确标注会被 Compose 覆盖、当前代码未消费的 URL/`ARTIFACT_S3_*` 变量，避免用户修改后误以为生效。
   - 默认 `WEB_BIND_ADDRESS=127.0.0.1`，继续只向宿主回环地址暴露 Web、Control、Runtime、Capability 和 MinIO；不得把当前 local-token 前端默认暴露到 `0.0.0.0`。
   - 在 `.dockerignore` 排除 `.env` 和 `.env.*`，只放行 `.env.example`，防止密钥进入 build context。

6. [ ] **固化可重复的开发命令和文档。**
   - 调整 `Makefile`：`compose-up` 先 build，再显式运行 seed，最后 `up -d --wait`；保留独立 `seed`、`compose-down`，增加清空 named volumes 的显式目标且名称体现破坏性。
   - 更新 `README.md` 和 `docs/operations.md`，记录首次启动、普通重启、启用 `llm` profile、查看一次性容器状态、日志排查、旧数据维护迁移和完全清理命令。
   - 说明前端 `web` 是 Vite 开发服务器；生产静态构建、OIDC/TLS 和反向代理不在本计划范围内。

7. [ ] **阻止旧后端镜像与热更新前端混用。**
   - 首次启动入口必须先执行 `docker compose build`，普通 `docker compose up` 只用于源码和镜像均未变化的重启；文档明确 Python 源码没有 bind mount，修改后必须重新 build。
   - 在镜像中写入构建 revision（OCI label 或只读环境变量），并在诊断命令中同时打印运行镜像 revision、主库 Alembic revision、算法库 Alembic revision，快速识别前后端版本漂移。
   - Compose 验证增加容器内合同探针：`AgentSessionView` 必须含 `graph_candidate`，Algorithm API 必须含 `_attach_initial_graph_candidate`，两套 Alembic 必须分别到 `0025_hybrid_stage_v4` 和 `0008_workflow_graph_v4`。
   - 当前一次性恢复使用 `make compose-destroy-volumes && make compose-up`；不得对当前 `0022 + 0007` 数据直接运行只接受 `0024 + 0007` 的 V4 reset。

8. [ ] **修复“明确步骤未进入流程”和确认后无正式图的链路。**
   - 在结构化需求提取提示中明确：用户列出的流程阶段写入 `goal.steps`，例如“包括论文爬取，论文理解，论文存储”应形成三个有序步骤；不得把步骤误当成能力 ID 或技术图节点。
   - 增强 `DeterministicRequirementExtractor` 的保守降级：只解析用户显式使用“包括/包含/步骤为”等列举语法给出的步骤，不推测未提及步骤；为上述原句添加固定回归测试。
   - 保留 `output.fields` 澄清，因为“论文存储”没有明确最终交付字段；澄清前右侧应显示三个步骤的只读 `AgentDesignPanel` 预览，而不是空态。
   - 将首次方案确认收敛为一个后端事务：校验 solution/revision，确认当前 V4 graph patch，调用现有 `confirm_solution` 生成 V4 `WorkflowDraft`，清除 `graph_candidate`，保存 session 和 planning feedback。任一步失败都不留下“patch 已确认但 session 仍是 DRAFT”的半完成状态。
   - 前端 `confirmPlan` 对首次方案只调用这个统一确认命令并直接采用返回的 `AgentSessionView`；不要先单独确认 patch 再 `refreshSession`。独立 graph-patch confirm 仅保留给正式流程建立后的图编辑场景。
   - 保持 `AgentCreationPage` 的现有门槛：`solution.status === 'CONFIRMED' && draft` 后切换到 `GraphWorkspace`；增加 store/API 集成测试，证明确认前显示三步预览、确认后显示三节点正式图。

9. [ ] **让右侧流程规划在桌面创建页默认可见。**
   - 将 `AgentCreationPage` 的规划区默认状态设为打开；桌面布局不再要求 `mode === 'builder'` 或已有 `session` 才进入左右分栏。
   - 让 `AgentDesignPanel` 接受空 session，并复用现有“正在提炼业务目标/正在形成业务流程”文案与阶段条作为欢迎页空态；不要制造 mock 节点或假进度。
   - 保持单一规划容器：无 session 或未确认时渲染 `AgentDesignPanel`，仅在 `solution.status === 'CONFIRMED' && draft` 时切换插槽中的 `GraphWorkspace`，避免并列两套流程视图。
   - 在欢迎态和 builder 态都提供展开/收起入口；“新建会话”清空业务状态但桌面端仍保持规划区默认打开。
   - 复用当前 `780px` 响应式断点：窄屏初始化为关闭，对话占满可用宽度；点击入口后以带遮罩的全屏/近全屏抽屉显示规划区，支持显式关闭、点击遮罩和 `Escape`，关闭后焦点回到打开按钮。
   - 监听断点变化：进入窄屏时关闭抽屉，回到桌面时恢复默认常驻；不得沿用当前两栏最小宽度导致横向滚动。

10. [ ] **修复首次消息被 welcome 模板隐藏和伪流式响应。**
   - 当前根因是 `AgentCreationPage.mode` 只依赖 `session`，而 store 只在最后一个 `session.completed` 事件中设置 session；首次请求期间的 `pendingUserMessage`、`streamingStage`、`streamingReply` 和 `error` 全部位于未挂载的 builder 模板。新增 store computed `conversationActive = Boolean(session || pendingUserMessage || retryEnvelope)` 并由页面据此选择 builder，确保 `sendMessage` 同步设置 pending 状态后立即切换。
   - 首次请求进行中立即显示乐观 user bubble、停止按钮和当前阶段；完成时用服务端 messages 替换乐观消息且不得短暂重复，失败/中止时保持 retry envelope、恢复可编辑输入并在 builder 页面显示错误。
   - 让右侧空态接收当前 activity label，在尚无 session 时同步显示“同步能力目录/识别请求/提取需求/规划流程/保存会话”，但不创建假节点、百分比或假完成状态。
   - 定义稳定的浏览器 `session.status` 数据合同：Control 分配严格递增的 `sequence`，事件包含机器可读 `stage` 和本地化 `label`。Control 自己发出 `routing`、`catalog_sync`；Algorithm 只在其真实边界发出 `intent_classification`、`requirement_extraction`、`graph_planning`、`session_persistence`。进度事件只描述已进入的真实边界，不持久化为业务 session event。
   - 为 orchestrator 注入 `ProgressCallback = Callable[[AgentSessionProgressStage], Awaitable[None]]`，由 Algorithm 内部流式路由通过 `asyncio.Queue` 发送阶段与最终 session。Control 使用 httpx streaming 连接逐帧读取 Algorithm 事件，为自身和下游事件统一重新编号后转发；不得在等待完整 `_algorithm_request` 时伪造内部阶段。
   - 保持 session 原子落库：任何结构化模型、规划或持久化失败均回滚；客户端断开时取消下游任务和模型请求。若 session 已提交但 `session.completed` 丢失，使用现有 `client_session_id`/`message_id` 幂等查询在重试时返回已完成 session。
   - 删除本创建链路中 `_assistant_chunks(..., size=24)` 生成的伪 `assistant.delta`；最终 assistant 文本随 `session.completed` 一次落地。`assistant.delta` 仅在未来接入真实模型 token stream 的对话类型中使用，本计划不实现逐 token 回复。
   - Control 和 Algorithm 的流式异常必须记录 request id、失败 stage 和原始异常；对浏览器发送脱敏的 `session.error {stage, detail, retryable}`。不能再由通用 `except Exception` 静默吞掉根因，也不能让 SSE 的 HTTP 200 被误判为业务成功。

## 验证与验收

1. 静态检查：
   - `docker compose config --quiet`
   - `docker compose --profile tools --profile maintenance --profile llm config --services`
   - `uv lock --check`
   - `uv run ruff check contracts backend algorithm tests`
   - `uv run mypy`
   - `uv run pytest -m "not integration and not e2e"`

2. 使用独立 Compose project/volumes 验证全新环境：
   - 构建镜像并执行 `docker compose run --rm seed`，确认 `database-init`、两套 migration 和 seed 均以 0 退出。
   - `docker compose up -d --wait` 后确认 `postgres`、`redis`、`minio`、四个默认 HTTP 服务、compiler 和 `web` healthy/running。
   - 校验 `http://127.0.0.1:17700/`、`/control/ready`、Control/Runtime/Capability ready 路由及 local-token 登录。
   - 第二次 `up` 不应运行 seed 或 V4 reset，也不得改变已写入的 sentinel 数据。
   - 容器内确认当前合同和代码入口存在，并查询两套 `alembic_version` 为 `0025_hybrid_stage_v4` 与 `0008_workflow_graph_v4`；不得再出现运行镜像停留在旧代码、前端却热更新到新合同的状态。

3. 验证 LLM profile：
   - 缺少任一 LLM 必填变量时，`agent-runtime` `/health` 为 200、`/ready` 为 503，`--profile llm ... --wait` 明确失败。
   - 配置有效 LLM 后，`/ready` 为 200，并完成一次 Agent Stage 请求；基础 profile 未启用时，同一路径返回可诊断的上游不可用错误，而不是阻止其余栈启动。

4. 验证破坏性路径：
   - 默认 `up` 的服务列表不包含 `seed` 和 `v4-data-reset`。
   - 未设置 `MAINTENANCE_WINDOW=1`、未知/未来 revision 或混合数据库状态时，reset 必须非零退出且 PostgreSQL sentinel 与 MinIO 对象保持不变。
   - 仅对 `0024 + 0007` 的已备份测试数据执行 reset，随后两套 Alembic 均到 head；当前 head 再次执行为 no-op。

5. 验证论文分析需求端到端路径：
   - 使用原句“你好，我想创建一个论文分析的流程，包括论文爬取，论文理解，论文存储”创建会话。
   - 断言需求事实包含有序 `goal.steps=[论文爬取, 论文理解, 论文存储]`，右侧父流程预览显示三个步骤，并继续清晰询问最终交付字段。
   - 回答输出字段后确认方案，断言 session 为已确认状态、`draft.graph` 为 V4、正式 Graph Workspace 出现三个业务阶段，且不存在待确认的初始 graph patch。
   - 模拟图确认或 draft 生成失败，断言事务回滚、页面保留可重试状态，并显示真实错误而不是只有 SSE HTTP 200。

6. 验证默认规划区与响应式行为：
   - 桌面首次进入且 `session=null` 时，右侧规划空态和四阶段条可见，左侧欢迎输入仍可正常聚焦和提交。
   - 创建会话后不改变分栏开关，只在右侧原位更新目标、步骤和待确认信息；确认后同一区域切换为正式图。
   - 桌面手动收起和重新展开正常；新建会话后恢复规划空态，不残留上一会话节点。
   - 模拟 `780px` 以下 viewport，断言初始无横向滚动且抽屉关闭；打开、遮罩关闭、按钮关闭、`Escape` 关闭及焦点恢复均通过组件测试。
   - 运行 `npm run typecheck`、相关 Vitest 组件/store 测试和 Playwright 创建流程，覆盖桌面与窄屏视口。

7. 验证首次消息与真实阶段进度：
   - 用可控 `ReadableStream` 逐帧、延迟发送 SSE；点击发送后在任何 `session.completed` 到达前，断言欢迎标题消失、用户输入 bubble 可见、composer 进入 busy/可停止状态，并展示第一条真实阶段。
   - 依次发送各 `session.status`，断言左侧状态和右侧 planning activity 按 sequence 更新；乱序或重复 sequence 不得让 UI 倒退。
   - 发送 `session.completed` 后断言服务端 user/assistant messages 各出现一次、乐观 bubble 消失、busy 清除且正式 session/规划预览就位。
   - 在完成前发送 `session.error`、关闭流或触发 AbortError，断言错误在 builder 页面可见、输入可重试、没有空白 welcome 回退，也没有残留 loading。
   - 后端测试应验证阶段顺序、每个真实边界只发一次、异常包含失败 stage、断连取消任务、事务回滚和幂等重试；确认创建链路不再产生伪 `assistant.delta`。
   - Playwright 不得再用一次性完整 body 掩盖时序问题；测试路由应分时 enqueue 状态帧，并在完成帧前断言中间 UI。

## 边界与注意事项

- 当前工作区已有大量未提交修改，实施时只增量编辑上述文件，不覆盖或回退现有 `docker-compose.yml`、V4 migration、agent-runtime 和文档改动。
- 数据库角色密码在已有 PostgreSQL volume 中不会因修改 `.env` 自动轮换；本地开发应清空 volume 重建，密码轮换工具不纳入本计划。
- 生产镜像拆分、前端静态服务器、OIDC/TLS、内部服务 RSA 认证和高可用基础设施明确不在本地开发计划范围内。
