# 默认规划面板实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use `subagent-driven-development` or `executing-plans`. Preserve the established visual language and do not redesign unrelated screens.

**Goal:** 桌面创建页始终显示右侧规划区，窄屏默认收起为可访问抽屉，并在同一区域完成空态、父流程预览和正式图切换。

**Architecture:** `AgentCreationPage` 统一拥有 planning open/viewport 状态；`AgentDesignPanel` 接受 nullable session 和可选 activity label；正式图仍由 slot 提供。CSS 在 780px 断点由 grid 切换为 overlay drawer。

**Tech Stack:** Vue 3 Composition API、Pinia、vue-i18n、CSS transitions、Vitest/@vue/test-utils、Playwright。

## Global Constraints

- 未确认方案时不得显示可执行正式图。
- 空态不得创建 mock node、虚假百分比或已完成阶段。
- 窄屏不得保留两栏最小宽度导致横向滚动。
- 抽屉必须支持关闭按钮、遮罩、Escape 和焦点恢复。

---

### Task 1: 锁定桌面三态渲染

**Files:**
- Modify: `frontend/console/src/pages/AgentCreationPage.vue`
- Modify: `frontend/console/src/components/workflow/AgentDesignPanel.vue`
- Test: `frontend/console/tests/agent-creation-page.test.ts`

**Interfaces:**
- `AgentDesignPanel` consumes: `session?: AgentSessionViewV2 | null`、`activityLabel?: string`。
- `AgentCreationPage` switches to workflow slot only when `solution.status === "CONFIRMED" && draft != null`。

- [ ] 测试 `session=null` 时 workspace 含 `is-split`，planning panel 显示“正在形成业务流程”。
- [ ] 测试 READY/session 有 plan review 时显示只读 `plan-preview`，不渲染 workflow slot。
- [ ] 测试 CONFIRMED+draft 时只渲染 workflow slot，不再渲染 design panel。
- [ ] 测试传入 `activityLabel="正在提取需求"` 时 panel header/state 展示该文本；session 产生 review 后以业务状态为准。
- [ ] 运行 `npm run test -- agent-creation-page.test.ts`，确认基线缺失用例失败后再实现最小 computed/props。

### Task 2: 保持欢迎态可操作

**Files:**
- Modify: `frontend/console/src/components/conversation/ChatWorkspace.vue`
- Modify: `frontend/console/src/pages/AgentCreationPage.vue`
- Test: `frontend/console/tests/agent-creation-page.test.ts`

- [ ] 在 welcome 和 builder 两种模板都保留 planning 展开/收起按钮。
- [ ] 事件签名固定为 `toggleFeature: [event: MouseEvent]`，页面保存触发按钮引用用于焦点恢复。
- [ ] 桌面初始 `featureOpen=true`；用户手动关闭后输入框仍可提交。
- [ ] 新建会话清空 session 时右侧回到空态，不显示上一会话 review/draft。
- [ ] 运行页面组件测试和 `npm run typecheck`。

### Task 3: 实现 780px 抽屉

**Files:**
- Modify: `frontend/console/src/pages/AgentCreationPage.vue`
- Modify: `frontend/console/src/styles.css`
- Test: `frontend/console/tests/agent-creation-page.test.ts`

**Interfaces:**
- Consumes: `window.matchMedia('(max-width: 780px)')`。
- Produces: `.planning-scrim`、`.planning-drawer`、`.planning-drawer-header`。

- [ ] 在测试中 stub `matchMedia`，narrow 初始断言 `featureOpen=false` 且无 `is-split`。
- [ ] 点击 welcome toggle 后断言 drawer `role=dialog aria-modal=true` 和 scrim 可见。
- [ ] 分别测试关闭按钮、scrim、Escape；每次关闭后焦点回到打开按钮。
- [ ] media query 从 desktop 变 narrow 时关闭；从 narrow 回 desktop 时恢复默认常驻。
- [ ] CSS 让 drawer 使用 fixed/inset、受控 z-index 和独立 overflow；body/workspace 无横向滚动。
- [ ] 运行 `npm run test -- agent-creation-page.test.ts` 与 `npm run typecheck`。

### Task 4: 文案和视觉回归

**Files:**
- Modify: `frontend/console/src/i18n/locales/zh-CN.json`
- Modify: `frontend/console/src/i18n/locales/en-US.json`
- Test: `frontend/console/tests/e2e/workflow.spec.ts`

- [ ] 中英文都包含 empty objective、forming flow、expand/collapse design、drawer label 和真实 activity 文案。
- [ ] Playwright desktop 断言首次加载右侧 panel 可见且左侧 composer 可聚焦。
- [ ] Playwright 390px viewport 断言初始 drawer 关闭、页面无水平溢出、打开和 Escape 关闭成功。
- [ ] 运行 `npm run test`、`npm run typecheck`、`npm run build`。

## Completion Criteria

- 桌面从欢迎页开始常驻右侧规划区。
- 未确认与已确认视图严格互斥。
- 780px 以下无横向滚动，抽屉交互和焦点行为通过测试。
- activity label 可供真实进度流子计划接入。
