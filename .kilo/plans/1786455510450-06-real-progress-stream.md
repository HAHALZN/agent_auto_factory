# 真实阶段进度流实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use `subagent-driven-development` or `executing-plans`. Implement contract, Algorithm, Control, frontend in that order and review after each boundary.

**Goal:** 首次提交立即显示用户输入，并通过端到端 SSE 展示真实规划阶段，最终以原子 `session.completed` 落地，不再回放伪 token。

**Architecture:** Control 发 routing/catalog 阶段；Algorithm orchestrator 通过 callback 发意图、提取、规划和持久化阶段。Algorithm 内部 SSE 用 queue 驱动工作任务，Control 逐帧代理并统一 sequence，Pinia 忽略乱序事件并管理乐观 turn。

**Tech Stack:** Pydantic、FastAPI StreamingResponse、asyncio.Queue/Task、httpx streaming、Vue/Pinia、ReadableStream、pytest/Vitest/Playwright。

## Global Constraints

- HTTP 200 只表示 SSE 连接建立；业务成功必须收到 `session.completed`。
- 创建流程不发送由完整文本切片生成的 `assistant.delta`。
- progress 事件不写入业务 session events，不包含虚假百分比。
- 客户端断开必须取消下游请求；事务提交后的 completed 丢失通过幂等 ID 恢复。

---

### Task 1: 定义共享进度合同

**Files:**
- Modify: `contracts/python/agent_contracts/src/agent_contracts/v2.py`
- Modify: `contracts/python/agent_contracts/src/agent_contracts/__init__.py`
- Test: `contracts/tests/test_v2_contracts.py`
- Modify: `frontend/console/src/types.ts`

**Interfaces:**
- `AgentSessionProgressStage`: `routing | catalog_sync | intent_classification | requirement_extraction | graph_planning | session_persistence`。
- `AgentSessionStatusData(sequence: int >= 1, stage, label: str)`。
- `AgentSessionErrorData(stage: AgentSessionProgressStage | None, detail: str, retryable: bool)`。
- Frontend union: status/error/completed；保留 delta 类型仅供未来真实 token stream，不由本链路发送。

```python
class AgentSessionProgressStage(StrEnum):
    ROUTING = "routing"
    CATALOG_SYNC = "catalog_sync"
    INTENT_CLASSIFICATION = "intent_classification"
    REQUIREMENT_EXTRACTION = "requirement_extraction"
    GRAPH_PLANNING = "graph_planning"
    SESSION_PERSISTENCE = "session_persistence"


class AgentSessionStatusData(StrictModel):
    sequence: int = Field(ge=1)
    stage: AgentSessionProgressStage
    label: str = Field(min_length=1, max_length=200)


class AgentSessionErrorData(StrictModel):
    stage: AgentSessionProgressStage | None = None
    detail: str = Field(min_length=1, max_length=2_000)
    retryable: bool = True
```

- [ ] 合同测试实例化全部 stage，拒绝 sequence=0 和未知 stage。
- [ ] 合同测试 error 默认 `retryable=true`，允许 pre-stage error 的 stage=null。
- [ ] 导出三个类型并更新 `__all__`。
- [ ] 更新前端 discriminated union，使 status 必须有 sequence/stage/label，error 必须有 detail/retryable。
- [ ] 运行 `uv run pytest contracts/tests/test_v2_contracts.py -q` 和 `npm run typecheck`。

### Task 2: 给 orchestrator 增加真实回调

**Files:**
- Modify: `algorithm/core/src/algorithm_core/v2_orchestrator.py`
- Test: `algorithm/tests/test_v2_orchestrator.py`

**Interfaces:**
- `ProgressCallback = Callable[[AgentSessionProgressStage], Awaitable[None]]`。
- `create(..., progress: ProgressCallback | None = None)`。
- `turn(..., progress: ProgressCallback | None = None)`。

```python
ProgressCallback = Callable[[AgentSessionProgressStage], Awaitable[None]]


async def _report(
    progress: ProgressCallback | None,
    stage: AgentSessionProgressStage,
) -> None:
    if progress is not None:
        await progress(stage)
```

- [ ] 使用 recorder callback 测试 create 顺序：intent → requirement → graph。
- [ ] 测试 non-planning intent 不发 requirement/graph。
- [ ] 测试 callback=None 保持现有返回值和行为。
- [ ] 在 `intent_router.classify` 前 emit intent；在 `extractor.extract` 前 emit requirement；在 `_refresh` 前 emit graph。
- [ ] 不在 orchestrator 发 persistence，因为数据库提交属于 API 层。
- [ ] 运行 `uv run pytest algorithm/tests/test_v2_orchestrator.py -q`。

### Task 3: 建立 Algorithm 内部 SSE

**Files:**
- Modify: `algorithm/services/algorithm_api/src/algorithm_api/main.py`
- Create: `algorithm/services/algorithm_api/src/algorithm_api/session_stream.py`
- Test: Create `algorithm/tests/test_agent_session_progress.py`

**Interfaces:**
- Route: `POST /internal/v2/agent-session-turn-streams`，请求复用 `AgentSessionStreamRequest` 和 service auth query/header。
- Internal events: `session.status` data 只含 stage；`session.completed` 含完整 session；`session.error` 含 stage/detail/retryable。
- `iter_session_events(worker, heartbeat_seconds=15) -> AsyncIterator[str]`。

