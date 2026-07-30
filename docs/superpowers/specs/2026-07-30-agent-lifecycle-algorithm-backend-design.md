# Agent 全生命周期算法与后端设计

- 日期：2026-07-30
- 状态：已确认总体方向，待用户复核书面规范
- 适用仓库：`agent_auto_factory`
- 范围：Agent 编排、Agent 资产治理、项目交付，以及从算法 Graph IR 到后端编译、发布和运行的完整边界

## 1. 背景

平台需要同时支持三类用户目的：

1. Agent 编排：产品人员和 Agent 建设人员创建、审查并发布领域 Agent。
2. Agent 资产治理：产品负责人查看 Agent 的能力、场景、成熟度、证据和演进记录。
3. 项目交付：交付人员引用已发布 Agent，配置项目范围和能力，形成可执行、可交付的项目版本。

当前 V2 已经具备需求事实账本、Capability/Skill/WorkflowTemplate 检索、风险过滤、Beam Search、WorkflowGraph、GraphValidator、ExecutionPlanCompiler、单 Workflow 发布包和运行能力。现有能力可以作为共享的工作流规划与执行内核，但当前的 `AgentSolution` 和 `WorkflowDraft` 仍主要表达一次需求对应的一张工作流图，无法直接表达一个包含多个业务场景和多张工作流图的领域 Agent，也无法表达 Agent 资产治理和项目方案。

## 2. 设计目标

本设计需要实现以下目标：

- 一个 `AgentVersion` 可以包含多个业务场景和多个 `WorkflowGraph`。
- 算法只负责理解、检索、排序、规划、评估和生成候选设计，不直接发布业务资产。
- 后端负责业务对象、Revision、用户批准、编译任务、版本冻结、发布包、运行状态和审计证据。
- 项目引用不可变的 `AgentVersion`，项目配置不得原地修改 Agent 母版本。
- 项目中具有跨项目复用潜力的定制需求只能生成演进建议，不能直接写入 Agent 资产。
- 所有可执行图必须经过确定性契约、风险、权限、拓扑和数据流校验。
- 发布内容必须可重现、可哈希、可锁定、可审计和可恢复。

## 3. 非目标

本阶段不包含以下内容：

- 不让大模型直接决定发布状态、权限或测试是否通过。
- 不把 Python LangGraph 运行时对象序列化进发布包。
- 不在第一阶段建设三个独立微服务；优先在清晰模块边界下共用现有服务部署。
- 不在第一阶段引入 ILP 或复杂强化学习规划器。
- 不允许项目自动升级到新的 AgentVersion。
- 不允许项目需求自动改变已发布 AgentVersion。

## 4. 核心设计决策

### 4.1 三个领域编排器共享一个规划内核

采用三个独立领域算法模块：

- `AgentDesignOrchestrator`：负责创建 AgentDraft。
- `AgentAssetIntelligence`：负责能力成熟度、场景覆盖、版本差异和演进建议。
- `ProjectSolutionOrchestrator`：负责 AgentVersion 匹配、项目范围和项目能力绑定。

三者共享：

- Requirement Ledger
- Capability Catalog
- Risk Evaluator
- Policy Evaluator
- Workflow Graph IR
- Graph Validator
- Execution Plan Compiler
- Evaluation Engine
- Planning Feedback

不得将三类逻辑继续堆叠进一个 `GraphPlanner`。`GraphPlanner` 的职责收缩为：针对一个明确场景生成一张候选 `WorkflowGraph`。

### 4.2 算法 Proposal 与后端业务对象分离

算法输出均为可被拒绝、修订或重新生成的 Proposal：

- `AgentDesignProposal`
- `AgentAssetIntelligenceReport`
- `ProjectSolutionProposal`
- `EvolutionProposal`

后端是以下对象的唯一事实来源：

- AgentDraftRevision
- AgentVersion
- ProjectSolutionRevision
- ProjectRelease
- Approval
- CompileJob
- EvaluationReport
- Run、Checkpoint 和 RunEvent

### 4.3 批准后冻结 Revision 和内容哈希

用户批准时必须同时锁定：

