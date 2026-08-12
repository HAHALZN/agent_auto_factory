# Top-down V5 多计划并发实施设计

## 1. 目标

将当前 V2/V4 混合实现迁移为自顶向下、人工优先、契约优先、能力后绑定的 V5 工作流平台，并把工作拆分为九份可独立执行的实施计划。实施必须先冻结公共合同、数据库结构、生成物和重置机制，再按依赖关系并发推进，避免多个分支反复修改同一批 Pydantic 类型、ORM 模型、Alembic 迁移和生成文件。

本设计是 V5 实施编排的权威入口。目标领域架构仍以 [`docs/architecture/top-down-workflow-architecture.md`](../../architecture/top-down-workflow-architecture.md) 为准。

## 2. 非目标

- 不在本设计中实现任何 V5 代码。
- 不允许九个计划同时开工。
- 不允许下游计划自行修改已冻结的公共合同或数据库结构。
- 不保留 V2/V4 Run 的运行兼容层，也不为旧数据编写长期迁移适配器。
- 不在全人工里程碑完成前把自动 Provider 接入生产执行路径。
- 不把 Process Capture 数据自动视为 Gold Dataset。

## 3. 决策

采用“严格 Foundation 冻结 + 波次分支”组织方式：

1. P1 是唯一前置阻塞计划，也是唯一可以建立和修改 V5 公共合同、数据库骨架、迁移 head、OpenAPI 和生成类型的计划。
2. P1 形成 Foundation Commit 后，P2-P5 必须从同一个 Foundation Commit 创建分支。
3. P2-P5 只通过冻结合同和共享 Fixture 协作，不直接依赖其他并行分支尚未合并的代码。
4. P6 在后端 API 合同稳定后开发；P7 串行完成首个全人工产品里程碑和 V5 切换。
5. P8 建立自动 Provider 解析与运行时治理；P9 合并 Process Capture、Dataset 治理和渐进自动化，但使用内部依赖门避免过早启用 Assisted/Shadow。

未采用的方案：

- Foundation 冻结后允许普通 RFC 持续回补合同。该方案会造成执行线反复 rebase，削弱冻结价值。
- 按产品功能纵向切片。该方案会让多个分支同时修改合同、ORM、迁移和生成文件，冲突面不可控。

## 4. 九个计划

### P1：V5 契约、数据库骨架与数据重置

唯一前置阻塞计划，负责：

- `WorkflowGraphV5`、`StageDefinition`、`StageFlowSpec`、`ActionContract`。
- `ExecutionBindingProposal`、`ExecutionPlanSnapshot`、`ActionExecution`。
- 独立 Capability、Provider、Binding、Executor 和 Human Template 合同。
- Control DB 与 Algorithm DB 的基础表、索引、约束和 RLS。
- `/api/v5` OpenAPI 骨架、JSON Schema 和生成的 TypeScript 类型。
- 公共错误分类、事件名称和状态枚举。
- `v5-data-reset`、非生产维护窗口保护和 V2/V4 Run 明确拒绝。
- 删除 `CapabilitySpec.provider` 和旧迁移适配器。

稳定产物是 Foundation Commit、冻结 hash 清单、Fixture 格式及 Foundation Fixture manifest。

### P2：对话建图、StageFlow 与 Patch

负责 Stage-first 业务建图、Action Contract 精化、`default_action`、`WorkflowPatch`、`StageFlowPatch`、Schema/Semantic Validator、Candidate Graph、diff、确认和不可变 Revision。

Planner 不得查询 Capability Catalog，Catalog 内容不得影响 Stage/Action 业务拓扑。未确认 Patch 不得修改正式 Revision。

### P3：Human-first Build Candidate、Snapshot 与发布编译

负责 `WorkflowBuildCandidate`、默认 `HUMAN_PRIMARY` Binding、Action-scoped `HumanProviderTemplate`、Action 级 `ExecutionPlanSnapshot`、Release Review、Build Candidate 确认和全人工发布校验。

编译器只接受已确认 Workflow Revision 和 Build Candidate 的 ID 与内容 hash。Snapshot 不得包含开放 Catalog。`HUMAN_GATE` 不得编译成 HumanProvider。

### P4：Action Runtime、Human Task 与 Checkpoint