- [ ] 先把现有 create/turn 的“编排+持久化”抽成可复用内部函数，普通 JSON routes 和 stream worker 调同一函数，禁止复制业务逻辑。
- [ ] worker 的 progress callback 将 stage 放入 `asyncio.Queue`；进入 database save 前发 `session_persistence`。
- [ ] generator 并行运行 worker，按 queue 产出 status，完成后产出 completed；等待超过 15 秒产出 SSE comment `: keep-alive`。
- [ ] generator 捕获业务 HTTP 错误并产出脱敏 error；未预期错误记录 exception/request ID 后产出 retryable error。
- [ ] `CancelledError` 分支取消并 await worker，保证 SQLAlchemy context rollback/close，再重新抛出。
- [ ] 测试阶段顺序、heartbeat、异常 stage、取消 task 和 existing client_session 幂等 completed。
- [ ] 运行 `uv run pytest algorithm/tests/test_agent_session_progress.py -q`。

### Task 4: Control 鉴权代理和统一 sequence

**Files:**
- Modify: `backend/services/control_api/src/control_api/main.py:1208-1214,1411-1492`
- Create: `backend/services/control_api/src/control_api/sse.py`
- Test: Create `backend/tests/unit/test_agent_session_stream.py`

**Interfaces:**
- `parse_sse(lines: AsyncIterator[str]) -> AsyncIterator[ServerSentEvent]`，忽略 comment，保留 event/data。
- Browser status 由 Control 包装为 `AgentSessionStatusData` 并从 sequence=1 单调递增。

- [ ] 测试首次连接立即收到 `routing`，能力同步前收到 `catalog_sync`。
- [ ] 使用 mocked httpx byte stream 分帧输入 Algorithm status/completed，断言 Control 转发顺序和连续 sequence。
- [ ] Control 使用现有 service token issuer、workspace/request/business task headers 连接内部 stream。
- [ ] 下游 comment 可转发为 comment；下游 status 由 Control 添加中文 label 和统一 sequence。
- [ ] 删除 `_assistant_chunks` 在创建 stream route 的使用；completed 直接透传最终 session。
- [ ] generic exception 使用 `logger.exception` 记录 request/stage，浏览器只接收脱敏 detail。
- [ ] 浏览器断连时 httpx stream context 关闭并取消 Algorithm worker。
- [ ] 运行 `uv run pytest backend/tests/unit/test_agent_session_stream.py -q`。

### Task 5: 修复首次消息 UI 状态机

**Files:**
- Modify: `frontend/console/src/stores/agent-creation.ts`
- Modify: `frontend/console/src/pages/AgentCreationPage.vue`
- Modify: `frontend/console/src/components/conversation/ChatWorkspace.vue`
- Modify: `frontend/console/src/components/workflow/AgentDesignPanel.vue`
- Test: `frontend/console/tests/agent-creation-store.test.ts`
- Test: `frontend/console/tests/agent-creation-page.test.ts`

**Interfaces:**
- Store produces: `conversationActive = computed(() => Boolean(session || pendingUserMessage || retryEnvelope))`。
- Store state: `lastProgressSequence`，只接受更大的 status sequence。
- Panel consumes: `activityLabel=streamingStage`。

- [ ] 创建可暂停 fetch/ReadableStream，调用 `sendMessage()` 后不发送 completed；断言 conversationActive、pending user、busy 和初始 stage 已同步设置。
- [ ] 页面测试断言此时 welcome 标题消失、builder thread 显示用户 bubble 和 stop control。
- [ ] 逐个 enqueue status，断言 label 更新；重复/较小 sequence 被忽略。
- [ ] enqueue completed，断言 session messages 替换 pending bubble且 user/assistant 各一次，retry 和 progress 清空。
- [ ] enqueue error/关闭流/AbortError，断言 builder 保留、error 可见、输入恢复、busy/loading 清空。
- [ ] ChatWorkspace 不再依赖 `streamingReply` 展示本创建链路；最终 assistant 从 session.messages 出现。
- [ ] 运行 `npm run test -- agent-creation-store.test.ts agent-creation-page.test.ts` 和 `npm run typecheck`。

### Task 6: 时序 E2E

**Files:**
- Modify: `frontend/console/tests/e2e/workflow.spec.ts`

- [ ] Playwright route 使用 streaming response 分时 enqueue，不一次 fulfill 完整 body。
- [ ] status 1 后断言用户 bubble 和“识别请求”可见，session 尚未完成。
- [ ] requirement/graph status 后断言左侧和右侧 activity 同步更新。
- [ ] completed 后断言 assistant 最终消息、父流程预览和 compact composer 可见。
- [ ] error 场景断言不会回到“今天想创建什么”，错误和重试输入可见。
- [ ] 运行 `npm run test:e2e -- workflow.spec.ts`。

## Completion Criteria

- 首次点击发送后一个渲染周期内显示用户输入。
- 所有可见阶段对应真实代码边界，顺序单调。
- 创建链路无伪 assistant.delta。
- 断连、失败和 completed 丢失具备取消、回滚或幂等恢复路径。