- 业务对象 ID
- Revision
- 内容 SHA-256
- 批准人
- 批准时间

编译器只接受已批准的同一 Revision 和 Hash。批准后若内容发生变化，必须创建新 Revision 并重新批准。

### 4.4 AgentVersion 是多场景、多工作流发布单元

`AgentVersion` 至少包含：

- Agent 定义
- 业务能力树
- 场景定义
- 场景到 Workflow 的绑定
- 一个或多个 WorkflowGraph
- Capability/Skill/Package 锁
- 知识资源锁
- 风险决定锁
- EvaluationReport
- 发布元数据和内容哈希

单个 WorkflowRelease 仍可作为底层执行单元，但不能再代表完整 Agent 资产。

## 5. 总体架构与权威边界

### 5.1 Algorithm Plane

负责：

- 从用户消息提取结构化需求事实。
- 编译业务目标、场景和业务能力结构。
- 检索和排序 Capability、Skill、WorkflowTemplate 和 AgentVersion。
- 生成业务能力树、WorkflowGraph 和项目能力绑定建议。
- 计算风险、缺失事实、推荐原因和演进候选。
- 接收离线和在线规划反馈，改善排序。

不负责：

- 直接发布 Agent 或项目版本。
- 维护批准状态。
- 决定权限是否合法。
- 宣布测试通过。
- 执行有副作用的 Capability。

### 5.2 Control Plane

负责：

- Agent、项目、Revision、Approval 和 CompileJob。
- 校验客户端提交的 base revision 和内容 hash。
- 调度算法服务和编译任务。
- 管理 CapabilityPackage、AgentVersion 和 ProjectRelease Registry。
- 产生有序领域事件。
- 保存审计记录和对象存储引用。

### 5.3 Compiler Plane

由后端 `Agent Compiler Worker` 承担，负责：

- 读取已批准的不可变 Revision。
- 验证 Agent 和项目结构。
- 解析并锁定所有 Capability、Skill、Package 和知识资源。
- 编译所有 WorkflowGraph 的运行时无关 ExecutionPlan。
- 执行契约沙箱和发布评测。
- 生成确定性的发布包和哈希。
- 原子地创建 AgentVersion 或 ProjectRelease。

### 5.4 Runtime Plane

负责：

- 通过 release ID 加载不可变发布内容。
- 根据显式 Entrypoint 选择 Workflow。
- 使用与发布期相同版本的编译器实例化运行图。
- 调用 Capability Worker。
- 保存 Checkpoint、Human Task、RunEvent、输出和错误。
- 保证重试不重复执行已完成的副作用节点。

## 6. 公共领域模型

### 6.1 Agent 模型

```text
Agent
└── AgentDraft
    └── AgentDraftRevision
        ├── AgentDefinition
        ├── BusinessCapabilityTree
        ├── ScenarioDesign[]
        ├── WorkflowDraft[]
        ├── KnowledgeBindingProposal[]
        ├── ToolBindingProposal[]
        ├── ValidationProfile
        └── RiskDecision[]

Agent
└── AgentVersion (immutable)
    ├── approved_revision_id
    ├── content_hash
    ├── scenario_bindings
    ├── workflow_releases
    ├── dependency_locks
    └── evaluation_report
```

### 6.2 项目模型

```text
Project
└── ProjectSolution
    └── ProjectSolutionRevision
        ├── base_agent_version_id
        ├── inherited_bindings
        ├── customized_bindings
        ├── project_specific_capabilities
        ├── disabled_capabilities
        ├── scope
        ├── constraints
        ├── workflow_overrides
        └── delivery_plan

Project
└── ProjectRelease (immutable)
```

### 6.3 演进模型

```text
EvolutionProposal
├── source_project_ids
├── source_project_solution_versions
├── target_agent_id
├── proposed_capability_or_change
├── reuse_evidence
├── estimated_impact
└── review_status
```

## 7. Agent 编排算法

### 7.1 处理流程

```text
需求事实提取
→ Agent 目标和用户识别
→ 业务场景拆解
→ 业务能力树构建
→ 场景输入输出定义
→ 混合召回 Capability/Skill/WorkflowTemplate
→ 每个场景生成 Workflow 候选
→ 多 Workflow 一致性检查
→ 风险与验证方案
→ AgentDesignProposal
```

