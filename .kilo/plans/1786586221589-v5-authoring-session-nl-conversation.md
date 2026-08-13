# V5 自然语言对话式建图（Authoring Session + Turn）实施计划

## 目标

补齐 V5 顶层架构中「自然语言对话式建图」的功能缺口：用户在 Web 控制台用自然语言描述要建的 Workflow，系统经大模型产出**受限结构化意图**，再由**确定性编译器**生成候选图/Patch，进入现有候选 + hash-bound confirm 流程生成新 Revision。

采用**方案 3：新增 V5 Authoring Session + Turn**，不恢复 V2 旧对话链路。

## 范围与约束

**首期范围（In scope）**
- 仅 Workflow 建模对话（不是运行期业务聊天）。
- 支持**新建 Workflow** 与**基于已有 Revision 修改**两种入口。
- 完整持久化会话/轮次/消息/候选链接/事件，可恢复、可审计。
- 前端「对话 + 画布」双栏交互。
- 模型按 Workspace 锁定路由，密钥仅运行时经 `SecretResolver` 解析，绝不落库。

**Out of scope（明确不做）**
- **V2/V4 旧链路清除/退役**：另立独立里程碑，本次不删任何 V2/V4 代码、表、测试（已与用户确认）。
- 多业务 ProviderDefinition 绑定 + 治理评估（`data_classification` 等）驱动的完整 Provider 注册/解析：本次用**部署级单 Provider**（settings 驱动），完整多 Provider 路由后续里程碑。
- StageFlow 级微调（`StageFlowPatch`）的自然语言入口：首期只做 Workflow 级（`WorkflowPatch`/整图替换）。现有 P2 的手动 StageFlow Patch 入口保持不变。

## 关键决策

1. **不恢复 V2**：新建独立持久化对象 `AuthoringSession/AuthoringTurn/AuthoringMessage/AuthoringCandidateLink/AuthoringSessionEvent`，不复用 V2 `agent_sessions`。
2. **模型只产出受限意图**：模型输出 `AuthoringIntent`（业务步骤 + 目标），不直接写 Revision、不产拓扑 id、不产治理结论、不产 `ResourceRefV5`。
3. **确定性编译器**复用现有 `StageFirstAuthoringService`：意图 → `BusinessStepIntent[]` → 完整 `WorkflowGraphV5`。
4. **Revision 只经现有 hash-bound 路径产生**：
   - 新建：`V5AuthoringRepository.create_initial_revision`（现有 P1 初始 Revision 路径，hash 校验）。
   - 修改：`canonical_diff` 生成 `WorkflowPatch` → `propose` → `confirm`（三重绑定）。
   - 注：早期「base_revision=0 + 空图」设想**不采纳**——`WorkflowGraphV5` 无法为空（要求 ≥3 nodes），空图 JSON-Patch 不可实现；统一走 `create_initial_revision`。
5. **Provider 路由在外层应用服务锁定**：会话创建时解析并锁定 `provider_ref/model_route_ref/version/hash` 到会话；Secret 仅存 `api_key_secret_ref`，调用时 `SecretResolver` 解析。
6. **旧候选被新轮替代**：新 turn 产生的 patch 使前一 pending patch 标记 `SUPERSEDED`（复用现有 `revise` 语义）。

## 主数据流

```
Vue(对话+画布)
  → Control API  POST /api/v5/authoring-sessions/{id}/turns
  → Algorithm    POST /internal/v5/authoring-sessions/{id}/turns
  → AuthoringSessionService
      ├─ 1. Workspace Authoring ModelRoute Resolver（锁定 provider/model_route/version/hash）
      ├─ 2. ModelGateway.structured_generate(profile, messages, AuthoringIntent JSON Schema)
      │      └─ 输出 AuthoringIntent（Draft202012 校验）
      ├─ 3. Deterministic Intent→Graph Compiler（StageFirstAuthoringService.propose）
      ├─ 4. 新建 → create_initial_revision；修改 → canonical_diff → propose
      ├─ 5. 持久化 AuthoringTurn/Message/CandidateLink/Event（append-only）
      └─ 6. 返回 TurnView（assistant 消息 + candidate link）
  → 前端画布渲染候选；用户确认仍走现有 POST /api/v5/workflows/{id}/patches/{patch_id}/confirm
```

