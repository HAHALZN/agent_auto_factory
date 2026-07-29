from __future__ import annotations

import pytest
from agent_contracts import (
    AndJoinSpec,
    BlockSubgraphDraft,
    BlueprintBlock,
    BlueprintBlockStatus,
    BlueprintEdge,
    BlueprintEdgeKind,
    BranchPathSpec,
    BusinessTaskType,
    CandidatePlacement,
    CapabilityKind,
    CapabilityManifest,
    CapabilityRef,
    CapabilityStatus,
    ConstructionPhase,
    ConstructionState,
    DesignSolutionPayload,
    DesignTurnResponseKind,
    FocusBlockAction,
    NextNodeCandidate,
    RequirementSpec,
    SelectCandidateAction,
    SolutionBlueprint,
    SolutionManifest,
    content_sha256,
)
from agent_contracts.solutions import (
    ConditionExpression,
    ConditionOperator,
    ManifestEdge,
    ManifestEntrypoint,
    ManifestNode,
)
from algorithm_core import CapabilityCatalog
from algorithm_core.construction import (
    BlockAccessResolver,
    GreedyConstructionPlanner,
    migrate_manifest_design,
)
from algorithm_core.handlers import (
    AlgorithmExecutionContext,
    DesignSolutionHandler,
    create_handler_registry,
)
from algorithm_core.planning import CandidateRanking


def capability(
    capability_id: str,
    *,
    requires: list[str],
    provides: list[str],
) -> CapabilityManifest:
    return CapabilityManifest(
        id=capability_id,
        version="1.0.0",
        owner="test",
        kind=CapabilityKind.TOOL,
        status=CapabilityStatus.VERIFIED,
        display_name=capability_id,
        description=f"{capability_id} deterministic construction test",
        tags=["construction"],
        input_schema={
            "type": "object",
            "properties": {field: {} for field in requires},
            "required": requires,
        },
        output_schema={
            "type": "object",
            "properties": {field: {} for field in provides},
        },
        requires=requires,
        provides=provides,
        executor_ref=capability_id,
    )


def test_block_access_resolver_enforces_serial_ancestors() -> None:
    first = BlueprintBlock(id="first", display_name="第一步", goal="完成第一步")
    second = BlueprintBlock(id="second", display_name="第二步", goal="完成第二步")
    third = BlueprintBlock(id="third", display_name="第三步", goal="完成第三步")
    blueprint = SolutionBlueprint(
        id="serial.blueprint",
        version="1.0.0",
        name="串行流程",
        blocks=[first, second, third],
        edges=[
            BlueprintEdge(source="first", target="second"),
            BlueprintEdge(source="second", target="third"),
        ],
    )

    reports = {item.block_id: item for item in BlockAccessResolver().resolve(blueprint)}

    assert reports["first"].allowed
    assert reports["second"].blocked_by == ["first"]
    assert reports["third"].blocked_by == ["first", "second"]


def test_block_access_resolver_unlocks_parallel_branches_together_and_waits_at_join() -> None:
    confirmed = {
        "status": BlueprintBlockStatus.CONFIRMED,
        "child_graph_revision": 1,
    }
    blocks = [
        BlueprintBlock(
            id="fork",
            display_name="分叉",
            goal="准备分叉",
            **confirmed,
        ),
        BlueprintBlock(id="left", display_name="左分支", goal="完成左分支"),
        BlueprintBlock(id="right", display_name="右分支", goal="完成右分支"),
        BlueprintBlock(id="join", display_name="汇聚", goal="汇聚结果"),
    ]
    blueprint = SolutionBlueprint(
        id="parallel.blueprint",
        version="1.0.0",
        name="并行流程",
        blocks=blocks,
        edges=[
            BlueprintEdge(
                source="fork",
                target="left",
                kind=BlueprintEdgeKind.PARALLEL,
                parallel_group_id="work",
            ),
            BlueprintEdge(
                source="fork",
                target="right",
                kind=BlueprintEdgeKind.PARALLEL,
                parallel_group_id="work",
            ),
        ],
        and_joins=[
            AndJoinSpec(
                id="work_join",
                parallel_group_id="work",
                source_ids=["left", "right"],
                target_id="join",
            )
        ],
    )

    reports = {item.block_id: item for item in BlockAccessResolver().resolve(blueprint)}

    assert reports["left"].allowed
    assert reports["right"].allowed
    assert reports["join"].blocked_by == ["left", "right"]


