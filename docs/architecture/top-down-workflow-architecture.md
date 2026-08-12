# 自顶向下、人工优先的智能体工作流目标架构

> **文档状态：** 目标架构  
> **适用范围：** Workflow 设计、能力建设、发布和运行  
> **当前实现状态：** 部分实现  
> **现状与历史实现：** [V2 架构](../v2-architecture.md)继续作为当前状态及历史实现说明；本文不表示下述对象和边界均已落地。

本文正式定义 Agent Auto Factory 的目标架构：**业务目标驱动、人工优先（Human-first）、契约优先、能力后绑定、发布时解析锁定、运行时治理选择**。产品演进顺序是**先流程化，再数字化执行，再自动化，最后智能体化**。工作流（Workflow）首先表达业务必须完成什么，再解析由谁、用什么实现；实现缺失时，系统应优先形成可治理的人工执行版本和能力缺口，而不是反向扭曲业务流程。

本文中的“必须”“不得”“只能”表示目标架构约束。当前实现与这些约束的差异记录在[当前实现映射与演进路线](#当前实现映射与演进路线)中。

## 1. 架构原则

1. **业务定义与执行实现分离。** `Goal`、`Workflow`、`Stage`、`Action` 描述业务上的 What；它们不得因当前 Catalog 中没有自动化实现而消失或改变含义。
2. **契约先于能力。** `ActionContract` 先定义输入、标准输出和验收规则，`CapabilityRequirement` 再从契约推导，Provider 最后绑定。
3. **业务成熟度与自动化程度独立。** 一个 Workflow 可以已经稳定运行并被业务验证，同时仍然完全由人执行；不得把“自动化比例”当成“流程成熟度”。
4. **HumanProvider 是首个可运行版本的基础。** 所有必经 Action 只要具有合规 HumanProvider，就可以发布全人工 Workflow；自动能力缺失同时登记 `CapabilityGap`，但不阻止该人工版本运行。
5. **Action Contract 稳定，Provider 渐进替换。** Process Capture、Assisted、Automated 和 Agentic 阶段共享同一业务输入、标准输出和验收语义。只有业务含义改变时才修改 Contract 或 Workflow。
6. **Capability 是稳定语义，Provider 是实现。** `CapabilityDefinition` 描述可复用、可版本化且与实现方式无关的能力语义；`ProviderDefinition` 描述 Function、HTTP、Model、Agent 或 Human 执行方式。
7. **Executor 是平台执行边界。** `ProviderExecutor` 是平台批准的具体运行适配器，不等同于 Provider，也不由建图 Agent 临时生成。
8. **Governance 是调用权威。** Provider 可用不代表当前调用被允许；权限、数据、风险、成本、健康状态和租户策略共同形成 `GovernanceDecision`。
9. **人工数据不是天然真值。** 人工输出首先是 `Reference Process Data`；只有经过权限、脱敏、复核、仲裁、版本和保留期治理后，才能成为 `Gold Dataset`。
10. **LLM 仅提出变更。** LLM 可以生成 `WorkflowPatch` 或 `StageFlowPatch` 候选，但不得成为图结构、发布结果、治理结论或运行权限的最终权威。
11. **发布锁定，运行选择。** 发布时解析并锁定候选执行集合及其版本和哈希；运行时只能在该锁定集合内依据治理结果选择，不得发现或生成新的执行代码。
12. **验收语义统一。** Function、HTTP、Model、Agent 和 Human 路径都必须产生同一 `ActionContract` 的标准输出，并通过同一 Action/Stage Validator。
13. **Stage 是持久化业务边界。** Stage 必须具备验收、Checkpoint、Resume、Handoff、失败隔离和审计语义；纯界面分组不得冒充 Stage。

## 2. 领域模型

### 2.1 总览

```mermaid
flowchart TD
    G["Goal"] --> W["WorkflowDefinition"]
    W --> S["Stage"]
    S --> AC["ActionContract"]
    AC --> EB["ExecutionBinding"]
    EB --> HP["HumanProviderTemplate"]
    EB --> CR["CapabilityRequirement"]
    CR --> CD["CapabilityDefinition"]
    CR -. "uncovered" .-> GAP["CapabilityGap"]
    CD --> B["CapabilityProviderBinding"]
    B --> AP["Automated Provider"]
    HP --> PE["ProviderExecutor"]
    AP --> PE
    PE --> GD["GovernanceDecision"]
    GD --> AE["ActionExecution"]
    AE --> AV["Acceptance Validator"]
    AV --> CP["Stage Checkpoint"]
```

该图表达从业务意图到可审计执行的依赖方向，不表示所有对象都在运行时创建。`ExecutionBinding` 先允许 Action 直接绑定 HumanProvider，再按需通过 `CapabilityRequirement` 绑定自动 Provider。Capability 解析主要发生于 Build-time，执行候选锁定发生于发布，Governance 和 ActionExecution 发生于 Run-time。

### 2.2 核心对象

| 对象 | 定义 | 关键约束 |
|---|---|---|
| `Goal` | 用户期望达成的最终业务结果 | 描述 Outcome，不嵌入 Provider、Prompt 或执行拓扑 |
| `WorkflowDefinition` | Stage 之间的业务拓扑及其版本化定义 | 表达顺序、并行、路由和显式人工 Gate，不绑定运行时发现结果 |
| `Stage` | 可验收、持久化、暂停恢复、Handoff 和失败隔离的业务边界 | 包含一个或多个 Action；只有具备完整 Stage 语义才可成立 |
| `ActionContract` | Stage 内必须履行的一项业务义务 | 定义输入、标准输出、验收规则、失败语义和数据分类，不指定实现 |
| `ExecutionBinding` | Action 与合规执行覆盖之间的版本化关系 | 可直接绑定 HumanProvider，或通过 Capability Binding 绑定自动 Provider；同时承载执行策略 |
| `CapabilityRequirement` | 从 Action Contract 推导出的能力需求 | 表达所需语义、契约兼容性、风险与非功能约束，不是 Capability 副本 |
| `CapabilityDefinition` | 稳定、可复用、与实现方式无关的能力语义 | 只有语义可复用、可版本化时才创建；不得为每个 Action 自动创建同名对象 |
| `ProviderDefinition` | Action 的一种执行方式 | Kind 可为 Function、HTTP、Model、Agent 或 Human；自动 Provider 通过 Capability Binding 关联 Action |
| `HumanProviderTemplate` | 异步完成 Action Contract 的人工实现模板 | 引用锁定的 Action Contract，只补充人工执行属性，不重复定义 Input、Output 或 Acceptance |
| `CapabilityProviderBinding` | Capability 与 Provider 的版本化适配关系 | 声明契约映射、Adapter、适用约束和兼容范围，可独立演进和撤销 |
| `ProviderExecutor` | 平台批准的具体执行适配器 | 负责协议、隔离、凭据注入、超时和审计；必须登记、版本化并可哈希 |
| `CapabilityGap` | 尚无合规自动能力覆盖的正式建设需求 | 可以与 HumanProvider 覆盖同时存在；记录来源 Requirement、缺失原因、期望契约、风险约束、状态和处置结果 |
| `ExecutionPlanSnapshot` | 发布时生成的不可变依赖快照 | 锁定每个 Action 的候选 Provider 集合、所有中间适配及治理策略 |
| `GovernanceDecision` | 对某次候选调用的权限、数据、风险、成本和健康判断 | 必须可审计；拒绝不得被 Agent 或 fallback 绕过 |
| `ActionExecution` | 一次 Action 从解析、执行、等待人工到验收的统一状态实体 | 自动与人工路径共享状态机；关联各次 Invocation、Human Task、Validator 和最终结果 |
| `Invocation` | 某次自动 Provider 执行及其审计记录 | 关联 Snapshot、Provider、Executor、Governance Decision、输入输出摘要和结果 |

### 2.3 Provider 与 Executor

Provider 表达“用哪一种实现完成能力”，Executor 表达“平台通过哪个受控适配器运行该实现”。二者是多对一或一对多的版本化关系，而不是同一个对象。

```text
ProviderKind
├── FUNCTION
├── HTTP
├── MODEL
├── AGENT
└── HUMAN

ProviderExecutorRegistry
├── python.async
├── python.sandbox
├── http.governed
├── model.gateway
├── agent.constrained
└── human.task-center
```

同一种 `ProviderKind` 可以对应多个 Executor。例如 FUNCTION 可以由受信任异步 Worker 或隔离 Sandbox 执行。Binding 应声明允许的 Executor 约束，发布快照必须进一步锁定实际 Executor 的标识、版本、配置哈希和制品哈希。运行时不得把同 Kind 的未锁定 Executor 当作等价替代。

`HUMAN` 是 Provider Kind，但其运行载体是受治理的任务中心。它不把人员本身注册为 Provider；具体执行者在任务领取时确定，并写入审计记录。

## 3. 状态与生命周期

### 3.1 业务成熟度与执行覆盖度

业务定义的成熟程度与自动化覆盖程度必须使用两条独立状态轴：

```text
business_maturity:
DRAFT → DEFINED → VALIDATED → OPERATIONALLY_PROVEN

execution_coverage:
HUMAN_ONLY
ASSISTED
PARTIALLY_AUTOMATED
MOSTLY_AUTOMATED
AGENTIC
POLICY_BLOCKED
```

- `business_maturity` 回答“业务义务是否描述完整、通过契约校验并经真实运行验证”。`OPERATIONALLY_PROVEN` 必须有足够的 Process Capture 证据，不能由设计者手工宣称。
- `execution_coverage` 回答“当前 Workflow Revision/Release 中，人、确定性自动化与 Agent 分别覆盖多少 Action”。它是可聚合指标，不改变 Action Contract。
- `POLICY_BLOCKED` 表示至少一个必经 Action 没有可被治理允许的执行路径；它不是自动化程度，也不得转为人工或 Agent 兜底。
- Action 级解析仍应记录 `UNRESOLVED`、`HUMAN_COVERED`、`AGENT_COVERED`、`AUTOMATION_COVERED` 等事实，Workflow 级状态由这些事实和运行数据确定。

因此一个 Workflow 可以合法处于：

```text
business_maturity = OPERATIONALLY_PROVEN
execution_coverage = HUMAN_ONLY
```

这表示流程已被真实业务验证、当前完全由人工执行；没有自动能力不代表 Workflow 不成熟或不可执行。

### 3.2 Capability 与 Provider 生命周期

```text
Capability:
DRAFT → REVIEWED → VERIFIED → DEPRECATED → RETIRED

Provider:
DRAFT → TESTED → APPROVED → ACTIVE
                       ├→ DEGRADED
                       ├→ SUSPENDED
                       └→ RETIRED
```

- Capability 的 `VERIFIED` 表示语义、契约和版本边界已验证，不代表任何 Provider 当前健康。
- Provider 必须先完成测试和批准才能进入发布候选；只有 `ACTIVE` 或策略明确允许的 `DEGRADED` Provider 可被发布锁定。
- `SUSPENDED` 和 `RETIRED` Provider 不得被新发布引用。已发布 Snapshot 遇到 Provider 被紧急停用时，Governance 必须拒绝调用，而不是忽略状态。
- Capability 的弃用不自动改变历史 Snapshot；新发布必须根据兼容与迁移策略处理。

## 4. 三个时期及权威边界

| 时期 | 负责对象 | 核心行为 | 产出与权威 |
|---|---|---|---|
| Design-time | Goal、Workflow、Stage、Action Contract | 通过对话拆解业务、提出和确认 Patch、校验业务契约 | 用户确认后的 Workflow Revision 是业务定义权威 |
| Build-time | Requirement、Capability、Binding、Provider | 匹配、适配、组合、登记 Gap、建设并验证能力 | Registry 与评审流程是能力元数据权威 |
| Run-time | Snapshot、Governance、ActionExecution、Invocation、Checkpoint | 在锁定集合中治理、选择、执行、等待人工、验收和恢复 | Snapshot 限定候选，Strategy 定义责任与 fallback，Governance 决定单次调用，Checkpoint 决定恢复位置 |

发布是 Build-time 与 Run-time 之间的强边界：发布解析已验证的 Workflow Revision，生成不可变 `ExecutionPlanSnapshot`。运行时不重新进入 Design-time 或 Build-time，也不能通过 Agent 动态修改拓扑、注册 Provider 或执行新生成代码。

## 5. 对话建图

### 5.1 标准 Authoring 链路

```text
用户自然语言
→ Authoring Agent
→ WorkflowPatch / StageFlowPatch
→ Schema Validator
→ Semantic Validator
→ Candidate Graph
→ 用户确认
→ New Workflow Revision
```

- `WorkflowPatch` 修改 Stage 级业务拓扑、Workflow Router 或显式 `HUMAN_GATE`。
- `StageFlowPatch` 修改单个 Stage 内部的 ActionFlow 和 Action Contract。
- Schema Validator 检查标识、结构、引用、契约格式和 Patch 前置版本。
- Semantic Validator 检查可达性、循环规则、输入输出可满足性、Stage 边界、验收完整性、数据与风险约束。
- Candidate Graph 是预览对象；只有用户基于明确 diff 确认后，系统才能原子提交新的不可变 Revision。

### 5.2 Authoring Agent 权限

Authoring Agent 可以：

- 拆分、增加、删除或调整 Action；
- 提出 Action Contract、Acceptance、ActionFlow 和 Stage 边界；
- 提出 Workflow 路由与显式 Human Gate；
- 解释候选图、校验错误和影响范围。

Authoring Agent 不得：

- 修改 Provider 内部参数、Prompt、模型地址、Secret 或 Executor；
- 绕过 Schema Validator、Semantic Validator 或用户确认直接提交正式图；
- 将当前 Catalog 的缺口伪装成业务步骤缺失；
- 在生产 Runtime 中修改拓扑或创建新的 Workflow Revision；
- 作出最终治理决定，或把自然语言结论直接当作执行许可。

所有 Patch 必须带 `base_revision`、规范化内容哈希和创建来源；过期 Patch 不得静默应用。确认操作必须保留候选 diff、验证结果和确认者审计信息。

## 6. Human-first 执行模型

### 6.1 HumanProviderTemplate

`HumanProviderTemplate` 引用发布时锁定的 `ActionContract`，不重复定义 Action 的 Input、Output 和 Acceptance。它只补充人工执行所需属性：

```text
task_instructions
eligible_roles
assignment_policy
output_ui_schema
SLA
escalation_policy
revision_policy
rejection_semantics
notification_policy
```

默认派发策略为 `SHARED_TASK_POOL`。后续可以按治理配置支持 `ROLE_ROUTED`、`LOAD_BALANCED` 和 `DIRECT_ASSIGNMENT`，但这些策略都不能把具体人员写入稳定的 Action Contract。

Dispatcher 根据 Workspace、角色、权限、负载、冲突规则和任务状态决定具体人员。Agent 只能返回 `DELEGATION_REQUIRED` 和结构化任务请求；它不得自行指派人员、绕过 Dispatcher，或把任务发送给没有权限的外部身份。

### 6.2 统一 ActionExecution 状态

自动与人工路径共享同一个 `ActionExecution` 状态实体，主路径为：

```text
PENDING
→ RESOLVING
→ RUNNING
→ WAITING_FOR_HUMAN
→ VALIDATING
→ COMPLETED
```

`WAITING_FOR_HUMAN` 只在需要人工执行、复核或接管时进入；自动路径可以从 `RUNNING` 直接进入 `VALIDATING`。异常状态为：

```text
NEEDS_REVISION
FAILED
ESCALATED
CANCELLED
```

人工执行链路为：

```text
Action Input
→ 创建 Human Task
→ WAITING_FOR_HUMAN
→ 人工领取并提交
→ 相同 Acceptance Validator
├→ 通过：COMPLETED
└→ 不通过：NEEDS_REVISION / ESCALATED
```

Function、HTTP、Model、Agent 和 Human 最终都必须产生同一个 Action Standard Output。`NEEDS_REVISION` 保留已提交内容和验证错误，按 `revision_policy` 回到原任务或新修订；达到重试、SLA 或风险阈值后转入 `ESCALATED`，不得无限返工。

### 6.3 ActionExecutionStrategy

执行策略不是 Provider 类型。`ActionExecutionStrategy` 定义谁对完成负责、自动结果是否只是建议，以及失败如何转移：

| 策略 | 完成责任方 | 自动路径语义 |
|---|---|---|
| `HUMAN_PRIMARY` | HumanProvider | 人工独立完成；自动 Provider 不是必需依赖 |
| `HUMAN_ASSISTED` | HumanProvider | Function/Model/Agent 只生成建议，人工复核、修改并提交标准输出 |
| `AUTO_WITH_HUMAN_FALLBACK` | 自动 Provider，失败时转 HumanProvider | 稳定的 Function/HTTP/Model 优先，按锁定策略 fallback |
| `AGENT_WITH_HUMAN_FALLBACK` | 受约束 Agent，失败或不确定时转 HumanProvider | 仅用于需要观察、动态多步决策或工具组合的 Action |

执行策略属于 `ExecutionBinding` 并被 Release 锁定。Provider Kind 只说明实现类别，不得从 `provider_kind = HUMAN/MODEL/AGENT` 隐式推断责任、复核或 fallback 语义。

## 7. 渐进式自动化生命周期

### 7.1 四个产品阶段

| 阶段 | 典型执行策略 | 目的 |
|---|---|---|
| Process Capture | 100% HumanProvider / `HUMAN_PRIMARY` | 先结构化真实业务流程、契约、异常和交接 |
| Assisted | `HUMAN_ASSISTED` | 用 Function/Model 建议降低人工操作量并收集差异反馈 |
| Automated | `AUTO_WITH_HUMAN_FALLBACK` | 自动执行稳定、可评估的 Action，同时保留人工恢复路径 |
| Agentic | `AGENT_WITH_HUMAN_FALLBACK` | 仅让部分复杂 Action 处理动态、多步、依赖观察的任务 |

以“获得相关论文”Action 为例：

```text
Process Capture: HumanProvider
Assisted:        Model suggestion → HumanProvider
Automated:       HTTPProvider → Human fallback
Agentic:         AgentProvider → Human fallback
```

整个演进过程中默认保持稳定：

```text
Action Contract
Input
Output
Acceptance
Workflow Topology
```

只有业务义务、业务数据或验收含义发生变化时，才修改 Action Contract 或 Workflow；单纯替换 Provider 或调整执行策略只产生新的 Execution Binding 和 Release。

### 7.2 自动化晋级机制

HumanProvider 不能因为出现一个自动能力就被直接替换。自动化晋级必须经过以下可审计步骤：

1. 从人工执行记录形成版本化 `Reference Dataset`，保留来源、Contract 版本和适用范围。
2. 对敏感数据执行授权、最小化、脱敏、访问控制和保留期治理。
3. 对关键样本进行复核或仲裁，形成有质量声明的 `Gold Dataset`；未经复核的数据仍只是 Reference Data。
4. 自动 Provider 在锁定数据集上进行离线质量、可靠性、成本、延迟与安全评估。
5. 进入 `SHADOW` 模式：读取相同输入但不影响业务结果，与 HumanProvider 最终输出比较。
6. 达到预设门槛后进入 Assisted，由人工保持完成责任并审查自动建议。
7. 持续稳定后转为自动优先，并继续保留 Human fallback、监控和回退条件。
8. 只有确实需要动态多步决策、观察或工具组合时，才评审升级为受约束 Agent Provider。

每次晋级都必须形成新版本 Binding/Release；不得原地改变运行中 Snapshot 的策略。质量下降、分布漂移、治理变化或异常率超限时，应自动降级到 Assisted 或 Human-primary，而不是继续扩大自动化权限。

## 8. Process Capture 与业务发现

### 8.1 采集范围与数据治理

Human-first Workflow 应以结构化事件记录：

- Action 输入和最终标准输出；
- 人工修改过程，以及自动建议与人工最终结果的差异；
- 实际工作时间、排队/等待时间和端到端耗时；
- 返工次数、验证错误和拒绝原因；
- 异常类型、无法处理原因与降级路径；
- 使用的证据及其可追溯引用；
- Handoff、Escalation 和中断位置；
- 对应的 Workflow、Stage、Action Contract、Template 和 Snapshot 版本。

这些事件用于完善 Acceptance Criteria、发现边界案例、建立评估集和 SLA、判断哪些 Action 适合自动化，以及识别真实 Stage 边界。它们默认是受治理的 Process Data，不自动进入训练集，也不自动等于正确答案。

### 8.2 Stage 候选识别

以下运行信号表明一组 Action 可能应提升为独立 Stage：

```text
跨团队交接
固定人工确认点
长时间等待
结果被反复复用
后续失败时不重做前序步骤
需要独立权限或审计边界
```

Authoring Agent 可以基于聚合、脱敏的运行数据提出 `StageFlowPatch` 或 `WorkflowPatch`，说明证据与影响范围；它必须经过相同的 Schema/Semantic Validator 和用户确认，不能自动改变正式 Workflow。

### 8.3 成熟度与覆盖度指标

建议按 Workflow、Stage 和 Action 分层统计：

- Action Contract 完整率；
- Human-only Action 比例，以及 Assisted/Automated/Agentic 覆盖率；
- 人工等待时间、实际工作时间和端到端 SLA；
- 首次验收通过率、返工率和升级率；
- 自动 Provider 与人工最终结果的一致率及分歧类型；
- Human fallback 触发率与触发原因；
- 每个 Action 的质量、成本、延迟和可靠性；
- Handoff 次数、Checkpoint 复用率和恢复成功率。

指标必须按 Contract、Binding、Provider 和 Dataset 版本切分，避免把不同业务定义或实现版本混为一个趋势。业务成熟度的提升以真实运行证据为依据；自动化覆盖率提高本身不能证明业务更成熟。

## 9. 能力解析与缺口

### 9.1 Build-time 解析结果

```text
Capability Requirement
├── EXACT_MATCH    → Direct Binding
├── ADAPTABLE      → Adapter + Binding
├── COMPOSABLE     → Constrained Agent Provider
├── HUMAN_COVERED  → Human Provider
├── GAP            → Capability Gap
└── POLICY_BLOCKED → Blocked; no fallback is permitted
```

| 结果 | 含义 | 发布行为 |
|---|---|---|
| `EXACT_MATCH` | 已验证 Capability 与 Action Contract 直接兼容 | 锁定 Binding 与合规 Provider 候选 |
| `ADAPTABLE` | 语义兼容，但需要确定性输入/输出适配 | 锁定 Adapter、Binding 及其版本和哈希 |
| `COMPOSABLE` | 可由受约束 Agent 使用已批准工具组合完成 | 锁定 Agent Prompt、Model Route、工具白名单、深度和预算 |
| `HUMAN_COVERED` | 无合适自动路径或业务明确要求人工完成 | 锁定 Human Provider Template 与验收规则 |
| `GAP` | 尚无合规自动能力覆盖 | 持久化 Capability Gap；若已有合规 HumanProvider，人工版仍可发布 |
| `POLICY_BLOCKED` | 候选实现违反强治理约束 | 阻断发布或该 Action；不得通过 Human/Agent fallback 绕过 |

### 9.2 解析规则

1. Resolver 以 `ActionContract` 和 `CapabilityRequirement` 为输入，不以 Action 名称做隐式等价判断。
2. 不为每个 Action 自动创建同名 Capability。只有能力语义稳定、可复用、可独立版本化时，才进入 Capability Registry。
3. Adapter 必须是确定性、版本化、可测试的已批准制品；不得由运行时 LLM 临时生成。
4. Constrained Agent 只是受控 Provider：它只能使用发布锁定的工具白名单、Prompt、Model Route、委派深度和预算。
5. 没有 Capability 时，Human Provider 可以直接覆盖 Action Contract；此路径无需制造一个虚假的 Human Capability。
6. `NO_CAPABILITY` 表示没有合规自动实现，可以同时存在 HumanProvider 覆盖和 Capability Gap；`POLICY_BLOCKED` 表示治理禁止某条执行路径，不得通过 Human 或 Agent 绕过。
7. `CapabilityGap` 必须可追溯到 Workflow Revision、Stage、Action、Requirement 和解析报告，并拥有独立的去重、优先级、Owner 与生命周期。自动能力建成后关闭 Gap，但不自动替换 HumanProvider 或改变执行策略。
8. 正在运行的任务不能动态生成、注册并执行新代码。新的 Provider 必须经过 Build-time 测试、审批、晋级评估和重新发布，才能进入后续 Snapshot。

## 10. 发布与运行

### 10.1 发布生成 ExecutionPlanSnapshot

发布必须以已确认且验证通过的 Workflow Revision 为输入。每个 Action 的 Snapshot 至少锁定：

- Action Contract、Execution Binding 和 ActionExecutionStrategy；
- Action 与 Capability Binding（如有）；
- Capability、Provider、Executor 的标识、版本和内容哈希；
- 输入/输出 Adapter 及其版本和哈希；
- Agent 或 Model Provider 使用的 Prompt；
- Model Route，包括允许的模型集合和网关策略版本；
- Governance Policy 版本及哈希；
- Human Provider Template、Dispatcher 策略和合格角色；
- 候选顺序、fallback 规则、超时、重试、成本和委派上限；
- Action/Stage Validator 及其版本和哈希。

每个必经 Action 必须至少具有一个合规执行覆盖，HumanProvider 可以是唯一 Provider。没有自动能力时应同时登记 `CapabilityGap`，但只要 HumanProvider 合规且策略未阻断，不能因此拒绝人工版发布。`HUMAN_GATE` 仅在业务确实需要审批、授权或选择时存在；全人工 Workflow 的普通 Action 仍使用 HumanProvider，不得全部改造成 Gate。

Snapshot 必须不可变、可寻址、可审计，并与 Workflow Release 哈希绑定。发布校验失败、必经 Action 完全无覆盖，或存在作用于所有允许路径的未处置 `POLICY_BLOCKED` 时，不得生成可运行 Release。

### 10.2 运行时选择与执行

```mermaid
flowchart LR
    S["ExecutionPlanSnapshot"] --> C["Locked provider candidates"]
    C --> G["Governance evaluation"]
    G -->|allowed| P["Select provider by ActionExecutionStrategy"]
    G -->|all rejected| F["Policy-defined failure"]
    P --> AE["ActionExecution"]
    AE --> I["Provider invocation or Human Task"]
    I -->|provider failure| N["Next locked candidate or HumanProvider"]
    N --> G
    I -->|result| V["Action Validator"]
    V -->|accepted| SV["Stage Validator"]
    V -->|rejected| N
    SV --> CP["Stage Checkpoint"]
```

运行时只能：

- 在 Snapshot 锁定的 Provider 集合内选择；
- 根据当前健康、调用者权限、数据策略、风险和剩余预算重新治理；
- 自动 Provider 失败、不确定或需要人工复核后，按锁定的 `ActionExecutionStrategy` 尝试下一个候选或进入 HumanProvider；
- HumanProvider 是唯一覆盖时，直接按锁定模板和 Dispatcher 策略派发 Human Task；
- 让所有路径通过相同的 Action Validator 和 Stage Validator；
- 在 Stage 完成时原子持久化 Checkpoint、输出引用和审计事件。

运行时不得扩大候选集合、修改 Adapter/Prompt/Model Route、放宽 Governance Policy，或把“Provider 不健康”解释为创建新实现的许可。恢复执行必须继续使用原 Snapshot；若紧急策略使所有候选不可调用，应安全暂停或失败，并由新 Release 处理结构性变更。

### 10.3 ActionExecution、Invocation 与幂等

每个 ActionExecution 至少关联 `run_id`、`stage_id`、`action_id`、`snapshot_id`、策略、当前状态、Human Task（如有）和最终验收结果。每次自动 Invocation 还要关联候选序号、Provider/Executor 哈希、Governance Decision、attempt 和幂等键。自动结果、人工提交和验证结果都必须先持久化再推进状态；恢复时重放已提交结果，不重复产生外部副作用。

## 11. Human 与 Stage 边界

### 11.1 两种人工语义

| 对象 | 语义 | 图上可见性 | 完成后流向 |
|---|---|---|---|
| `HumanProviderTemplate` | 完成某个 Action 标准输出的人工实现或兜底 | 不作为业务拓扑节点；属于 Action 的执行候选 | 返回同一 Action Validator |
| `HUMAN_GATE` | 业务显式要求的审批、授权或选择 | 是 Workflow 中明确可见的节点 | 依据决定进入相应业务分支 |

不得用 Human Provider 隐藏本应被业务看见的审批，也不得为了人工兜底给 Workflow 增加虚假的审批节点。具体人员分配属于任务中心运行数据，不属于 Workflow Definition。

```text
HumanProvider = 完成业务工作
HUMAN_GATE    = 决定流程是否继续
```

### 11.2 Stage 成立条件

一个 Stage 只有同时具备以下语义时才能成为 Runtime 边界：

- 明确的输入和输出契约；
- Stage 完成条件和验收条件；
- 持久化 Checkpoint；
- Pause/Resume 协议；
- Handoff 与责任转移协议；
- 失败隔离与传播策略；
- 完整审计边界；
- 已提交输出的重放、失效和重新执行策略。

Stage 内部可以包含多个 Action 及其 `ActionFlow`。Action 负责最小业务义务和能力绑定，Stage 负责事务性业务里程碑；二者不得长期由同一个模型对象混合承担。

仅用于画布折叠、泳道或视觉整理的分组统一称为 `GraphGroup`。`GraphGroup` 不参与 Runtime 编译，不拥有 Checkpoint、Provider、重试或治理语义。

## 12. 不变量与验证要求

目标实现至少必须持续验证以下不变量：

1. 每个必经 Action 都有 `VALIDATED` 的 Action Contract，且在 Snapshot 中至少拥有一个合规覆盖；HumanProvider 可以是唯一覆盖。
2. Action 的标准输出能满足后继 Action 或 Stage 的声明输入；所有映射均显式且版本化。
3. 每个 Snapshot 引用的 Capability、Binding、Provider、Executor、Adapter、Prompt、Policy 和 Validator 都可按哈希定位。
4. Runtime 产生的 Invocation 只能引用该 Run 的 Snapshot 中已锁定候选。
5. Governance 的拒绝优先于排序、fallback、Agent 委派和人工路径。
6. Human、Agent 和 Automation 的输出遵循同一验收契约。
7. Stage Checkpoint 只在 Stage Validator 成功后提交，并足以无副作用地恢复或重放。
8. Authoring Patch 未经验证和用户确认，不得产生新的正式 Workflow Revision。
9. `GraphGroup` 不得出现在执行计划中；`HUMAN_GATE` 与 Human Provider 不得互相替代。
10. 当前 Run 不得引用其 Release 创建之后新增的 Provider 或代码制品。
11. Capability Gap 可以与 HumanProvider 覆盖并存；Gap 的存在不能使已合规的全人工 Release 失效。
12. 人工执行记录默认只是 Reference Process Data；没有明确治理和复核流程时不得标记为 Gold Dataset。

## 13. 当前实现映射与演进路线

### 13.1 已有基础

当前代码已经提供了目标架构的部分基础：

- `StageFirstPlanner` 从 Requirement 的业务步骤生成拓扑，不查询 Catalog，实现了业务优先建图。
- `BusinessStageSpec` 已包含目标、输入/输出 Schema、Acceptance、执行策略和 Human fallback 模板。
- `StageProviderResolver` 已支持直接能力候选、Constrained Agent 和 Human fallback 所需的解析路径，并在候选筛选中应用权限、数据、风险与成本约束。
- Human Task 已具备派发、暂停、领取、提交、验证和恢复链路。
- 当前执行策略已具备 `AUTO_WITH_HUMAN_FALLBACK` 基础语义。
- Constrained Agent 已能通过 Runtime 发起 Human delegation，Provider 尝试与结果进入审计记录。
- Graph Patch 已具备候选图、Schema/图验证、显式确认和新 Revision 提交的基础机制。

这些能力证明演进方向可行，但不等于本文定义的发布边界和领域对象已经完整实现。

### 13.2 当前差距

| 差距 | 当前影响 | 目标状态 |
|---|---|---|
| `BusinessStageSpec` 同时承担 Stage 和 Action 职责 | Stage 边界与最小能力绑定单位混合 | 独立 `ActionContract`，Stage 持有 ActionFlow |
| 尚无正式 Stage 内部 ActionFlow | 一个 Stage 难以表达多个可独立解析的业务义务 | Action 可独立验收、绑定和审计 |
| `HumanTaskTemplate` 尚未成为独立版本化 HumanProvider | 人工属性、Action Contract 和 Release 锁定边界不完整 | `HumanProviderTemplate` 引用 Contract 并独立版本化 |
| 尚无统一 `ActionExecution` 与四类 Strategy | 自动尝试、人工等待、复核责任和异常状态分散 | 统一状态实体与显式 `ActionExecutionStrategy` |
| Capability、Provider 和 Package Runtime 仍耦合 | 能力语义、实现和执行适配器难以独立演进 | 分离 Definition、Binding、Provider 与 Executor Registry |
| 尚无持久化 `CapabilityGap` | 缺口只能表现为解析失败，不能进入能力建设闭环 | Gap 可追踪、去重、分派、验证并关闭 |
| 尚未完整持久化 Process Capture 与 Dataset 治理 | 缺少自动化晋级和 Stage 发现所需证据 | 版本化 Reference Dataset、Gold Dataset 和指标投影 |
| 尚无 Assisted/Shadow 晋级模式 | 自动 Provider 难以在不影响业务结果时被系统评估 | 离线评估、Shadow、Assisted、自动优先的受控晋级 |
| Resolver 候选主要在 Run-time 产生 | Release 未完整限定运行候选，审计与可重现性边界不足 | 发布生成完整不可变 Snapshot，运行仅治理和选择 |
| Graph Patch 主要修改 Stage | Action、Router、Human Gate 的编辑能力不完整 | `WorkflowPatch` 与 `StageFlowPatch` 分层覆盖目标图模型 |

### 13.3 演进顺序

1. **引入独立 `ActionContract`。** 每个现有 `BusinessStageSpec` 自动迁移为包含单个 `default_action` 的 Stage；保持现有输入、输出、Acceptance 和 Human fallback 行为兼容。
2. **提升 Human Provider。** 将现有 `HumanTaskTemplate` 提升为可版本化 `HumanProviderTemplate`，引用 Action Contract，并补齐角色、派发、SLA、升级、返工和通知策略。
3. **统一执行语义。** 引入 `ActionExecutionStrategy` 与统一 ActionExecution 状态，迁移现有自动尝试、Human Task 和 Agent delegation 事件。
4. **保证全人工可运行。** 调整发布校验、Snapshot 和 Runtime，使所有必经 Action 仅由合规 HumanProvider 覆盖时也能完整发布、运行、验收和恢复。
5. **建立学习闭环。** 持久化 Process Capture 指标、Capability Gap 与版本化 Reference Dataset，并建立脱敏、复核和 Gold Dataset 治理。
6. **拆分执行领域对象。** 分离 `CapabilityDefinition`、`ProviderDefinition`、`CapabilityProviderBinding` 与 `ProviderExecutorRegistry`；发布时生成完整 Snapshot，Runtime 仅在锁定候选内选择。
7. **增加渐进晋级。** 建立离线评估、Shadow 和 Assisted 模式，以及质量下降后的自动降级；Agent Provider 只作为确有动态多步需求的最后一级晋升。

每一步都应保留旧发布版本（Release）的可执行性，并以版本化迁移而非原地重解释历史数据。完成第七步后，本文可从“目标架构”升级为“现行架构规范”，而 [V2 架构](../v2-architecture.md)继续作为历史实现说明。

## 14. 相关设计

- [业务阶段执行设计](../business-stage-execution.md)：本文阶段运行时、人工任务、执行方失败路由和恢复协议的当前子设计。
- [V2 架构](../v2-architecture.md)：当前状态与历史执行链路说明。
- [运行时设计](../agent-auto-factory-runtime.md)：现有运行时部署和执行边界。
- [安全模型](../security-model.md)：身份、租户、数据和执行隔离要求。