## 复用点（已核实）

| 能力 | 文件 |
|---|---|
| 确定性意图→图编译器 | `algorithm/core/src/algorithm_core/v5_authoring.py`（`StageFirstAuthoringService.propose`、`BusinessStepIntent`） |
| 候选/确认/三重绑定 | `algorithm/workflow_core/src/workflow_core/v5_patches.py`（`V5CandidateService.propose_workflow/confirm`、`canonical_diff`） |
| 候选持久化 | `algorithm/services/algorithm_api/src/algorithm_api/v5_authoring_repository.py`（`propose/confirm/create_initial_revision`） |
| 内部路由 + 鉴权模式 | `algorithm/services/algorithm_api/src/algorithm_api/v5_authoring.py`（`authoring_context`、`AuthoringAPIError`） |
| 结构化模型调用 | `algorithm/model_gateway/src/model_gateway/client.py`（`ModelGateway.structured_generate`） |
| ModelProfile | `algorithm/model_gateway/src/model_gateway/profiles.py`（`api_style`、`supports_json_schema`） |
| SecretResolver 模式 | `backend/services/capability_worker/src/capability_worker/executor_factory.py`（`DeploymentSecretResolver`） |
| 代理模式 | `backend/services/control_api/src/control_api/v5_authoring_proxy.py`（`_algorithm_call`） |
| 前端 client/store | `frontend/console/src/v5/api.ts`、`frontend/console/src/stores/v5-authoring.ts` |
| 前端画布/设计页 | `frontend/console/src/pages/V5WorkflowPage.vue`、`frontend/console/src/components/v5/{StageCanvas,PatchDiffPanel,StageInspector}.vue` |
| 错误码 | `contracts/python/agent_contracts/src/agent_contracts/v5_common.py`（`V5ErrorCode`） |

## 实施任务（按顺序）

### 阶段 A：契约（contracts）

1. 新增 `contracts/python/agent_contracts/src/agent_contracts/v5_authoring_session.py`：
   - `AuthoringIntent`（模型输出契约，StrictModel）：`workflow_name`、`goal{outcome,success_measures,constraints}`、`steps[{key,name,objective,depends_on,input_fields,output_fields,acceptance(描述列表)}]`。
   - `AUTHORING_INTENT_JSON_SCHEMA`：供 `ModelGateway.structured_generate` 使用的 Draft202012 schema。
   - 会话/轮次/消息模型：`AuthoringSession`、`AuthoringSessionView`、`AuthoringTurn`、`AuthoringMessage`（role: user/assistant/system，kind: text/intent/error）、`AuthoringCandidateLink`（`patch_id/candidate_id/status PENDING|CONFIRMED|REJECTED|SUPERSEDED`）、`AuthoringSessionEvent`。
   - 请求体：`CreateAuthoringSessionRequest`（new: `{name}`；modify: `{workflow_id, base_revision}`）、`CreateAuthoringTurnRequest{user_text}`、`CloseAuthoringSessionRequest`。
   - 会话/轮次状态枚举：`SessionState{OPEN,CLOSED}`、`TurnState{RUNNING,SUCCEEDED,FAILED}`。
2. 在 `agent_contracts/__init__.py` 导出新符号；`v5_common.py` 的 `V5ErrorCode` 增补（如 `MODEL_UNAVAILABLE`、`AUTHORING_INTENT_INVALID`、`SESSION_CLOSED`）。

### 阶段 B：持久化（algorithm migration + ORM）