def test_block_access_resolver_unlocks_conditional_siblings_together() -> None:
    source = BlueprintBlock(
        id="route",
        display_name="路由判断",
        goal="判断路径",
        status=BlueprintBlockStatus.CONFIRMED,
        child_graph_revision=1,
    )
    blueprint = SolutionBlueprint(
        id="conditional.blueprint",
        version="1.0.0",
        name="条件流程",
        blocks=[
            source,
            BlueprintBlock(id="special", display_name="特殊路径", goal="特殊处理"),
            BlueprintBlock(id="default", display_name="默认路径", goal="默认处理"),
        ],
        edges=[
            BlueprintEdge(
                source="route",
                target="special",
                kind=BlueprintEdgeKind.CONDITIONAL,
                branch_group_id="route_group",
                condition=ConditionExpression(
                    operator=ConditionOperator.EQ,
                    path="route",
                    value="special",
                ),
            ),
            BlueprintEdge(
                source="route",
                target="default",
                kind=BlueprintEdgeKind.CONDITIONAL,
                branch_group_id="route_group",
                condition=ConditionExpression(operator=ConditionOperator.ALWAYS),
                is_default=True,
            ),
        ],
    )

    reports = {item.block_id: item for item in BlockAccessResolver().resolve(blueprint)}

    assert reports["special"].allowed
    assert reports["default"].allowed


def node(node_id: str, item: CapabilityManifest) -> ManifestNode:
    return ManifestNode(
        id=node_id,
        capability=CapabilityRef(id=item.id, version=item.version),
    )


def candidate(item: CapabilityManifest) -> NextNodeCandidate:
    return NextNodeCandidate(
        candidate_id=f"candidate_{item.id.replace('.', '_')}_1_0_0",
        capability=CapabilityRef(id=item.id, version=item.version),
        display_name=item.display_name,
        greedy_score=0.8,
        final_rank=1,
        reason="test",
        requires=item.requires,
        provides=item.provides,
    )


def requirement() -> RequirementSpec:
    return RequirementSpec(
        business_goal="构建一个确定性的业务流程",
        audience_roles=["designer"],
        input_schema={
            "type": "object",
            "properties": {"message": {}},
            "required": ["message"],
        },
        output_schema={
            "type": "object",
            "properties": {"result": {}},
            "required": ["result"],
        },
    )


@pytest.mark.asyncio
async def test_algorithm_rejects_direct_focus_on_locked_downstream_block() -> None:
    blueprint = SolutionBlueprint(
        id="guarded.blueprint",
        version="1.0.0",
        name="guarded",
        blocks=[
            BlueprintBlock(id="first", display_name="第一步", goal="先完成第一步"),
            BlueprintBlock(id="second", display_name="第二步", goal="再完成第二步"),
        ],
        edges=[BlueprintEdge(source="first", target="second")],
    )

    result = await DesignSolutionHandler(CapabilityCatalog([])).execute(
        AlgorithmExecutionContext("locked-focus", "trace"),
        DesignSolutionPayload(
            requirement=requirement(),
            requirement_version=1,
            manifest_revision=0,
            blueprint=blueprint,
            blueprint_revision=1,
            construction_state=ConstructionState(
                phase=ConstructionPhase.SELECT_BLOCK,
                blueprint_revision=1,
            ),
            construction_action=FocusBlockAction(
                action="focus_block",
                block_id="second",
            ),
            user_message="直接进入第二步",
        ),
    )

    assert result.output["response_kind"] == (DesignTurnResponseKind.BLOCK_SELECTION_BLOCKED)
    assert result.output["next_node_candidates"] == []
    access = {
        item["block_id"]: item for item in result.output["construction_state"]["block_access"]
    }
    assert access["second"]["allowed"] is False
    assert access["second"]["blocked_by"] == ["first"]