### 7.2 业务场景与能力树

业务场景拆解使用：

- 领域分类体系
- 结构化 LLM 输出
- 相似 Agent 和历史项目检索
- 层次树确定性约束

必须满足：

- 同一层的业务能力粒度一致。
- 业务能力名称在同一 AgentDraft 中唯一。
- 每个业务能力至少服务一个场景。
- 原子 Capability 不能直接冒充上层业务能力。
- 每个场景必须有明确的入口、业务结果和验收标准。

### 7.3 混合召回和排序

召回流程：

```text
状态、Workspace、Runtime、权限和策略硬过滤
→ BM25/词法召回
→ Embedding 语义召回
→ requires/provides 契约召回
→ 合并去重
→ 风险、成本、延迟和历史质量重排
```

禁止状态、权限不满足、Runtime 不兼容和违反硬约束的候选不得进入排序池。

### 7.4 Workflow 规划

第一阶段使用：

- Backward Chaining：从目标输出反推所需输入和能力。
- Beam Search：搜索满足输入输出依赖的候选组合。
- Goal DAG 映射：把业务步骤 `depends_on` 映射为 Workflow 边。
- 模板竞争：WorkflowTemplate 必须在计划预览阶段参与比较。
- Graph Normalization：自动补充结构 Start，检查根节点和 Entrypoint。
- Graph Validation：验证 DAG、Router、Join、Bindings 和数据流。

动态规划必须支持：

- 串行节点
- 明确的并行分支与 AND Join
- 条件 Router
- Human Task
- Validator
- Adapter
- 显式失败或 fallback 路径

若算法无法安全确定分支条件或入口数据，应产生 PendingDecision，不得构造猜测性边。

## 8. Agent 资产治理算法

### 8.1 能力成熟度

成熟度由证据规则决定：

```text
proposed
designed
implemented
verified
delivered
deprecated
```

规则：

- `designed`：具有完整输入、输出、依赖和验证标准。
- `implemented`：可以解析到可用的 CapabilityPackage 或 Skill。
- `verified`：强制测试通过并有 EvaluationReport。
- `delivered`：至少一个已交付 ProjectRelease 引用并有交付证据。
- `deprecated`：显式治理状态，不由模型推断。

### 8.2 场景覆盖

覆盖计算综合：

- 必需业务能力覆盖率
- 必需 Workflow 覆盖率
- 核心测试通过率
- 风险状态
- 项目交付证据

对外状态使用 `planned`、`supported`、`verified`、`delivered`。任何 `verified` 和 `delivered` 状态必须能够追溯到证据。

### 8.3 版本差异和兼容性

确定性比较：

- Capability Set Diff
- Workflow Graph Diff
- JSON Schema Diff
- Entrypoint Diff
- Permission/Risk Diff
- Scenario Coverage Diff
- Knowledge/Package Lock Diff

Graph Edit Distance 可用于解释变化规模，但兼容性结论必须来自契约规则。

### 8.4 演进建议

通过项目定制需求聚类、跨项目出现频率、与现有能力的差异、潜在适用场景和治理成本生成 `EvolutionProposal`。模型只能建议和解释，产品负责人必须审批。

## 9. 项目方案算法

### 9.1 处理流程

```text
项目需求事实
→ AgentVersion 混合检索
→ 数据、部署、权限、状态硬过滤
→ 场景与能力覆盖排序
→ 选择基础 AgentVersion
→ 继承和项目能力绑定
→ 项目范围与非范围
→ 项目专属差异规划
→ 升级兼容性检查
→ ProjectSolutionProposal
```

### 9.2 AgentVersion 匹配

排序特征包括：

- 业务场景覆盖
- 必需能力覆盖
- 输入输出兼容性
- 数据和部署策略兼容性
- 能力成熟度
- 历史项目相似度
- 交付质量
- 定制成本
- 集成和升级风险

硬约束先于评分。违反数据、部署、权限、状态和必需能力约束的 AgentVersion 不得出现在候选列表中。

