# Agent 自动工厂运行逻辑

## 1. 系统定位

当前代码中的“Agent 自动工厂”不是一个无限循环、自主选择工具的 ReAct Agent，而是一套由以下部分组成的工程系统：

> 需求对话状态机 + 确定性工作流规划 + 人工审批 + 不可变发布 + 耐久任务队列 + LangGraph 执行引擎。

它的核心目标是将用户的自然语言需求转换为经过校验、审批、版本锁定并可恢复执行的 Workflow 或 AgentVersion。

## 2. 整体架构

完整环境由 `docker-compose.yml` 启动，主要服务如下：

| 服务 | 职责 |
| --- | --- |
| `control_api` | 统一对外 API、身份与权限校验、发布管理、服务编排 |
| `algorithm_api` | 需求理解、会话状态管理、方案规划、Workflow 生成 |
| `runtime_api` | Workflow 运行创建、耐久队列调度、节点执行和状态恢复 |
| `capability_worker` | 执行具体 Capability、Skill、HTTP、MCP 和内置函数 |
| `agent_compiler` | 将批准的 Agent Draft 编译为不可变 AgentVersion |
| PostgreSQL | 保存业务数据、运行状态、事件、Checkpoint 和任务队列 |
| Redis | 保存请求幂等记录和 Capability 调用缓存 |
| MinIO | 保存不可变 Workflow 和 Agent ZIP 发布包 |
| Vue Console | 用户操作界面 |

推荐启动方式见 `README.md`，具体服务定义见 `docker-compose.yml`。

服务调用关系如下：

```text
Vue Console
    |
    v
Control API
    |-- 同步 Capability Catalog --> Algorithm API
    |-- 创建/继续需求 Session ----> Algorithm API
    |-- 沙箱/运行触发 ------------> Runtime API
    |-- 发布包 ------------------> PostgreSQL + MinIO
    |
Algorithm API
    |-- 可选 LLM/Embedding ------> OpenAI-compatible API
    |-- Session/Requirement/Draft -> Algorithm PostgreSQL
    |
Runtime API
    |-- PostgreSQL Lease Queue
    |-- LangGraph 编译与执行
    |-- Capability 调用 ---------> Capability Worker
    |-- Run/Event/Checkpoint ----> Runtime PostgreSQL
    |
Capability Worker
    |-- Function Registry
    |-- HTTP/Container
    |-- MCP
    |-- 可选模型能力
    `-- Redis Invocation Cache
```

## 3. 核心运行链路

```text
用户描述目标
  ↓
Control API 同步可用 Capability
  ↓
Algorithm API 提取结构化需求
  ↓
需求版本化并进入对话状态机
  ↓
GoalCompiler 将需求编译为目标 DAG
  ↓
CandidateRetriever 检索并过滤 Capability
  ↓
BeamSearchPlanner 搜索能力组合
  ↓
GraphPlanner 生成 Workflow
  ↓
GraphValidator 校验图和数据流
  ↓
用户确认并执行沙箱测试
  ↓
生成不可变发布包并上传 MinIO
  ↓
Runtime API 写入 PostgreSQL 任务队列
  ↓
LangGraph 执行 Workflow
  ↓
Capability Worker 调用具体工具
  ↓
