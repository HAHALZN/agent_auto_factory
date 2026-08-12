# 需求提取与图确认实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use `subagent-driven-development` or `executing-plans`. This plan stabilizes session/graph contracts before progress streaming work starts.

**Goal:** 稳定提取用户明确列出的论文业务步骤，生成初始 V4 图候选，并在一次确认事务中形成正式 Workflow Draft。

**Architecture:** Model extractor 和 deterministic fallback 都产生 `goal.steps`；Stage-first planner 以这些步骤生成候选图。方案确认在 Algorithm 的一个数据库事务中确认 pending patch、生成 draft、清理 candidate 并记录 planning feedback。

**Tech Stack:** Pydantic contracts、Algorithm orchestrator、SQLAlchemy async、V4 graph repository、pytest、Pinia/Vitest。

## Global Constraints

- 只提取用户显式列出的步骤，不推测未出现的业务阶段。
- “论文存储”不等于明确的最终输出字段，仍允许系统询问 `output.fields`。
- graph patch 已确认但 session 未生成 draft 的半完成状态不可提交。
- 前端首次方案确认只调用 `/solution/confirm`。

---

### Task 1: 锁定中文步骤提取

**Files:**
- Modify: `algorithm/core/src/algorithm_core/v2_orchestrator.py:73-145`
- Modify: `algorithm/services/algorithm_api/src/algorithm_api/v2_extractor.py:25-60`
- Test: `algorithm/tests/test_v2_orchestrator.py`

**Interfaces:**
- Produces: `_explicit_business_steps(message: str) -> list[str]`。
- Produces: `RequirementFact(key="goal.steps", value_type="string_list", status="confirmed")`。

- [ ] 保留精确回归原句：“你好，我想创建一个论文分析的流程，包括论文爬取，论文理解，论文存储”。
- [ ] 断言 `goal.business_outcome == "论文分析的流程"`，`goal.steps == ["论文爬取", "论文理解", "论文存储"]`。
- [ ] 增加“我想创建论文分析流程”测试，断言没有 `goal.steps`，防止猜测。
- [ ] 增加已有 goal 的后续消息“步骤为 A、B、C”测试，只新增 steps、不重写 goal。
- [ ] Model prompt 明确 list syntax、ordered string_list 和“不生成 capability ID/技术节点”。
- [ ] 运行 `uv run pytest algorithm/tests/test_v2_orchestrator.py -q`。

### Task 2: 让预览和图编译保持有序步骤

**Files:**
- Modify: `algorithm/core/src/algorithm_core/v2_presenter.py`
- Modify: `algorithm/core/src/algorithm_core/stage_planning.py`
- Modify: `algorithm/core/src/algorithm_core/v2_planning.py`
- Test: `algorithm/tests/test_v2_planning.py`

**Interfaces:**
- Consumes: active fact `goal.steps`，支持 string list 和带 `id/description/depends_on` 的 object list。
- Produces: PlanReview items 与 V4 business stage graph 顺序一致。

- [ ] 测试 string list 生成三个 plan items，标题顺序完全匹配输入。
- [ ] 测试串行依赖 `step-2 -> step-1`、`step-3 -> step-2`。
- [ ] 保留 object list 的并行依赖和显式 join 测试，不因中文快捷解析退化。
- [ ] 断言缺少 `output.fields` 时 review 可展示步骤但仍包含 pending decision。
- [ ] 运行 `uv run pytest algorithm/tests/test_v2_planning.py -q`。

### Task 3: 生成初始 V4 graph candidate

**Files:**
- Modify: `algorithm/services/algorithm_api/src/algorithm_api/main.py:103-145,568-619`
- Verify: `algorithm/services/algorithm_api/src/algorithm_api/v4_graph_repository.py`
- Test: Create `algorithm/tests/test_agent_session_api.py`

**Interfaces:**
- Produces: `_attach_initial_graph_candidate(session, view, message_id) -> AgentSessionView`。
- Produces: `view.graph_candidate.pending_patch` 和 candidate V4 graph。

- [ ] API 测试创建含 goal+steps 的 session，断言 candidate graph 包含三个业务阶段。
- [ ] 测试没有 goal 时不创建 candidate。
- [ ] 测试重复相同 message/client session 返回同一 session，不创建第二个 patch。
- [ ] 测试已有 revision 更新需求时使用 `reverse_patch_operations`，图已相同时不创建空 patch。
- [ ] 运行 `uv run pytest algorithm/tests/test_agent_session_api.py -q`。

### Task 4: 原子确认 candidate 与 solution

**Files:**
- Modify: `algorithm/services/algorithm_api/src/algorithm_api/main.py:148-184,724-762`
- Modify: `frontend/console/src/stores/agent-creation.ts:134-148`
- Test: `algorithm/tests/test_agent_session_api.py`
- Test: `frontend/console/tests/agent-creation-store.test.ts`

**Interfaces:**
- Produces: `_persist_confirmed_solution(...) -> AgentSessionView`。
- Consumes: `ConfirmAgentSolutionRequest(solution_id, requirement_revision)`。

- [ ] 后端成功测试断言 patch status confirmed、session solution confirmed、draft 非空、graph_candidate 为 null、feedback 仅一条。
- [ ] 模拟 `GraphRevisionRepository.confirm` 冲突，断言 HTTP 409 且 transaction rollback：patch/session/feedback 均未改变。
- [ ] 模拟 repository save 或 feedback 写入失败，断言整个事务回滚。
- [ ] 前端 store 测试断言 `confirmPlan()` 只调用一次 `/solution/confirm`，不调用 `/graph-patches/.../confirm`。
- [ ] 前端失败测试断言原 session/candidate 保留且可重试。
- [ ] 运行 `uv run pytest algorithm/tests/test_agent_session_api.py -q` 和 `npm run test -- agent-creation-store.test.ts`。

### Task 5: 合同与回归

**Files:**
- Verify/Modify: `contracts/python/agent_contracts/src/agent_contracts/v2.py`
- Verify/Modify: `contracts/schemas/agent-session.v2.json`
- Test: `contracts/tests/test_v2_contracts.py`

- [ ] 断言 `AgentSessionView.graph_candidate` 为 nullable `GraphCandidateView`。
- [ ] 运行 `uv run python -m backend.scripts.export_contracts` 更新 schema/OpenAPI。
- [ ] 运行 `uv run python -m backend.scripts.export_contracts --check`，确认无漂移。
- [ ] 运行 `uv run pytest contracts/tests/test_v2_contracts.py algorithm/tests/test_v2_orchestrator.py algorithm/tests/test_v2_planning.py algorithm/tests/test_agent_session_api.py -q`。

## Completion Criteria

- 原句稳定产生三个有序步骤和三阶段 candidate。
- 输出字段仍按事实缺失进行澄清。
- 一次 solution confirm 原子生成正式 draft 并清除 candidate。
- 失败路径不留下半确认状态。