负责 Stage/Action Runtime、`ActionExecution` 状态机、`ACTION_WORK` 与 `GATE_DECISION`、Human Task 生命周期、Action/Stage Validator、Stage Checkpoint、Invocation、幂等、审计和 Snapshot-only 恢复。

P4 使用 P1 冻结的 Snapshot 合同和静态 Snapshot Fixture 开发，不等待 P3 编译器实现；P7 再用 P3 的真实编译输出运行接缝回归。

### P5：Capability、Provider、Binding Registry 与 SDK

负责独立版本化 Registry CRUD 和状态机、Capability/Provider 装饰器、Bundle Entry Point、Executor 部署白名单、内置能力迁移和 capability-worker 的锁定执行。

Capability 语义、Provider 实现和 Executor 运行适配器必须分离。Worker 只执行 Snapshot 锁定的 `executor_ref`，不得读取开放 Catalog 选择执行对象。

### P6：V5 控制台与用户交互

负责 V5 Stage 画布、Stage Inspector 内部 ActionFlow、Patch 候选 diff、Action Contract Inspector、覆盖状态徽标、Build Candidate/Binding Review、两类 Human Task 页面和 Runtime Debugger。

P6 可以在波次 1 后半段基于冻结类型、Fixture 和 Mock API 启动，但系统同时执行的主线不得超过四条。生成的 TypeScript 合同不得手工编辑。

### P7：全人工端到端集成与 V5 切换

负责按固定顺序合并 P2-P6、修复合同与事件接缝、更新 Compose/Seed/readiness/运维、执行 `v5-data-reset`、重新导出最终合同、删除旧 V2/V4 路由和脚本，并完成全人工 E2E。

P7 是唯一负责跨计划接缝修复和最终生成物更新的集成计划。P7 完成前，自动 Provider 不得进入生产路径。

### P8：Build-time Provider Resolver 与 Runtime Governance

负责 `CapabilityRequirement` 推导、Exact/Adaptable/Composable/Human Covered/Gap/Policy Blocked、`CapabilityGap` Repository、自动 Binding Proposal、发布时锁定 Adapter/Prompt/Model Route/Executor/候选顺序、Snapshot 内运行时治理、自动调用与锁定 Human fallback。

当前 Run 只能使用其 Snapshot 候选，不能访问开放 Catalog。治理拒绝不能被 Agent 或 Human fallback 绕过。

### P9：Process Capture、Dataset 与渐进自动化

负责 Process Capture 事件和指标、Reference Dataset、数据最小化/脱敏/访问控制/保留期、Stage 边界候选建议、Reference-to-Gold 复核仲裁、Offline/Shadow/Assisted/Active/Degraded/Suspended，以及 Provider 晋级和降级。

P9 包含两个内部阶段：

1. **P9A Capture Foundation：** 依赖 P4，可与 P8 并行开发事件、指标和 Reference Dataset 基础，但不得改变业务结果或自动应用 Patch。
2. **P9B Progressive Automation：** 依赖 P7、P8 和 P9A，才允许实现 Shadow、Assisted、晋级、降级和质量漂移治理。

Shadow 输出不得影响业务结果；Assisted 的最终责任仍属于人工；任何晋级或降级都创建新 Binding/Release，不修改运行中 Snapshot。

## 5. 依赖关系

```mermaid
flowchart TD
    P1["P1 Foundation"] --> P2["P2 对话建图"]
    P1 --> P3["P3 Human-first 编译"]
    P1 --> P4["P4 Action Runtime"]
    P1 --> P5["P5 Registry/SDK"]

    P2 --> P6["P6 V5 控制台"]
    P3 --> P6
    P4 --> P6

    P2 --> P7["P7 全人工 E2E 切换"]
    P3 --> P7
    P4 --> P7
    P5 --> P7
    P6 --> P7

    P5 --> P8["P8 Resolver/Governance"]
    P7 --> P8

    P4 --> P9A["P9A Capture Foundation"]
    P9A --> P9B["P9B Progressive Automation"]
    P7 --> P9B
    P8 --> P9B
```

## 6. 四个并发波次

### 波次 0：Foundation 冻结