def test_conditional_action_requires_complete_group_and_one_default() -> None:
    conditional = BranchPathSpec(
        target_node_id="$candidate",
        condition=ConditionExpression(
            operator=ConditionOperator.EQ,
            path="risk",
            value="high",
        ),
    )
    default = BranchPathSpec(
        target_node_id="normal",
        condition=ConditionExpression(operator=ConditionOperator.ALWAYS),
        is_default=True,
    )
    action = SelectCandidateAction(
        action="select_candidate",
        candidate_id="candidate_test_1_0_0",
        placement=CandidatePlacement.BRANCH,
        source_node_ids=["classify"],
        branch_paths=[conditional, default],
    )
    assert action.branch_paths[-1].is_default

    with pytest.raises(ValueError, match="exactly one default"):
        SelectCandidateAction(
            action="select_candidate",
            candidate_id="candidate_test_1_0_0",
            placement=CandidatePlacement.BRANCH,
            source_node_ids=["classify"],
            branch_paths=[conditional, conditional.model_copy(update={"target_node_id": "x"})],
        )


def test_parallel_action_requires_an_and_join() -> None:
    with pytest.raises(ValueError, match="AND join target"):
        SelectCandidateAction(
            action="select_candidate",
            candidate_id="candidate_test_1_0_0",
            placement=CandidatePlacement.PARALLEL,
            source_node_ids=["fork"],
            parallel_branch_node_ids=["left"],
        )


def test_branch_and_parallel_placement_generate_valid_local_proposals() -> None:
    fork = capability("flow.fork", requires=["message"], provides=["route"])
    normal = capability("flow.normal", requires=["route"], provides=["normal_result"])
    special = capability("flow.special", requires=["route"], provides=["special_result"])
    join = capability(
        "flow.join",
        requires=["normal_result", "special_result"],
        provides=["result"],
    )
    planner = GreedyConstructionPlanner(CapabilityCatalog([fork, normal, special, join]))
    block = BlueprintBlock(
        id="routing",
        display_name="路由",
        goal="按条件或并行处理",
        required_inputs=["message"],
        required_outputs=["result"],
    )
    branch_draft = BlockSubgraphDraft(
        block_id=block.id,
        nodes=[node("fork", fork), node("normal", normal)],
        edges=[ManifestEdge(source="fork", target="normal")],
        start_nodes=["fork"],
        target_fields=["result"],
    )
    branch = planner.propose_candidate(
        block=block,
        draft=branch_draft,
        candidate=candidate(special),
        placement=CandidatePlacement.BRANCH,
        source_node_ids=["fork"],
        branch_paths=[
            BranchPathSpec(
                target_node_id="$candidate",
                condition=ConditionExpression(
                    operator=ConditionOperator.EQ,
                    path="route",
                    value="special",
                ),
            ),
            BranchPathSpec(
                target_node_id="normal",
                condition=ConditionExpression(operator=ConditionOperator.ALWAYS),
                is_default=True,
            ),
        ],
    )
    assert len([edge for edge in branch.candidate.edges if edge.source == "fork"]) == 2

    parallel_draft = BlockSubgraphDraft(
        block_id=block.id,
        nodes=[node("fork", fork), node("normal", normal), node("join", join)],
        edges=[
            ManifestEdge(source="fork", target="normal"),
            ManifestEdge(source="normal", target="join"),
        ],
        start_nodes=["fork"],
        target_fields=["result"],
    )
    parallel = planner.propose_candidate(
        block=block,
        draft=parallel_draft,
        candidate=candidate(special),
        placement=CandidatePlacement.PARALLEL,
        source_node_ids=["fork"],
        parallel_branch_node_ids=["normal"],
        parallel_join_target_id="join",
    )
    assert parallel.validation.valid
    assert parallel.candidate.and_joins[0].mode == "AND"
    assert any(command.command == "create_and_join" for command in parallel.commands)