### 9.3 项目能力绑定

绑定类型：

- `inherited`
- `customized`
- `project_specific`
- `disabled`

项目配置只保存在 ProjectSolutionRevision 中。`customized` 和 `project_specific` 不得改变 AgentVersion 的锁定内容。

### 9.4 升级兼容性

AgentVersion 升级检查至少覆盖：

- 必填输入变化
- 输出字段删除或类型变化
- Capability 移除或版本变化
- 权限增加
- 风险上升
- Entrypoint 变化
- 项目配置失效
- 项目专属 WorkflowOverride 是否仍能应用

项目升级必须创建新的 ProjectSolutionRevision 并再次确认。

## 10. Agent Compiler Worker

### 10.1 编译输入

编译器只接受 `APPROVED` 的 AgentDraftRevision，输入包括：

- approved revision ID
- approved content hash
- AgentDefinition
- BusinessCapabilityTree
- ScenarioDesign
- WorkflowDraft
- Dependency proposals
- ValidationProfile
- RiskDecision
- Actor permissions

### 10.2 编译步骤

1. 校验 Revision、Hash、批准人和状态。
2. 校验 AgentDefinition、能力树、场景和 Workflow 绑定完整性。
3. 对所有 WorkflowGraph 执行 GraphValidator。
4. 解析 Capability、Skill、Package 和知识资源。
5. 检查状态、版本、权限、内容哈希和风险决定。
6. 生成 Capability、Package、Knowledge 和 Risk Locks。
7. 对每个 Entrypoint 生成确定性的 ExecutionPlan。
8. 执行契约沙箱。
9. 执行发布 EvaluationProfile。
10. 生成 AgentReleasePackage。
11. 计算 Graph、ExecutionPlan 和 Package Hash。
12. 写入对象存储。
13. 在数据库事务中创建不可变 AgentVersion。

编译失败不得改变已发布版本，也不得留下部分可见的 AgentVersion。

### 10.3 编译任务状态

```text
QUEUED
VALIDATING
RESOLVING
COMPILING
TESTING
PACKAGING
SUCCEEDED
FAILED
```

编译幂等键由以下内容组成：

```text
agent_draft_revision_id + content_hash + compiler_version
```

### 10.4 Agent 发布包

```text
agent/manifest.json
agent/capability-tree.json
agent/scenarios.json
agent/entrypoints.json
workflows/<workflow-id>/graph.json
workflows/<workflow-id>/execution-plan.json
locks/capabilities.lock.json
locks/packages.lock.json
locks/knowledge.lock.json
locks/risk.lock.json
evaluation/report.json
release/metadata.json
```

发布包不得包含不可移植的 Python 运行时对象。

## 11. Project Compiler

ProjectRelease 编译过程复用 Agent Compiler 的验证、解析、锁定和评测基础模块，但输入是已确认的 ProjectSolutionRevision。

编译时：

1. 加载锁定的 base AgentVersion。
2. 校验 AgentVersion 状态和 Hash。
3. 应用项目能力绑定和允许的配置覆盖。
4. 编译项目专属 Capability 和 WorkflowOverride。
5. 重新执行权限、风险、契约和兼容性校验。
6. 执行项目验收测试。
7. 生成不可变 ProjectRelease。

ProjectRelease 必须保存 base AgentVersion ID 和 Hash，以保证来源可追踪。

## 12. Runtime 设计

Runtime 使用显式 `agent_entrypoint_id` 或 `project_entrypoint_id` 启动。第一阶段不使用 LLM 在运行时自由选择工作流。

执行过程：

```text
Release ID
→ 验证 Package Hash
→ 选择 Entrypoint
→ 加载 WorkflowGraph 和 ExecutionPlan
→ 实例化 LangGraph
→ Capability Worker 调用
→ Checkpoint / Human Task
→ RunEvent
→ 结果和证据
```

同一 run/node 使用稳定 Invocation ID，确保 durable job 被重新领取时不会仅因进程故障重复副作用调用。

## 13. 后端持久化模型

### 13.1 Agent 领域

