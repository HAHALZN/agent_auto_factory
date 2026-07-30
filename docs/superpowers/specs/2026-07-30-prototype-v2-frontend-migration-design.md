# PAMI 原型外壳与 V2 数据适配迁移设计

## 1. 目标

以 `~/workspace/producprototype` 的 `origin/v1.1` 前端作为唯一视觉和信息架构来源，完整迁移其页面、组件、导航和样式到当前项目。迁移后不保留旧 V2 前端入口，但继续使用当前 V2 的真实对话、规划、Graph IR、沙箱、发布和运行接口。

本期形成以下产品边界：

- Agent 创建主链路全部使用真实 V2 数据。
- 项目、模板、Agent 列表、能力中心、版本历史和历史运行记录等尚无对应 V2 接口的页面保留原型 Mock 数据。
- Mock 数据与真实 V2 资产明确隔离，不能伪造真实发布、执行或持久化结果。
- 不修改算法、后端、数据库和运行时协议。
- 不维护新旧两套前端，也不提供旧页面回退开关。

## 2. 已选择的迁移方式

采用“原型外壳重建 + V2 数据适配层”。不直接把原型的 `setTimeout`、`mock/data.js` 和本地发布状态复制进真实创建链路，也不在旧 V2 页面上逐步改皮肤。

```text
PAMI 原型外壳
        ↓
Frontend Adapter / Pinia Stores
        ↓
现有 V2 API、SSE、Graph IR、Sandbox、Release、Runtime
```

原型负责产品外观、页面结构和交互形式；适配层负责把真实 V2 状态投影为界面模型；现有服务继续拥有业务事实和执行状态。

## 3. 总体架构

```text
PAMI 原型外壳
├── 固定侧边栏
├── 欢迎创建页
├── 对话构建工作区
├── Workflow 面板
├── 测试抽屉
├── 我的 Agent
├── 项目
├── Agent 模板
├── 能力中心
├── 版本历史
└── 运行记录
          │
          ▼
前端数据适配层
├── AgentCreationStore
├── WorkflowGraphAdapter
├── SandboxAdapter
├── ReleaseAdapter
├── RuntimeEventAdapter
└── MockAssetStore
          │
          ▼
现有 V2 服务
├── SSE 对话
├── Requirement Context
├── Agent Plan Review
├── Workflow Draft / Graph IR
├── Sandbox Run
├── Workflow Release
└── Workflow Run Events
```

新的 `App.vue` 使用原型产品外壳并成为唯一入口。当前 `AgentCreationApp.vue` 的职责拆入页面、Store、适配器和独立组件。当前 `WorkflowDraftCanvas.vue` 由 Vue Flow 画布替换。当前 `AgentPlanReview.vue` 的数据语义保留，但展示重构为对话内计划卡片。

建议目录：

```text
src/
├── App.vue
├── api/
│   ├── client.ts
│   ├── agent-session.ts
│   ├── sandbox.ts
│   ├── release.ts
│   └── runtime.ts
├── stores/
│   ├── auth.ts
│   ├── agent-creation.ts
│   └── mock-assets.ts
├── adapters/
│   ├── plan-view.ts
│   ├── workflow-graph.ts
│   └── runtime-events.ts
├── components/
│   ├── shell/
│   ├── conversation/
│   ├── workflow/
│   ├── sandbox/
│   └── assets/
├── pages/
│   ├── AgentCreationPage.vue
│   ├── MyAgentsPage.vue
│   ├── ProjectsPage.vue
│   ├── TemplatesPage.vue
│   ├── CapabilitiesPage.vue
│   ├── VersionsPage.vue
│   └── RunRecordsPage.vue
├── mock/
│   └── assets.ts
├── types/
└── styles/
```

前端不使用 `localStorage` 或 `sessionStorage`。真实会话从服务端恢复，Mock 页面数据仅存在于当前浏览器运行内存。

## 4. 页面与数据来源

| 页面或功能 | 界面来源 | 数据来源 |
|---|---|---|
| 产品外壳与侧边栏 | producprototype v1.1 | 前端导航状态 |
| 欢迎创建页 | producprototype v1.1 | 本地输入状态 |
| 创建对话 | 原型样式重建 | V2 SSE Agent Session |
| 澄清卡片 | 原型卡片样式扩展 | `pending_decision` |
| 计划卡片 | 原型方案卡片扩展 | `solution.plan_review` |
| Workflow 面板 | 原型布局重建 | `WorkflowDraft.graph` |
| 沙箱抽屉 | 原型 TestDrawer 重建 | V2 Sandbox Run |
| 发布 | 原型顶栏操作重建 | V2 Workflow Release |
| 本次正式运行 | 原型运行状态重建 | V2 Workflow Run Events |
| 我的 Agent | producprototype v1.1 | Mock + 本次真实资产投影 |
| 项目、模板、能力中心 | producprototype v1.1 | Mock |
| 版本和历史运行记录 | producprototype v1.1 | Mock；本次真实版本和运行可追加投影 |

所有 Mock 对象必须包含 `source: "mock"`，真实对象包含 `source: "v2"`。Mock ID 使用 `mock-` 前缀，真实对象保持服务端 ID。Mock 对象不能调用 V2 发布、沙箱或运行接口。

## 5. 创建对话状态流

首次打开“新建 Agent”只显示原型欢迎页和输入框。用户发送首条需求后，页面切换为对话与 Workflow 双栏工作区。

```text
用户输入
→ POST SSE Turn
→ 显示理解、检索或规划状态
→ 流式追加助手回复
→ 更新 AgentSession
```

分析期间保留用户在输入框中继续编辑的文本，但发送操作不可用。完成后自动滚动到最新回复。SSE 完成事件是更新完整 Session 的唯一入口，流式 Token 只用于临时展示。

