# 分层对话式动态图构建

## 目标

设计会话不再一次生成完整 `SolutionManifest`。平台先确认父级
`SolutionBlueprint`，再在每个业务块中通过候选能力和局部提案逐步构建
`BlockSubgraphDraft`。只有全部业务块确认并通过全局校验后，才编译现有运行时
可消费的 `SolutionManifest`。

本阶段只改变设计与构建控制面，不改变 `runtime_api`、`runtime_engine` 或
`capability_worker`。

## 组件职责

| 组件 | 职责 |
| --- | --- |
| `contracts` | Blueprint、子图、构建动作、候选和提案的稳定协议 |
| `algorithm/core` | 父图模板检索、贪心 Top K、闭集模型重排、局部校验和最终编译 |
| `backend/services/builder_api` | 设计会话、乐观版本检查、用户显式应用提案 |
| `backend/services/task_api` | 将算法结果投影为修订、消息和构建状态 |
| `frontend/console` | 父子画布导航、候选选择、条件/并行表单和提案确认 |

## 状态流

```text
PROPOSE_BLUEPRINT
→ WAIT_BLUEPRINT_CONFIRM
→ SELECT_BLOCK
→ RECOMMEND_NODE
→ WAIT_NODE_CHOICE
→ WAIT_PROPOSAL_APPLY
→ VALIDATE_BLOCK
→ GLOBAL_VALIDATE
→ MANIFEST_COMPILED
```

未应用的 Blueprint 或子图提案不改变任何当前修订。子图提案使用业务块局部
修订做乐观锁；基础修订过期时返回冲突，禁止静默覆盖。

## 拓扑约束

- 串行：候选连接到一个或多个当前前沿节点。
- 条件分支：一次提交至少两条完整路径；非默认路径有条件，且恰好一条
  `always` 默认路径。
- 并行：至少两条分支并显式声明 AND 汇聚目标；本阶段不提供 OR 汇聚。
- 原子节点 ID 在最终 Manifest 中全局唯一，因此一个节点不能属于多个业务块。

## 选择策略

父图优先复用带 `business_blocks` 的高质量历史 Manifest；没有合适模板时按
能力领域和字段依赖确定性聚类。论文下载意图只推荐文献获取父块，不自动进入
论文分析；分析意图再按“完整分析”或“仅结构/章节”选择对应模板。

原子能力先按依赖、稳定状态、业务块范围、字段新增和无环约束过滤，再按以下
权重计算 Top 5：目标覆盖 0.40、语义相关 0.25、新字段 0.15、可靠性 0.10、
一步可达性 0.10，并扣除副作用和权限成本。模型只能重排闭集候选；未知 ID、
重复 ID、超时或非法结构都回退到确定性顺序。

## 发布顺序

1. 执行 Alembic 迁移 `0013_blueprint_construction`。
2. 运行 `backend/scripts/backfill_blueprints.py`，为现有 Manifest 创建父图和子图。
3. 核对所有已有 Build 已回填；异常记录进入 `NEEDS_REVIEW`。
4. 再启用父图优先的设计入口。

回填是幂等的，只处理没有 Blueprint 的 Build。它不会重写原 Manifest、修订号或
哈希；目录中已删除的历史能力使用迁移占位信息并将对应设计标记为待复核。