3. `algorithm/services/algorithm_api/src/algorithm_api/v5_models.py` 新增 ORM（遵循 `_V5RecordMixin/_V5TimestampMixin` 与 workspace 隔离约定）：
   - `AuthoringSessionRecordV5`（`authoring_sessions_v5`：`workspace_id`、`mode NEW|EDIT`、`workflow_id?`、`base_revision?`、`base_content_sha256?`、`state`、`provider_ref`、`model_route_ref`、`provider_ref_hash`、`model_route_ref_hash`、`lock_version`）。
   - `AuthoringTurnRecordV5`（`authoring_turns_v5`：`session_id`、`seq`、`state`、`user_text`、`intent`、`error_code?`、`error_message?`）。
   - `AuthoringMessageRecordV5`（`authoring_messages_v5`：`session_id`、`turn_id`、`seq`、`role`、`kind`、`content`）。
   - `AuthoringCandidateLinkRecordV5`（`authoring_candidate_links_v5`：`session_id`、`turn_id`、`patch_id?`、`candidate_id?`、`candidate_content_hash?`、`status`）。
   - `AuthoringSessionEventRecordV5`（`authoring_session_events_v5`：`session_id`、`seq`、`event_type`、`payload`）。
4. 新增迁移 `algorithm/migrations/versions/0010_v5_authoring_session.py`（`down_revision="0009_v5_foundation"`）：建表 + 每条表 `ENABLE ROW LEVEL SECURITY`/`FORCE` + workspace 策略 + `GRANT ... TO algorithm_service`（严格复刻 `0009` 模板）。
5. 更新 `algorithm_api/main.py`：`ALGORITHM_MIGRATION_HEAD = "0010_v5_authoring_session"`。

### 阶段 C：Algorithm 服务层

6. `algorithm_api/settings.py` 新增 `llm_api_style: Literal["chat_completions","responses"] = "responses"`。
7. 新增 `algorithm_api/v5_authoring_model_route.py`：
   - `AuthoringModelRouteResolver`：由 settings 构建 `ModelProfile`（`api_style` 用新设置；`api_key_secret_ref="authoring.llm.api_key"`）+ `SecretResolver`（解析到 `settings.llm_api_key`）。
   - 返回锁定的 `provider_ref/model_route_ref/version/hash`，供会话落库。
8. 新增 `algorithm_api/v5_authoring_session_repository.py`：append-only 的 Session/Turn/Message/Link/Event CRUD（`for_update` 乐观并发；`seq` 单调递增；消息按 `cursor=seq` 分页）。
9. 新增 `algorithm_api/v5_authoring_session_service.py`：
   - `create_session(...)`：解析并锁定模型路由；NEW 校验无冲突、EDIT 校验 `workflow_id + base_revision + base_content_sha256` 存在且为最新（否则 409 STALE）。
   - `create_turn(...)`：校验 session OPEN → 落 user message + RUNNING turn → `structured_generate` → `AuthoringIntent` 校验 → `BusinessStepIntent` 映射 → `StageFirstAuthoringService.propose` 得整图 → NEW 走 `create_initial_revision` / EDIT 走 `canonical_diff`→`propose` → 写 assistant 消息、candidate link、event → 返回 TurnView。失败则 `TurnState.FAILED` + error 消息，session 保持 OPEN 可重试。
   - `close_session(...)`：状态机 OPEN→CLOSED。
   - 模型失败统一转 `MODEL_UNAVAILABLE`；schema/意图非法转 `AUTHORING_INTENT_INVALID`。
10. 新增 `algorithm_api/v5_authoring_session_api.py`（`prefix="/internal/v5"`，复用 `authoring_context` 鉴权）：
    - `POST /authoring-sessions`、`GET /authoring-sessions/{id}`、`GET /authoring-sessions/{id}/messages?cursor=`、`POST /authoring-sessions/{id}/turns`、`POST /authoring-sessions/{id}/close`。
11. `algorithm_api/main.py` 挂载新 router。

### 阶段 D：Control API 代理