当 `pending_decision` 存在时，对话流插入问题卡片，展示推荐答案和自定义输入。问题未回答前不生成或更新右侧正式 Workflow。

当 `solution.plan_review` 存在时，对话流插入结构化计划卡片，展示 Agent 名称与目标、业务步骤、能力引用、输入输出、风险、限制和待确认信息。计划不可执行时不显示确认按钮；计划可执行时显示“确认创建”。确认成功后才请求服务端生成 Workflow Draft，并自动展开右侧 Workflow 面板。

后续需求变更继续通过对话提交，前端不直接修改 Graph IR 拓扑。

## 6. Workflow Graph 适配

`WorkflowGraphAdapter` 将真实 Graph IR 转换为 Vue Flow 的节点和边：

- `graph.nodes` 转为可视节点，保留稳定节点 ID、kind、能力引用、版本和 metadata。
- `graph.edges` 转为真实连线，保留条件、默认路径、并行组和标签。
- 开始、结束、能力、验证器、人工任务、路由和聚合节点采用独立视觉类型。
- 自动布局只生成初始坐标，不改变 Graph IR。
- 用户拖动节点只更新内存中的布局状态，不修改拓扑或创建后端 Revision。
- 点击节点打开信息面板，展示能力版本、输入输出、风险和元数据。
- Graph IR 转换失败时显示静态校验错误并保留原 Draft，不按照节点数组顺序伪造连线。

第一版画布是只读拓扑视图。节点增删、替换、分支和并行调整继续由对话与算法规划完成。

## 7. 沙箱、发布与运行

点击 Workflow 顶栏“运行”打开测试抽屉。测试抽屉使用真实 Sandbox Run，不保留原型的定时器模拟：

```text
输入测试数据
→ 创建 Sandbox Run
→ 展示节点执行状态
→ 展示每步输入输出字段和错误
→ 展示最终验证结果
```

关闭抽屉不取消测试；重新打开时从 Agent Session 恢复已有结果。失败节点在步骤列表中高亮，并展示服务端错误和验证信息。

沙箱通过后显示“保存并发布”。发布流程确认语义版本，调用真实 Release API，并展示不可变版本、Graph 哈希、Package 哈希和对象位置。发布失败时保留 Draft 与沙箱结果。

发布后允许启动正式运行。创建页面只展示本次运行摘要，完整轨迹进入运行记录视图。运行事件通过 EventSource 增量更新；连接中断后通过运行详情接口恢复状态，并以事件 sequence 去重。进入 `WAITING_USER` 时显示人工确认表单。

## 8. 异常与恢复

- SSE 中断：保留当前 Session、用户输入和幂等消息 ID，提供重试。
- 模型或规划失败：在对话中显示错误，不打开空画布。
- 计划不可执行：显示缺失信息，禁止确认创建。
- Graph IR 转换失败：展示静态校验错误，不创建伪图。
- 沙箱失败：定位失败节点，保留测试输入和运行结果。
- 发布失败：保留 Draft 与测试结果，允许重试。
- 正式运行断流：重新获取运行详情和缺失事件。
- Mock 操作：明确标记为演示数据，禁止触发真实高风险动作。

## 9. 迁移边界

迁移原型全部页面、组件、图标和样式，同时保留当前 TypeScript、Pinia、Vue Flow、V2 类型、API 客户端、认证和 Docker 代理配置。原型 JavaScript 组件在迁入时转换为 TypeScript。

替换或删除旧前端页面实现：

- `AgentCreationApp.vue`
- `WorkflowDraftCanvas.vue`
- 旧 V2 页面级样式
- 页面外独立计划展示位置
- 固定展示的七阶段顶部进度条

本期不新增项目、模板、Agent 资产和历史记录的后端接口，不修改算法服务、控制面、Runtime 或数据库结构。

## 10. 测试设计

组件与 Store 测试覆盖：

- 欢迎页到双栏创建工作区切换。
- SSE 流式文字、阶段和重试状态。
- 澄清问题卡片及自定义答案。
- 计划确认前画布不出现。
- 确认后 Graph IR 正确映射节点与边。
- 条件边、并行边和人工节点的视觉映射。
- 节点点击、拖动和信息面板。
- 沙箱抽屉中的成功、失败和验证错误。
- Release 创建和运行事件展示。
- Mock 与真实资产隔离。

端到端测试覆盖：

```text
登录
→ 输入需求
→ 回答澄清
→ 确认计划
→ 查看 Workflow
→ 运行沙箱
→ 创建 Release
→ 启动正式运行
→ 查看运行事件
```

同时验证原型迁入的所有导航页面可以打开并正确显示演示数据标识。

## 11. 验收标准

- 页面视觉结构和主要交互与 `producprototype origin/v1.1` 一致。
- 当前旧 V2 页面不再出现，也不存在旧界面入口。
- 创建对话使用真实 SSE，结构化计划在对话中展示。
- 计划确认前右侧不显示正式 Workflow。
- 确认后右侧按照 Graph IR 的真实节点与边展示流程。
- 沙箱、发布和正式运行全部调用真实接口，不使用定时器模拟。
- 项目、模板等未接后端页面保持完整原型效果，并明确显示演示数据。
- TypeScript 类型检查、组件测试、端到端测试和生产构建通过。
- 最终执行 `docker compose up -d --build web`，验证生产 Web 容器和代理链路。

## 12. 非目标

- 不为项目、模板、Agent 资产管理新增后端 CRUD。
- 不允许画布直接修改 Graph IR 拓扑。
- 不实现旧界面兼容或特性开关。
- 不把 Mock 发布、测试和运行结果写入真实 V2 服务。
- 不调整算法规划、Graph IR 契约和 Runtime 执行语义。