保存事件、Checkpoint 和最终结果
```

## 4. 需求进入系统

外部入口为：

```http
POST /api/v2/agent-sessions
```

实现位置：

- `backend/services/control_api/src/control_api/main.py`

Control API 首先同步当前 Workspace 可用的 Capability Package，然后携带 Workspace、用户和权限信息调用 Algorithm API。

Algorithm API 创建 `AgentSessionView`，并将用户输入转换成版本化需求：

- `RequirementContextRevision`
- `RequirementFact`
- `RequirementEvidence`
- `RequirementDecision`

核心状态机位于：

- `algorithm/core/src/algorithm_core/v2_orchestrator.py`

状态大致为：

```text
DISCOVERY
→ CLARIFICATION
→ SOLUTION_REVIEW
→ BUILDING
→ TESTING
→ READY_TO_RELEASE
→ RELEASED
```

每次需求修改都会生成新的 revision。已经确认的事实不会被模型产生的低可信度结果静默覆盖。

后续消息通过以下接口进入同一个会话：

```http
POST /api/v2/agent-sessions/{session_id}/turns
```

消息 ID 用于回合级幂等；更新 Session 时使用数据库行锁避免并发覆盖。

## 5. LLM 的职责边界

模型调用统一由以下模块管理：

- `algorithm/model_gateway/src/model_gateway/client.py`

LLM 主要负责：

1. 从自然语言中提取结构化需求。
2. 识别当前消息的意图。
3. 生成面向用户的解释性回复。
4. 在运行期执行特定的模型型 Capability。

模型网关支持：

- JSON Schema 严格输出；
- Pydantic 和 JSON Schema 二次校验；
- 指数退避重试；
- Embedding；
- 流式文本接口。

模型没有权限直接决定：

- Workflow 节点和边；
- Capability ID；
- 权限策略；
- 风险是否通过；
- 是否发布；
- 测试是否成功。

如果没有配置 LLM，系统会回退到确定性需求提取、意图识别和回复逻辑，不影响服务启动。

## 6. Workflow 规划过程

Workflow 拓扑由确定性规划链生成：

```text
RequirementContext
→ GoalCompiler
→ CandidateRetriever
→ BeamSearchPlanner
→ GraphPlanner
→ GraphValidator
```

核心文件：

- `algorithm/core/src/algorithm_core/v2_planning.py`
- `algorithm/workflow_core/src/workflow_core/validation.py`

### 6.1 GoalCompiler

`GoalCompiler` 将需求事实编译为目标 DAG，支持：

- 单目标；
- 顺序步骤；
- 带 `depends_on` 的显式 DAG。

未知依赖和循环依赖会被拒绝。

### 6.2 CandidateRetriever

`CandidateRetriever` 从 Capability Catalog 检索候选能力，并执行硬过滤：

- Package 必须处于 `verified` 或 `stable` 状态；
- Workspace 范围必须匹配；
- Runtime 版本必须兼容；
- 必须满足需求硬约束；
- 必须产生目标需要的输出；
- 不得使用被判定为 forbidden 的风险能力。

过滤后，系统综合以下因素评分：

- 语义和词法匹配；
- 输出覆盖程度；
- 需求准备度；
- 历史质量；
- 风险；
- 成本；
- 延迟。

### 6.3 BeamSearchPlanner

`BeamSearchPlanner` 通过有界 Beam Search 组合 Capability。当前默认约束包括：

- Beam width 为 20；
- 最多 12 个节点；
- 不重复选择同一个版本化能力；
- 不突破成本和延迟限制；
- 每一步必须产生新的目标字段；
- 最终必须覆盖目标输出。

如果自动能力不能完成需求，系统优先复用模板；仍不能覆盖时，会创建人工 Business Stage，而不是让模型虚构不存在的工具。

### 6.4 GraphPlanner

`GraphPlanner.preview()` 生成供用户审查的方案，不直接创建可执行 Draft。

用户确认后，`GraphPlanner.plan()` 才生成正式 `WorkflowDraft`。

### 6.5 GraphValidator

生成的 Workflow 必须通过以下检查：

- 只有一个 Start；
- 至少一个 End；
- 图必须无环；
- 所有节点可达；
- 不允许非 End 节点形成死路；
- Router 分支规则完整；
- Join 入边规则正确；
- Requirement binding 有效；
- 每条路径上的输入数据都有可追溯来源。

## 7. 沙箱测试

用户确认方案后生成 `WorkflowDraft`，随后可进入沙箱测试。

沙箱入口：

```http
POST /api/v2/workflow-drafts/{draft_id}/sandbox-runs
```

实现位置：

- `backend/services/control_api/src/control_api/main.py`
- `backend/services/runtime_api/src/runtime_api/sandbox.py`

沙箱支持两种模式：

| 模式 | 行为 |
| --- | --- |
| `contract_mock` | 根据输出 JSON Schema 生成模拟结果 |
| `referenced_capabilities` | 调用 Draft 引用并锁定的真实 Capability |

沙箱使用与生产环境相同的 LangGraph 编译器。需要注意，`contract_mock` 通过只表示契约和图结构有效，不代表外部系统或真实 Capability 一定可用。

## 8. Workflow 发布

沙箱成功后，Session 进入 `READY_TO_RELEASE`。发布阶段会：

1. 解析并锁定 Capability Package。
2. 生成 Capability Lock 和 Package Lock。
3. 构建确定性 ZIP。
4. 上传 ZIP 到 MinIO。
5. 保存 Graph Hash、Package Hash 和风险决策。
6. 创建不可变 `WorkflowRelease`。
7. 通知 Algorithm Session 已发布。

主要实现位于：

- `backend/services/control_api/src/control_api/main.py`
- `backend/packages/agent_sdk/src/agent_sdk/artifacts.py`

发布包对象路径形式为：

```text
workflow-releases/{workspace}/{graph}/{version}/{artifact_id}.zip
```

如果对象上传成功但数据库持久化失败，系统会删除已上传对象，避免留下孤立发布包。

## 9. Runtime 调度

运行 Release 时，Runtime API 在同一数据库事务中创建：

- `WorkflowRunRecord`；
- `WorkflowRunQueueRecord`；
- `run.queued` 事件。

实现位置：

- `backend/services/runtime_api/src/runtime_api/v2_runs.py`
- `backend/services/runtime_api/src/runtime_api/queue.py`

Run 初始状态为 `QUEUED`。Runtime 使用 PostgreSQL 耐久队列，而不是 Redis 或 Celery。

任务领取使用类似以下机制：

```sql
SELECT ... FOR UPDATE SKIP LOCKED
```

并结合以下字段实现 Lease：

- `available_at`；
- `lease_expires_at`；
- `claimed_by`；
- `attempts`。

多个 Runtime 实例可以竞争领取任务，从而实现横向扩展并避免同一任务被同时领取。

每个 Runtime API 实例当前只有一个显式后台 Queue Runner，因此并发主要来自服务实例横向扩展，以及 LangGraph 对图内分支和 Join 的处理。

## 10. Workflow 执行

Workflow 首先被编译为 LangGraph：

- `algorithm/runtime_engine/src/algorithm_runtime_engine/workflow_v2.py`

生产执行器位于：

- `backend/services/runtime_api/src/runtime_api/v2_runs.py`

主要节点类型包括：

- Capability；
- Skill；
- Router；
- Join；
- Human Task；
- Business Stage。

执行规则如下：

- Router 和 Join 在 Runtime 内部处理；
- Capability 和 Skill 交给 Capability Worker；
- Human Task 会暂停运行；
- Business Stage 可以动态选择 Provider；
- 自动执行失败时可以按策略转为人工任务；
- 已完成节点从 Checkpoint 重放，不重复执行。

节点执行时会合并全局 State、应用输入 binding 和 edge data mapping。执行结束后，Runtime 还会校验 Entrypoint 声明的 required outputs。

## 11. Capability 工具执行

Runtime 为每次节点调用生成稳定的 `invocation_id`，其来源包括：

- Run ID；
- Node ID；
- Package ID、版本和哈希；
- Capability ID、版本；
- Attempt。

Capability Worker 收到请求后执行以下步骤：

1. 校验内部 JWT、Workspace 和 Invocation ID。
2. 查询 Redis Invocation Cache。
3. 校验 Package 和 Capability 内容哈希。
4. 使用 JSON Schema 校验输入。
5. 执行 Capability。
6. 使用 JSON Schema 校验输出。
7. 将成功或失败结果缓存 24 小时。

核心实现：

- `backend/services/capability_worker/src/capability_worker/v2.py`
- `backend/services/capability_worker/src/capability_worker/main.py`

支持四类运行方式：

| Runtime Kind | 执行方式 |
| --- | --- |
| `function` | 调用预注册的内置 Function Registry |
| `http` | 调用 HTTP Endpoint |
| `container` | 当前按配置的 HTTP Endpoint 调用 |
| `mcp` | 通过 MCP `tools/call` JSON-RPC 调用 |

`function` 不会动态加载任意 Python 代码，只允许调用预注册能力。

## 12. 暂停、恢复与幂等

Checkpoint 会保存：

- 已完成节点；
- Human Decision；
- Stage Task ID；
- Human Task Result；
- Stage Attempt Result。

遇到 Human Task 时，Run 会进入：

- `WAITING_USER`；
- 或 `WAITING_EXTERNAL`。

用户或外部任务完成后，Run 会重新进入 `QUEUED`。恢复时系统重新编译 Workflow，但执行器会根据 `completed_nodes` 跳过已完成节点，因此不会重复 Capability 副作用。

如果 Runtime 进程崩溃：

1. 当前 Lease 到期。
2. 其他 Runtime 实例重新领取任务。
3. 从 PostgreSQL 加载 Checkpoint。
4. 跳过已完成节点。
5. 从中断位置继续执行。

Capability Worker 的稳定 `invocation_id` 和 Redis 结果缓存进一步避免进程崩溃后的重复外部调用。

## 13. 完整 Agent 生命周期

除单 Workflow 的对话式创建链外，系统还实现了多场景 Agent 生命周期：

```text
AgentDesignProposal
→ Agent Draft
→ Draft Revision
→ 人工批准
→ Compile Job
→ AgentVersion
→ 按 Entrypoint 执行指定 Workflow
```

设计入口：

- `algorithm/core/src/algorithm_core/agent_design/orchestrator.py`

Compiler Worker：

- `backend/workers/agent_compiler/src/agent_compiler/main.py`
- `backend/workers/agent_compiler/src/agent_compiler/processor.py`
- `backend/workers/agent_compiler/src/agent_compiler/queue.py`

Compiler 执行以下过程：

1. 读取已批准的 Draft Revision。
2. 解析并锁定依赖。
3. 校验 Workflow Graph。
4. 执行风险 Gate。
5. 构建确定性 ZIP。
6. 上传 MinIO。
7. 事务性创建不可变 `AgentVersion`。

AgentVersion 发布包包含：

```text
agent/capability-tree.json
agent/entrypoints.json
agent/manifest.json
agent/scenarios.json
evaluation/report.json
locks/dependencies.lock.json
release/metadata.json
workflows/*/graph.json
workflows/*/execution-plans/*.json
```

当前 Compiler 的 `TESTING` 阶段主要执行静态 Graph Contract 校验和 Risk Gate，并不会把全部 Capability 做一次真实集成测试。

需要注意，单 Workflow 对话链与多场景 AgentVersion 生命周期目前是共享规划内核但相互独立的产品路径。对话式 Session 发布时不会自动转换为完整 AgentVersion。

## 14. 数据持久化

### 14.1 Control PostgreSQL

主要保存：

- Capability Package；
- Workflow Release；
- Agent、Agent Draft 和 Revision；
- Compile Job；
- AgentVersion；
- Artifact 元数据。

### 14.2 Algorithm PostgreSQL

主要保存：

- Agent Session；
- Requirement Revision；
- Workflow Draft；
- Session Event；
- Capability Projection；
- Planning Feedback 和 Quality 数据。

### 14.3 Runtime PostgreSQL

主要保存：

- Workflow Run；
- Durable Queue；
- Run Event；
- Checkpoint；
- Human Task；
- Task Event。

### 14.4 MinIO

保存不可变 WorkflowRelease 和 AgentVersion ZIP 发布包。

### 14.5 Redis

只保存可重建数据：

- Control API 请求幂等记录；
- Capability Invocation 结果缓存。

Redis 不作为业务事实来源，也不承担 Workflow 或 Compiler 的主任务队列。

## 15. 异常处理

系统在不同层级执行异常处理：

- 服务间网络错误和非法响应通常转换为 `503`；
- Session 不存在返回 `404`；
- Revision 或 Decision 过期返回 `409`；
- LLM 失败时优先回退确定性逻辑；
- Run 普通异常将状态设置为 `FAILED` 并写入 `run.failed` 事件；
- Compiler 失败后释放 Lease 并指数退避重试；
- 发布对象上传成功但数据库失败时删除 MinIO 对象；
- Event 中包含 secret、token、password、authorization 或 api_key 的字段会被递归脱敏。

Compiler Queue 当前没有显式最大尝试次数，永久错误可能持续以最高 60 秒的退避间隔重试。

## 16. 端到端真实流程

```text
1. 用户在 Vue Console 输入目标。
   |
2. Control API 校验用户权限，并将 Workspace Capability Package
   同步到 Algorithm Catalog。
   |
3. Control API 签发内部服务 JWT，调用 Algorithm API 创建 Session。
   |
4. Algorithm API 识别意图、提取 Requirement Facts，
   并由 RequirementLedger 创建新 Revision。
   |
5. GraphPlanner.preview 执行：
   RequirementContext -> GoalDAG -> Capability 召回与过滤
   -> Beam Search -> AgentSolution。
   |
6. Session 进入 SOLUTION_REVIEW，状态和事件写入 PostgreSQL。
   |
7. 用户确认 Solution，GraphPlanner.plan 生成 WorkflowDraft，
   GraphValidator 校验拓扑和数据流。
   |
8. 用户启动 Sandbox，Runtime 使用生产相同的 LangGraph 编译器
   执行 contract_mock 或 referenced_capabilities。
   |
9. Sandbox 成功后 Session 进入 READY_TO_RELEASE。
   |
10. Control API 构建确定性 ZIP，锁定 Graph、Package、Capability
    和 Risk Hash，将 ZIP 写入 MinIO。
   |
11. 用户运行 Release，Runtime API 创建 WorkflowRun、Queue Row
    和 run.queued Event，并立即返回 QUEUED。
   |
12. Runtime Lease Worker 领取任务，加载不可变 Execution Request
    和 Checkpoint，状态改为 RUNNING。
   |
13. Runtime 校验 Release Hash、Package Lock、Permissions 和 Policy，
    将 WorkflowGraph 编译成 LangGraph。
   |
14. 对每个节点执行：
    - 已完成节点从 Checkpoint Replay；
    - Router/Join 在本地处理；
    - Capability/Skill 交给 Capability Worker；
    - Business Stage 动态选 Provider，必要时转 Human Task；
    - Human Task 使 Run 进入等待状态。
   |
15. Capability Worker 校验 JWT、Hash 和 Schema，检查 Redis Cache，
    调用 Function、HTTP、Container 或 MCP，再缓存结果。
   |
16. 每个完成节点写入 Checkpoint 和 RunEvent。
   |
17. 全图结束后校验 Entrypoint required outputs，保存最终输出，
    将 Run 状态改为 SUCCEEDED 并写入 run.succeeded Event。
```

## 17. 实现特征总结

当前 Agent 自动工厂具有以下关键特征：

- 模型辅助理解需求，而不是模型自主控制系统；
- 确定性算法拥有 Workflow 拓扑生成权；
- 所有需求修改都有版本记录；
- 关键设计和风险决策需要人工确认；
- 发布物不可变并带有内容哈希；
- Workflow 和 Compiler 使用 PostgreSQL 耐久队列；
- Capability 调用具有稳定幂等 ID；
- Checkpoint 支持暂停恢复和进程崩溃恢复；
- 工具输入输出经过 JSON Schema 校验；
- 运行过程通过 Event 完整审计。

最终可将系统概括为：

> 用户使用自然语言描述目标，模型辅助理解需求，确定性规划器选择能力并生成 Workflow，人工确认后将设计冻结为不可变版本，Runtime 再通过耐久队列和 LangGraph 安全、可审计、可恢复地执行整个流程。