- `agents`
- `agent_drafts`
- `agent_draft_revisions`
- `agent_versions`
- `agent_version_scenarios`
- `agent_version_workflows`
- `agent_capability_bindings`
- `scenario_coverages`
- `agent_compile_jobs`
- `agent_evaluation_reports`

### 13.2 Project 领域

- `projects`
- `project_solutions`
- `project_solution_revisions`
- `project_agent_bindings`
- `project_capability_bindings`
- `project_workflow_overrides`
- `delivery_stages`
- `project_compile_jobs`
- `project_releases`

### 13.3 Evolution 领域

- `evolution_proposals`
- `evolution_sources`
- `evolution_reviews`

所有可变对象必须有 Revision；所有已发布对象必须不可变。

## 14. 状态机

### 14.1 AgentDraft

```text
DRAFT
→ PLANNING
→ AWAITING_APPROVAL
→ APPROVED
→ COMPILING
→ TESTING
→ READY_TO_PUBLISH
→ PUBLISHED
```

错误状态：`PLANNING_FAILED`、`COMPILE_FAILED`、`TEST_FAILED`。

### 14.2 ProjectSolution

```text
DRAFT
→ MATCHING
→ AWAITING_CONFIRMATION
→ CONFIRMED
→ COMPILING
→ TESTING
→ READY
→ RELEASED
→ DELIVERED
```

### 14.3 EvolutionProposal

```text
PROPOSED
→ UNDER_REVIEW
→ ACCEPTED → 创建新的 AgentDraft
→ REJECTED
```

## 15. 领域事件

所有事件必须具有 Workspace、聚合对象 ID、递增 sequence、event type、payload 和 occurred_at。

### 15.1 Agent 事件

- `agent_draft.created`
- `agent_draft.revised`
- `agent_design.proposed`
- `agent_design.approved`
- `agent_compile.started`
- `agent_compile.failed`
- `agent_version.published`

### 15.2 Project 事件

- `project_solution.created`
- `project_solution.revised`
- `project_agent.selected`
- `project_solution.confirmed`
- `project_compile.started`
- `project_release.created`
- `project.delivered`

### 15.3 Evolution 事件

- `evolution_proposal.created`
- `evolution_proposal.accepted`
- `evolution_proposal.rejected`

事件用于前端恢复、审计、规划反馈和跨域投影；不得从聊天文本反向推断业务状态。

## 16. 错误处理与安全

- 所有创建、批准、编译和发布接口必须支持幂等键。
- Revision 或 Hash 过期返回明确的 stale revision 错误。
- 算法服务超时不得丢失已保存的业务 Revision。
- 编译失败保留结构化失败阶段、错误码和证据，不产生部分发布。
- 权限、风险、数据外传、Package 状态和内容 Hash 必须在发布和运行时双重校验。
- 发布包加载时验证 package SHA-256。
- 用户拒绝风险确认后必须重新规划或终止，不得自动降级为 allowed。
- 项目无权修改 base AgentVersion。

## 17. 测试与评测体系

### 17.1 需求提取

| 指标 | 初始门槛 |
|---|---:|
| Fact Precision | >= 0.92 |
| Fact Recall | >= 0.90 |
| 关键事实 F1 | >= 0.92 |
| 覆盖用户 confirmed 事实 | 0 次 |
| 无效追问比例 | <= 10% |

### 17.2 业务能力树

| 指标 | 初始门槛 |
|---|---:|
| 专家能力覆盖率 | >= 90% |
| 重复能力比例 | <= 5% |
| 跨层粒度错误率 | <= 10% |
| 用户直接接受率 | >= 75% |
| 人工修改后接受率 | >= 90% |

### 17.3 Capability 检索

| 指标 | 初始门槛 |
|---|---:|
| Recall@5 | >= 0.90 |
| Recall@10 | >= 0.95 |
| NDCG@10 | >= 0.85 |
| 禁止能力泄漏率 | 0 |
| 最终计划中契约不兼容能力 | 0 |

### 17.4 Workflow 规划

| 指标 | 初始门槛 |
|---|---:|
| GraphValidator 通过率 | 100% |
| 必需输出覆盖率 | 100% |
| 输入契约满足率 | 100% |
| 契约沙箱成功率 | >= 95% |
| 专家拓扑一致率 | >= 85% |