@pytest.mark.asyncio
async def test_greedy_candidates_are_deterministic_and_filter_duplicates() -> None:
    first = capability("flow.a", requires=["message"], provides=["result"])
    second = capability("flow.b", requires=["message"], provides=["result"])
    planner = GreedyConstructionPlanner(CapabilityCatalog([second, first]))
    block = BlueprintBlock(
        id="flow",
        display_name="流程",
        goal="construction",
        required_inputs=["message"],
        required_outputs=["result"],
        capability_scope=[first.id, second.id],
    )
    draft = BlockSubgraphDraft(block_id=block.id, target_fields=["result"])
    left = await planner.recommend_next(requirement=requirement(), block=block, draft=draft)
    right = await planner.recommend_next(requirement=requirement(), block=block, draft=draft)
    assert [item.candidate_id for item in left] == [item.candidate_id for item in right]
    assert [item.capability.id for item in left] == ["flow.a", "flow.b"]

    used = draft.model_copy(update={"nodes": [node("already_used", first)]})
    filtered = await planner.recommend_next(requirement=requirement(), block=block, draft=used)
    assert filtered == []


@pytest.mark.asyncio
async def test_model_cannot_inject_a_candidate_outside_greedy_top_five() -> None:
    class InjectingModel:
        async def rerank_candidates(self, **_: object) -> CandidateRanking:
            return CandidateRanking(ordered_candidate_ids=["candidate_injected"])

    item = capability("flow.safe", requires=["message"], provides=["result"])
    planner = GreedyConstructionPlanner(
        CapabilityCatalog([item]),
        model=InjectingModel(),  # type: ignore[arg-type]
    )
    block = BlueprintBlock(
        id="flow",
        display_name="流程",
        goal="construction",
        required_inputs=["message"],
        required_outputs=["result"],
        capability_scope=[item.id],
    )
    candidates = await planner.recommend_next(
        requirement=requirement(),
        block=block,
        draft=BlockSubgraphDraft(block_id=block.id, target_fields=["result"]),
    )
    assert [candidate.capability.id for candidate in candidates] == ["flow.safe"]
    assert candidates[0].ranking_mode == "model_fallback"


def test_legacy_migration_is_deterministic_and_preserves_manifest_hash() -> None:
    manifest = SolutionManifest(
        id="legacy.test",
        version="1.0.0",
        name="legacy",
        entrypoints=[
            ManifestEntrypoint(
                name="main",
                input_schema_ref="inline://input",
                output_schema_ref="inline://output",
                start_nodes=["old"],
            )
        ],
        nodes=[
            ManifestNode(
                id="old",
                capability=CapabilityRef(id="removed.capability", version="1.0.0"),
            )
        ],
    )
    original_hash = content_sha256(manifest)
    blueprint, drafts, needs_review = migrate_manifest_design(
        manifest=manifest,
        requirement=requirement(),
        catalog=CapabilityCatalog([]),
    )
    assert blueprint.blocks[0].id == "legacy_workflow"
    assert drafts[0].nodes[0].id == "old"
    assert needs_review
    assert content_sha256(manifest) == original_hash


@pytest.mark.asyncio
async def test_paper_download_routes_to_acquisition_blueprint_not_analysis() -> None:
    source = requirement().model_copy(update={"business_goal": "下载论文到本地临时文件"})
    handler = create_handler_registry()[BusinessTaskType.DESIGN_SOLUTION]
    result = await handler.execute(
        AlgorithmExecutionContext("download-paper", "trace"),
        DesignSolutionPayload(
            requirement=source,
            requirement_version=1,
            manifest_revision=0,
            user_message=source.business_goal,
        ),
    )
    proposal = result.output["blueprint_proposal"]
    assert proposal["candidate"]["id"] == "literature-acquisition.blueprint"
    assert [block["id"] for block in proposal["candidate"]["blocks"]] == ["literature_acquisition"]
    assert proposal["candidate"]["blocks"][0]["display_name"] == "文献获取"
    acquisition = proposal["candidate"]["blocks"][0]
    assert acquisition["capability_scope"] == [
        "literature.catalog-query",
        "literature.fulltext-resolve",
    ]
    assert "literature_selection" in acquisition["required_inputs"]

    focused = await handler.execute(
        AlgorithmExecutionContext("download-paper-focus", "trace"),
        DesignSolutionPayload(
            requirement=source,
            requirement_version=1,
            manifest_revision=0,
            blueprint=SolutionBlueprint.model_validate(proposal["candidate"]),
            blueprint_revision=1,
            construction_state=ConstructionState(
                phase=ConstructionPhase.SELECT_BLOCK,
                blueprint_revision=1,
            ),
            construction_action=FocusBlockAction(
                action="focus_block",
                block_id="literature_acquisition",
            ),
            user_message="进入文献获取",
        ),
    )
    assert focused.output["response_kind"] == DesignTurnResponseKind.NEXT_NODE_CANDIDATES
    assert focused.output["next_node_candidates"][0]["capability"]["id"] == (
        "literature.catalog-query"
    )