仅执行 P1。P1 验收并生成 Foundation Commit 之前不得创建 P2-P5 的实施分支。

```text
P1
```

### 波次 1：四条并行主线

```text
Track A: P2 对话建图
Track B: P3 Human-first 编译
Track C: P4 Action Runtime
Track D: P5 Registry/SDK
```

最大并行度为四。P6 可以在波次后半段使用 Mock 提前开始，但只能在至少一条后端主线结束后占用空出的并发槽位。

### 波次 2：控制台与全人工里程碑

```text
P6 V5 控制台
  -> P7 全人工 E2E 集成与切换
```

P7 必须在 P2-P6 的实现均可合并后串行执行。

### 波次 3：自动化能力

```text
P8 Resolver/Governance ----+
                           +-> P9B Progressive Automation
P9A Capture Foundation ----+
```

P8 与 P9A 可以并行。P9B 必须等待 P7、P8 和 P9A 全部完成。

## 7. Foundation 冻结协议

P1 完成后必须生成机器可核验的冻结清单，至少包括：

```text
foundation_commit
contract_schema_hash
control_database_migration_head
algorithm_database_migration_head
openapi_schema_hash
typescript_generated_types_hash
foundation_fixture_manifest_hash
```

冻结规则：

1. P1 是唯一可以修改公共 Pydantic 合同、ORM 基础模型、Control/Algorithm 迁移骨架、OpenAPI、JSON Schema 和生成 TypeScript 的计划。
2. 两套 Alembic 迁移都必须只有一个 head；并行分支不得生成新 head。
3. P2-P5 必须验证本分支使用的冻结清单与 Foundation Commit 一致。
4. 公共事件名称、错误分类和状态枚举视同合同冻结。
5. P1 冻结 Fixture 文件格式、规范化 hash 算法和 Foundation Fixture manifest；后续计划为自己提供的 Fixture 建立独立 manifest，不得改变公共 Fixture 的字段语义。

### 冻结缺陷处理

如果 P2-P6 发现冻结合同或数据库存在阻塞缺陷：

1. 停止受影响的接缝工作并向 P1 维护者提交可复现缺陷。
2. 不得在下游创建临时公共类型、兼容字段、独立迁移或手工生成文件。
3. P1 在 Foundation 分支修复缺陷，重新运行全部 P1 验收并生成新的 Foundation Commit 和冻结清单。
4. 所有尚未合并的执行线统一 rebase 到新的 Foundation Commit 后继续。

这是一条异常修复路径，不是常规 RFC 扩展机制。

## 8. 文件所有权与协作

| 计划 | 主要所有权 |
|---|---|
| P1 | `contracts`、共享 ORM/迁移骨架、合同导出与生成脚本 |
| P2 | `algorithm/core`、`algorithm/workflow_core`、`algorithm/services/algorithm_api`、Algorithm repositories |
| P3 | `agent_compiler`、`control_api` release/build 模块、release package builder |
| P4 | `runtime_api`、Human Task repository、LangGraph runtime adapter、runtime debugger backend |
| P5 | `algorithm/capabilities`、`capability_worker`、Control Registry repositories、development import/seed |
| P6 | `frontend/console` |
| P7 | 跨模块集成、Compose、Seed、readiness、运维和最终生成物 |
| P8 | Resolver、Gap repository、Governance 和自动 Provider runtime adapters |
| P9 | Process events/metrics、Dataset governance、promotion lifecycle |

协作规则：

- 跨目录修改必须先记录其接缝目的，并优先留给目录所有者或 P7。
- P2-P5 通过合同和 Fixture 交互，不复制其他分支实现。
- P3 和 P4 必须分别能使用静态 Snapshot 输入/输出 Fixture 独立测试。
- 集成分支只修复接缝，不顺手重构其他计划负责的模块。
- 当前 README 和目标架构修改必须保留，并与本设计一起进入文档提交。

## 9. Fixture 协议

P1 定义规范化 Fixture 格式、hash 算法和 Foundation 示例。P2 至少提供：

```text
single-action-human-workflow.v5.json
multi-action-human-workflow.v5.json
human-gate-workflow.v5.json
invalid-dataflow-workflow.v5.json
```