12. 新增 `backend/services/control_api/src/control_api/v5_authoring_session_proxy.py`（复用 `_algorithm_call` 模式）：
    - 公开 `/api/v5/authoring-sessions`（POST/GET）、`/authoring-sessions/{id}/messages`、`/authoring-sessions/{id}/turns`（带 `Idempotency-Key` 透传）、`/authoring-sessions/{id}/close`。
13. `control_api/main.py` 挂载新代理 router。

### 阶段 E：前端（对话 + 画布）

14. `frontend/console/src/v5/contracts.ts` 增补会话/轮次/消息/候选链接与请求类型。
15. `frontend/console/src/v5/api.ts` 的 `HttpV5ConsoleApi` 增补 `createAuthoringSession/getAuthoringSession/listMessages/createTurn/closeSession`。
16. 新增 `frontend/console/src/stores/v5-authoring-session.ts`：会话/消息/轮次状态、turn 提交、错误透出（409 STALE 显示陈旧提示）。
17. 新增 `frontend/console/src/components/v5/ConversationPanel.vue`：消息流 + 输入框（复用/改造 `components/conversation/PromptComposer.vue`）。
18. 改造 `frontend/console/src/pages/V5WorkflowPage.vue` design 页为双栏：左 `ConversationPanel`，右现有 `StageCanvas/StageInspector/PatchDiffPanel`；候选出现后沿用现有 `confirmCandidate` 确认路径；新建入口（无 revision）可发起对话式建图。

### 阶段 F：测试与验收

19. 单元测试（`algorithm/tests/`）：
    - `test_v5_authoring_session_contracts.py`：`AuthoringIntent` schema 校验、非法意图拒绝。
    - `test_v5_authoring_intent_compiler.py`：意图→`BusinessStepIntent`→整图、`canonical_diff` 生成 patch 正确性、依赖缺失/重复 key 拒绝。
    - `test_v5_authoring_session_repository.py`：append-only、seq、消息分页、RLS 隔离、状态机（OPEN→CLOSED）。
    - `test_v5_authoring_session_service.py`：NEW 与 EDIT 快乐路径、模型失败→FAILED 可重试、意图非法→422、EDIT stale→409、幂等 turn。
20. API 测试：鉴权 scope mismatch 401/403、`SESSION_CLOSED` 409、cursor 分页。
21. `test_model_gateway.py` 增补：mock transport 校验 `structured_generate` 对 `AUTHORING_INTENT_JSON_SCHEMA` 的 Draft202012 校验路径。
22. 前端手工冒烟：新建/修改对话→画布→确认→revision 落库；模型失败提示可重试。

## 验收标准（E2E）

1. 自然语言新建 Workflow：画布出现候选整图 → 确认 → Revision 1 持久化。
2. 自然语言修改已有 Revision：出现 patch 候选 → 确认 → Revision N+1。
3. 会话/轮次/消息/事件/候选链接全部持久化，消息可 `cursor` 分页恢复。
4. 库中**无任何明文密钥**，仅 `api_key_secret_ref` + `provider_ref/model_route_ref/version/hash`。
5. 模型/网络失败：turn 置 FAILED + 错误消息，session 仍 OPEN 可重试。
6. EDIT 且 base 已推进：返回 409 STALE_REVISION，前端提示刷新。

## 风险与备注

- **迁移顺序**：`model_resources.py` 已切 `api_style="responses"`，需 `docker compose build` 后再 `up -d --wait`；`algorithm-migrate` 会应用 0010。
- **DeepSeek Responses**：已实测 `deepseek-v4-pro` + `/responses` + `json_schema` 通过；`chat_completions + json_schema` 会 400。默认 `llm_api_style=responses`。
- **MVP 单 Provider**：会话锁定的 `provider_ref` 来自部署级 settings；后续接多业务 ProviderDefinition 时替换 `AuthoringModelRouteResolver` 即可，会话表字段已预留。
- **`data_classification`**：编译器现硬编码 `INTERNAL`，治理评估后续里程碑接入。
- **V2/V4**：完全不动（已确认 out-of-scope）。