@pytest.mark.asyncio
async def test_paper_blueprint_uses_chinese_business_block_copy() -> None:
    source = requirement().model_copy(update={"business_goal": "分析上传的论文并生成完整分析结果"})
    handler = create_handler_registry()[BusinessTaskType.DESIGN_SOLUTION]
    result = await handler.execute(
        AlgorithmExecutionContext("localized-paper-blueprint", "trace"),
        DesignSolutionPayload(
            requirement=source,
            requirement_version=1,
            manifest_revision=0,
            user_message=source.business_goal,
        ),
    )
    candidate = result.output["blueprint_proposal"]["candidate"]
    assert candidate["name"] == "论文分析与知识构建"
    assert [block["display_name"] for block in candidate["blocks"]] == [
        "文件准备",
        "论文标准化",
        "语义分析",
        "知识与证据构建",
        "结果交付",
    ]


@pytest.mark.asyncio
async def test_blueprint_candidate_names_do_not_embed_structured_requirement_summary() -> None:
    source = requirement().model_copy(
        update={
            "business_goal": (
                "业务目标：检索并下载符合条件的论文文件，优先获取可合法下载的全文 PDF。\n"
                "输入说明：论文检索条件或目标论文列表。\n"
                "业务规则：不得构造下载来源或外部链接。"
            )
        }
    )
    handler = create_handler_registry()[BusinessTaskType.DESIGN_SOLUTION]
    result = await handler.execute(
        AlgorithmExecutionContext("concise-blueprint-names", "trace"),
        DesignSolutionPayload(
            requirement=source,
            requirement_version=1,
            manifest_revision=0,
            user_message=source.business_goal,
        ),
    )
    proposals = [
        result.output["blueprint_proposal"],
        *result.output["alternative_blueprints"],
    ]
    assert proposals
    assert all("业务目标" not in item["candidate"]["name"] for item in proposals)
    assert all("\n" not in item["candidate"]["name"] for item in proposals)


@pytest.mark.asyncio
async def test_explicit_free_text_ordinal_creates_the_same_local_proposal() -> None:
    item = capability("flow.reply", requires=["message"], provides=["result"])
    block = BlueprintBlock(
        id="flow",
        display_name="流程",
        goal="生成结果",
        required_inputs=["message"],
        required_outputs=["result"],
        capability_scope=[item.id],
    )
    result = await DesignSolutionHandler(CapabilityCatalog([item])).execute(
        AlgorithmExecutionContext("free-text-choice", "trace"),
        DesignSolutionPayload(
            requirement=requirement(),
            requirement_version=1,
            manifest_revision=0,
            blueprint=SolutionBlueprint(
                id="flow.blueprint",
                version="1.0.0",
                name="flow",
                required_inputs=["message"],
                required_outputs=["result"],
                blocks=[block],
            ),
            blueprint_revision=1,
            construction_state=ConstructionState(
                phase=ConstructionPhase.WAIT_NODE_CHOICE,
                blueprint_revision=1,
                focused_block_id=block.id,
            ),
            user_message="选择第一个候选",
        ),
    )
    assert result.output["response_kind"] == DesignTurnResponseKind.BLOCK_GRAPH_PROPOSAL
    assert result.output["block_proposal"]["candidate"]["nodes"][0]["capability"]["id"] == (item.id)