P3 基于这些 Workflow Fixture 输出静态 Build Candidate、Release 和 Snapshot Fixture。P4 先消费符合 P1 Snapshot 合同的静态 Fixture 验证运行时，不依赖 P3 代码；P3 合并后再以真实编译输出做接缝回归。P6 使用相同 Fixture 和 Mock API；P7 用真实 API 替换 Mock 并验证 hash 与生成合同一致。

每个计划必须发布自己的 Fixture manifest。Fixture 必须包含 schema version、canonical content hash、Foundation Commit 和生成者计划，不允许以文件名隐式表达版本。

## 10. 错误与状态边界

- 跨 API 的错误分类、状态枚举和事件名称由 P1 冻结。
- 各计划可以添加模块内部错误，但不得让未冻结错误穿透公共 API。
- V2/V4 Run 必须返回明确的版本不支持错误，不能静默升级或按 V5 解释。
- `v5-data-reset` 只能在明确的非生产维护窗口运行，生产配置必须拒绝。
- `POLICY_BLOCKED` 是不可绕过的治理结果，不能降级为 Human 或 Agent fallback。
- Snapshot hash、Workflow content hash 或 Build Candidate hash 不匹配时必须拒绝发布或恢复。
- 重复人工提交、重复 Worker 消息和 Worker 重启必须通过持久化结果与幂等键避免重复推进。

## 11. 合并协议

Foundation 后的固定合并顺序为：

```text
P2 -> P3 -> P4 -> P5 -> P6 -> P7
```

每次合并必须：

1. 验证冻结清单未被该计划修改。
2. 运行该计划的聚焦测试和上一轮接缝回归。
3. 解决事件名、状态和 Snapshot 接缝，但不扩展公共合同。
4. 保持单一 Control migration head 和单一 Algorithm migration head。

P8 和 P9 按波次 3 依赖合并。P9B 只能在 P7 和 P8 均已通过验收的基础上启用。

## 12. 验证策略

### 第一级：计划聚焦验证

每份计划只运行所有权目录和公共合同的聚焦检查。计划必须列出可复制的命令、预期失败和预期通过证据。

### 第二级：顺序合并回归

每合并一个计划运行该计划回归、已合并接缝测试、合同 hash 检查和迁移 head 检查。

### 第三级：P7 全量验证

P7 负责：

- Ruff、mypy、pytest 和合同导出检查。
- 前端 typecheck、单测和 production build。
- 两套数据库从空库迁移到唯一 head。
- `v5-data-reset` 安全保护和重置结果。
- Compose 配置、Seed、readiness 和隔离环境 smoke test。
- 指定全人工 E2E。

全人工 E2E 必须覆盖：

```text
用户对话定义 Goal
-> 两个 Stage
-> 三个 Action
-> 候选图确认
-> Human-only Build Candidate
-> 发布
-> Action A 人工提交
-> Action B 返工后通过
-> Stage Checkpoint
-> HUMAN_GATE
-> Action C 人工提交
-> Final Output
```

## 13. 计划完成标准

每份后续实施计划必须独立包含：

- 目标和非目标。
- 前置依赖与冻结清单要求。
- 公共输入和输出。
- 文件所有权及禁止修改范围。
- 消费和提供的 Fixture。
- 小步、可测试的实施任务。
- 聚焦测试命令和预期结果。
- 完成标准。
- 对后续计划提供的稳定产物。
- 发现 Foundation 缺陷时的停止与上报点。

## 14. 计划文件

详细实施计划在设计确认后生成到：

```text
docs/superpowers/plans/top-down-v5/
|-- 01-v5-contracts-database-reset.md
|-- 02-stageflow-conversation-authoring.md
|-- 03-human-first-release-compiler.md
|-- 04-action-runtime-human-tasks.md
|-- 05-capability-provider-registry-sdk.md
|-- 06-v5-console.md
|-- 07-human-first-e2e-cutover.md
|-- 08-provider-resolution-governance.md
`-- 09-process-capture-progressive-automation.md
```

## 15. 旧计划处置

旧 `V4-only Agent/Human Runtime` 设计和实施计划与 V5 的 Capability/Provider 分离目标、数据库策略和发布边界冲突，直接删除，不再作为可执行历史计划保留。Git 历史仍可追溯其内容。