同时持续统计用户修改节点比例、用户修改边比例、平均成本、平均延迟和计划生成时间。

### 17.5 AgentVersion 匹配

| 指标 | 初始门槛 |
|---|---:|
| Recall@3 | >= 0.90 |
| NDCG@5 | >= 0.85 |
| 硬约束违反率 | 0 |
| 必需能力覆盖率 | >= 95% |
| 推荐 Agent 被采用率 | >= 70% |

### 17.6 资产成熟度与覆盖

| 指标 | 门槛 |
|---|---:|
| verified 状态有验证证据 | 100% |
| delivered 状态有项目证据 | 100% |
| 成熟度与专家判断一致率 | >= 90% |
| 无证据能力被标记已交付 | 0 |

### 17.7 演进建议

| 指标 | 初始观察目标 |
|---|---:|
| 建议进入评审比例 | >= 40% |
| 评审后采纳率 | >= 25% |
| 重复建议比例 | <= 10% |
| 来源项目可追溯率 | 100% |

### 17.8 编译和运行

| 指标 | 门槛 |
|---|---:|
| 相同输入生成相同 Hash | 100% |
| Capability/Package 引用解析成功率 | 100% |
| 缺失 Dependency Lock | 0 |
| 未确认风险进入发布包 | 0 |
| 编译失败污染已发布版本 | 0 |
| Checkpoint 恢复成功率 | 100% |
| 重试导致副作用重复执行 | 0 |
| Human Task 恢复成功率 | 100% |
| RunEvent sequence 重复或乱序 | 0 |

## 18. 测试程序组织

扩展现有 `evaluation_engine`，增加离线 benchmark 数据集、指标计算和回归报告：

```text
algorithm/benchmarks/
├── datasets/
│   ├── requirement_extraction.jsonl
│   ├── capability_tree.jsonl
│   ├── capability_retrieval.jsonl
│   ├── workflow_planning.jsonl
│   ├── agent_matching.jsonl
│   └── evolution_proposals.jsonl
├── metrics/
├── runners/
└── reports/
```

Gold Case 至少保存：

- 输入需求与上下文事实
- 期望事实
- 期望业务能力和场景
- 可接受 Capability 集合
- 禁止 Capability 集合
- 必需输入输出
- 可接受 Graph 节点和边
- 风险决定
- 专家解释和标签版本

测试分层：

1. 单元测试：规则、评分、状态机、Diff、Hash。
2. 属性测试：随机 DAG、循环、缺失输入、Router、Join 和 Schema 变化。
3. Gold Benchmark：Precision、Recall、NDCG、Graph 和匹配指标。
4. 集成测试：Algorithm → Control → Compiler → Sandbox。
5. 端到端测试：编排、批准、编译、发布、项目引用、运行和恢复。
6. 线上观测：用户保留、替换、拒绝、交付成功和演进采纳反馈。

LLM-as-Judge 仅可评估解释清晰度和业务描述质量，不得判断权限、风险、契约、兼容性或测试是否通过。

## 19. 推荐程序结构

```text
algorithm/core/src/algorithm_core/
├── shared/
│   ├── requirements.py
│   ├── retrieval.py
│   ├── risk.py
│   └── feedback.py
├── agent_design/
│   ├── orchestrator.py
│   ├── capability_tree.py
│   ├── scenario_planner.py
│   └── workflow_planner.py
├── asset_intelligence/
│   ├── maturity.py
│   ├── coverage.py
│   ├── version_diff.py
│   └── evolution.py
└── project_planning/
    ├── agent_matcher.py
    ├── capability_binding.py
    ├── scope_planner.py
    └── compatibility.py
```

```text
backend/services/control_api/src/control_api/
├── agents/
├── projects/
├── evolution/
└── compile_jobs/

backend/workers/agent_compiler/
├── validator.py
├── resolver.py
├── compiler.py
├── evaluator.py
└── packager.py
```

第一阶段可以保持现有服务部署，通过模块边界隔离；只有当吞吐、团队归属或发布节奏确实不同后，再拆分独立服务。

## 20. 实施阶段

### 阶段 0：稳定公共契约

- 定义 AgentDesignProposal、AgentDraftRevision 和 AgentVersion。
- 定义 ProjectSolutionProposal、ProjectSolutionRevision 和 ProjectRelease。
- 定义多场景、多 Workflow、依赖锁和评测报告。
- 明确 Revision、Hash、批准和发布不可变规则。

### 阶段 1：Agent 编排

- AgentDesignOrchestrator
- 业务能力树和场景规划
- 多 Workflow AgentDraft
- 混合 Capability 检索
- Goal DAG 到真实 Workflow DAG
- 计划 Revision 和用户批准

### 阶段 2：Agent Compiler

- AgentCompileJob
- 多 Workflow 校验和 ExecutionPlan
- Dependency Lock
- 沙箱和发布评测
- AgentReleasePackage
- 不可变 AgentVersion

### 阶段 3：Agent 资产治理

- 能力成熟度
- 场景覆盖
- 版本 Diff
- 证据聚合
- 演进建议

### 阶段 4：项目方案

- AgentVersion 匹配
- 项目能力绑定
- ProjectSolution Revision
- 兼容性分析
- Project Compiler 和 ProjectRelease

### 阶段 5：反馈学习

- 保存用户保留、替换和拒绝原因。
- 保存沙箱、发布和项目交付结果。
- 建立场景相关质量分。
- 在具有足够反馈数据后引入 Learning-to-Rank。

## 21. 验收条件

本设计完成实施后，系统必须能够：

1. 通过对话创建包含多个场景和多个 Workflow 的 AgentDraft。
2. 在用户批准前不生成可发布 AgentVersion。
3. 对同一已批准输入生成相同 Agent 发布包 Hash。
4. 发布不可变 AgentVersion，并展示能力、场景、成熟度和证据。
5. 通过项目需求从已发布 AgentVersion 中生成可解释候选。
6. 创建引用固定 AgentVersion 的 ProjectSolution。
7. 在不修改 Agent 母版本的前提下增加项目配置和项目专属能力。
8. 将项目中的通用需求生成可审查的 EvolutionProposal。
9. 从 AgentVersion 或 ProjectRelease 的 Entrypoint 启动可恢复运行。
10. 对所有算法、编译、发布和运行关键环节输出可量化评测报告。

## 22. 风险与缓解

### 22.1 领域对象过多导致第一阶段过重

缓解：先完成公共契约、Agent 编排和 Agent Compiler；资产和项目能力按后续阶段交付。

### 22.2 业务能力树由模型自由生成而失控

缓解：引入领域分类体系、唯一性和粒度规则、历史资产检索及人工确认。

### 22.3 计划预览和最终编译结果不一致

缓解：模板和动态组合在预览期同时参与；编译不得静默改变已批准拓扑，只能返回编译失败或要求新 Revision。

### 22.4 编译器和运行时语义漂移

缓解：发布期和运行期共享相同版本的 GraphValidator、ExecutionPlanCompiler 和语义测试集，并把 compiler version 写入发布包。

### 22.5 线上反馈污染排序

缓解：反馈记录场景、需求、用户操作和最终结果；只有满足最低样本量和质量要求后才进入排序分数。

## 23. 最终结论

当前 V2 不需要推翻。Requirement Ledger、Capability Catalog、RiskEvaluator、Beam Search、WorkflowGraph、GraphValidator、ExecutionPlanCompiler、Runtime Compiler、Capability Package Lock 和 EvaluationEngine 应保留为共享内核。

需要新增的是：

- Agent 编排、Agent 资产、项目方案三个领域算法模块。
- AgentDraft、AgentVersion、ProjectSolution 和 EvolutionProposal 领域对象。
- 后端 Agent Compiler Worker 和 Project Compiler。
- 多工作流发布包、依赖锁、证据和版本兼容体系。
- 覆盖离线算法精度、编译确定性、发布安全和运行恢复的测试程序。

这一边界保证算法可以持续提高推荐和规划精度，同时后端仍然掌握批准、编译、版本、发布和执行安全。
