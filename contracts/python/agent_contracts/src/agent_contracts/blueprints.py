from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import Field, model_validator

from agent_contracts.base import StrictModel
from agent_contracts.capabilities import CapabilityRef
from agent_contracts.solutions import (
    ConditionExpression,
    ConditionOperator,
    GraphCommand,
    GraphValidationReport,
    ManifestEdge,
    ManifestNode,
)


class BlueprintBlockStatus(StrEnum):
    UNCONFIGURED = "UNCONFIGURED"
    DRAFT = "DRAFT"
    CONFIRMED = "CONFIRMED"
    AFFECTED = "AFFECTED"


class BlockAccessState(StrEnum):
    LOCKED = "LOCKED"
    AVAILABLE = "AVAILABLE"
    ACTIVE = "ACTIVE"
    CONFIRMED = "CONFIRMED"
    AFFECTED = "AFFECTED"


class BlockAccessReport(StrictModel):
    block_id: str
    state: BlockAccessState
    allowed: bool
    blocked_by: list[str] = Field(default_factory=list)
    reason: str = ""


class BlueprintEdgeKind(StrEnum):
    SERIAL = "serial"
    CONDITIONAL = "conditional"
    PARALLEL = "parallel"


class BlueprintBlock(StrictModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    display_name: str = Field(min_length=1, max_length=300)
    goal: str = Field(min_length=1, max_length=4_000)
    description: str = Field(default="", max_length=4_000)
    required_inputs: list[str] = Field(default_factory=list)
    required_outputs: list[str] = Field(default_factory=list)
    capability_scope: list[str] = Field(default_factory=list)
    status: BlueprintBlockStatus = BlueprintBlockStatus.UNCONFIGURED
    child_graph_revision: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def revision_matches_status(self) -> BlueprintBlock:
        if (
            self.status is BlueprintBlockStatus.UNCONFIGURED
            and self.child_graph_revision is not None
        ):
            raise ValueError("unconfigured blocks cannot reference a child graph revision")
        if (
            self.status is not BlueprintBlockStatus.UNCONFIGURED
            and self.child_graph_revision is None
        ):
            raise ValueError("configured blocks require a child graph revision")
        return self


class BlueprintEdge(StrictModel):
    source: str
    target: str
    kind: BlueprintEdgeKind = BlueprintEdgeKind.SERIAL
    branch_group_id: str | None = None
    parallel_group_id: str | None = None
    condition: ConditionExpression | None = None
    is_default: bool = False

    @model_validator(mode="after")
    def validate_topology_metadata(self) -> BlueprintEdge:
        if self.kind is BlueprintEdgeKind.CONDITIONAL:
            if not self.branch_group_id:
                raise ValueError("conditional edges require branch_group_id")
            if self.parallel_group_id is not None:
                raise ValueError("conditional edges cannot belong to a parallel group")
            if self.is_default:
                if (
                    self.condition is None
                    or self.condition.operator is not ConditionOperator.ALWAYS
                ):
                    raise ValueError("default conditional edges require an always condition")
            elif self.condition is None or self.condition.operator is ConditionOperator.ALWAYS:
                raise ValueError("non-default conditional edges require a non-always condition")
        elif self.kind is BlueprintEdgeKind.PARALLEL:
            if not self.parallel_group_id:
                raise ValueError("parallel edges require parallel_group_id")
            if self.branch_group_id is not None or self.condition is not None or self.is_default:
                raise ValueError("parallel edges cannot carry conditional metadata")
        elif (
            any(
                value is not None
                for value in (self.branch_group_id, self.parallel_group_id, self.condition)
            )
            or self.is_default
        ):
            raise ValueError("serial edges cannot carry branch or parallel metadata")
        return self


class AndJoinSpec(StrictModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    parallel_group_id: str = Field(min_length=1)
    source_ids: list[str] = Field(min_length=2, max_length=10)
    target_id: str
    mode: Literal["AND"] = "AND"


class SolutionBlueprint(StrictModel):
    schema_version: Literal["solution.blueprint.v1"] = "solution.blueprint.v1"
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")
    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    name: str = Field(min_length=1)
    description: str = ""
    required_inputs: list[str] = Field(default_factory=list)
    required_outputs: list[str] = Field(default_factory=list)
    blocks: list[BlueprintBlock] = Field(min_length=1, max_length=12)
    edges: list[BlueprintEdge] = Field(default_factory=list)
    and_joins: list[AndJoinSpec] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_graph(self) -> SolutionBlueprint:
        block_ids = [block.id for block in self.blocks]
        if len(block_ids) != len(set(block_ids)):
            raise ValueError("blueprint block ids must be unique")
        known = set(block_ids)
        adjacency: dict[str, set[str]] = {block_id: set() for block_id in known}
        branch_groups: dict[tuple[str, str], list[BlueprintEdge]] = {}
        parallel_groups: dict[tuple[str, str], list[BlueprintEdge]] = {}
        for edge in self.edges:
            if edge.source not in known or edge.target not in known:
                raise ValueError(
                    f"blueprint edge references unknown block: {edge.source}->{edge.target}"
                )
            if edge.source == edge.target:
                raise ValueError("blueprint self edges are not allowed")
            adjacency[edge.source].add(edge.target)
            if edge.branch_group_id:
                branch_groups.setdefault((edge.source, edge.branch_group_id), []).append(edge)
            if edge.parallel_group_id:
                parallel_groups.setdefault((edge.source, edge.parallel_group_id), []).append(edge)
        self._assert_acyclic(adjacency)
        for (_, group_id), edges in branch_groups.items():
            if len(edges) < 2:
                raise ValueError(f"conditional branch group {group_id} requires at least two paths")
            if sum(edge.is_default for edge in edges) != 1:
                raise ValueError(
                    f"conditional branch group {group_id} requires exactly one default path"
                )
        join_groups = {join.parallel_group_id: join for join in self.and_joins}
        if len(join_groups) != len(self.and_joins):
            raise ValueError("parallel groups may have only one AND join")
        for (_, group_id), edges in parallel_groups.items():
            if len(edges) < 2:
                raise ValueError(f"parallel group {group_id} requires at least two paths")
            join = join_groups.get(group_id)
            if join is None:
                raise ValueError(f"parallel group {group_id} requires an AND join")
            if join.target_id not in known or set(join.source_ids) - known:
                raise ValueError(f"parallel group {group_id} join references unknown blocks")
            if set(join.source_ids) != {edge.target for edge in edges}:
                raise ValueError(
                    f"parallel group {group_id} AND join sources must match its branches"
                )
            if join.target_id in join.source_ids:
                raise ValueError(f"parallel group {group_id} cannot join into a branch")
            for source_id in join.source_ids:
                adjacency[source_id].add(join.target_id)
        if set(join_groups) - {group_id for _, group_id in parallel_groups}:
            raise ValueError("AND joins must reference an existing parallel group")
        self._assert_acyclic(adjacency)
        return self

    @staticmethod
    def _assert_acyclic(adjacency: dict[str, set[str]]) -> None:
        temporary: set[str] = set()
        permanent: set[str] = set()

        def visit(node_id: str) -> None:
            if node_id in permanent:
                return
            if node_id in temporary:
                raise ValueError(f"blueprint graph contains a cycle at {node_id}")
            temporary.add(node_id)
            for target in sorted(adjacency[node_id]):
                visit(target)
            temporary.remove(node_id)
            permanent.add(node_id)

        for node_id in sorted(adjacency):
            visit(node_id)


class BlockSubgraphDraft(StrictModel):
    schema_version: Literal["block-subgraph.draft.v1"] = "block-subgraph.draft.v1"
    block_id: str
    revision: int = Field(default=0, ge=0)
    nodes: list[ManifestNode] = Field(default_factory=list, max_length=30)
    edges: list[ManifestEdge] = Field(default_factory=list)
    start_nodes: list[str] = Field(default_factory=list)
    target_fields: list[str] = Field(default_factory=list)
    and_joins: list[AndJoinSpec] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_graph(self) -> BlockSubgraphDraft:
        node_ids = [node.id for node in self.nodes]
        if len(node_ids) != len(set(node_ids)):
            raise ValueError("block subgraph node ids must be unique")
        known = set(node_ids)
        if set(self.start_nodes) - known:
            raise ValueError("block subgraph start_nodes reference unknown nodes")
        adjacency: dict[str, set[str]] = {node_id: set() for node_id in known}
        for edge in self.edges:
            if edge.source not in known or edge.target not in known:
                raise ValueError(
                    f"block subgraph edge references unknown node: {edge.source}->{edge.target}"
                )
            if edge.source == edge.target:
                raise ValueError("block subgraph self edges are not allowed")
            adjacency[edge.source].add(edge.target)
        join_ids: set[str] = set()
        for join in self.and_joins:
            if join.id in join_ids:
                raise ValueError("block subgraph AND join ids must be unique")
            join_ids.add(join.id)
            if join.target_id not in known or set(join.source_ids) - known:
                raise ValueError("block subgraph AND join references unknown nodes")
            if join.target_id in join.source_ids:
                raise ValueError("an AND join target cannot also be one of its sources")
            for source_id in join.source_ids:
                if not any(
                    edge.source == source_id and edge.target == join.target_id
                    for edge in self.edges
                ):
                    raise ValueError("every AND join source must connect to its target")
        SolutionBlueprint._assert_acyclic(adjacency)
        return self


class ConstructionPhase(StrEnum):
    PROPOSE_BLUEPRINT = "PROPOSE_BLUEPRINT"
    WAIT_BLUEPRINT_CONFIRM = "WAIT_BLUEPRINT_CONFIRM"
    SELECT_BLOCK = "SELECT_BLOCK"
    RECOMMEND_NODE = "RECOMMEND_NODE"
    WAIT_NODE_CHOICE = "WAIT_NODE_CHOICE"
    WAIT_PROPOSAL_APPLY = "WAIT_PROPOSAL_APPLY"
    VALIDATE_BLOCK = "VALIDATE_BLOCK"
    GLOBAL_VALIDATE = "GLOBAL_VALIDATE"
    MANIFEST_COMPILED = "MANIFEST_COMPILED"
    NEEDS_REVIEW = "NEEDS_REVIEW"


class CandidatePlacement(StrEnum):
    AFTER = "after"
    BRANCH = "branch"
    PARALLEL = "parallel"


class BranchPathSpec(StrictModel):
    """One path in an atomic-node branch group.

    ``$candidate`` is the reserved target for the candidate node that will be
    created by the selection action. Other targets must already exist in the
    focused block draft.
    """

    target_node_id: str = Field(min_length=1)
    condition: ConditionExpression
    is_default: bool = False

    @model_validator(mode="after")
    def validate_condition(self) -> BranchPathSpec:
        if self.is_default and self.condition.operator is not ConditionOperator.ALWAYS:
            raise ValueError("the default branch path requires an always condition")
        if not self.is_default and self.condition.operator is ConditionOperator.ALWAYS:
            raise ValueError("a non-default branch path requires a non-always condition")
        return self


class NextNodeCandidate(StrictModel):
    candidate_id: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    capability: CapabilityRef
    display_name: str
    placement: CandidatePlacement = CandidatePlacement.AFTER
    greedy_score: float = Field(ge=0)
    final_rank: int = Field(ge=1)
    ranking_mode: Literal["greedy", "model", "model_fallback"] = "greedy"
    reason: str
    requires: list[str] = Field(default_factory=list)
    provides: list[str] = Field(default_factory=list)
    covered_outputs: list[str] = Field(default_factory=list)
    missing_dependencies: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ConfirmBlueprintAction(StrictModel):
    action: Literal["confirm_blueprint"]
    proposal_id: str


class FocusBlockAction(StrictModel):
    action: Literal["focus_block"]
    block_id: str


class ReturnParentAction(StrictModel):
    action: Literal["return_parent"]


class SelectCandidateAction(StrictModel):
    action: Literal["select_candidate"]
    candidate_id: str
    placement: CandidatePlacement = CandidatePlacement.AFTER
    source_node_ids: list[str] = Field(default_factory=list, max_length=10)
    branch_paths: list[BranchPathSpec] = Field(default_factory=list, max_length=10)
    parallel_branch_node_ids: list[str] = Field(default_factory=list, max_length=10)
    parallel_join_target_id: str | None = None

    @model_validator(mode="after")
    def validate_placement(self) -> SelectCandidateAction:
        if self.placement is CandidatePlacement.AFTER:
            if self.branch_paths or self.parallel_branch_node_ids or self.parallel_join_target_id:
                raise ValueError("serial placement cannot carry branch or parallel metadata")
            return self
        if len(self.source_node_ids) != 1:
            raise ValueError("branch and parallel placement require exactly one fork source")
        if self.placement is CandidatePlacement.BRANCH:
            if self.parallel_branch_node_ids or self.parallel_join_target_id:
                raise ValueError("conditional placement cannot carry parallel metadata")
            if len(self.branch_paths) < 2:
                raise ValueError("a conditional branch requires at least two complete paths")
            if sum(path.is_default for path in self.branch_paths) != 1:
                raise ValueError("a conditional branch requires exactly one default path")
            if sum(path.target_node_id == "$candidate" for path in self.branch_paths) != 1:
                raise ValueError("a conditional branch must place the candidate exactly once")
            return self
        if self.branch_paths:
            raise ValueError("parallel placement cannot carry conditional metadata")
        if self.parallel_join_target_id is None:
            raise ValueError("parallel placement requires an AND join target")
        targets = [*self.parallel_branch_node_ids, "$candidate"]
        if len(targets) < 2 or len(targets) != len(set(targets)):
            raise ValueError("parallel placement requires at least two unique branches")
        return self


class RejectCandidateAction(StrictModel):
    action: Literal["reject_candidate"]
    candidate_id: str


class FinishBlockAction(StrictModel):
    action: Literal["finish_block"]
    block_id: str


class UndoConstructionAction(StrictModel):
    action: Literal["undo"]


ConstructionAction = Annotated[
    ConfirmBlueprintAction
    | FocusBlockAction
    | ReturnParentAction
    | SelectCandidateAction
    | RejectCandidateAction
    | FinishBlockAction
    | UndoConstructionAction,
    Field(discriminator="action"),
]


class ConstructionState(StrictModel):
    phase: ConstructionPhase = ConstructionPhase.PROPOSE_BLUEPRINT
    blueprint_revision: int = Field(default=0, ge=0)
    focused_block_id: str | None = None
    focused_node_ids: list[str] = Field(default_factory=list, max_length=10)
    available_fields: list[str] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    rejected_candidate_ids: list[str] = Field(default_factory=list)
    pending_proposal_id: str | None = None
    block_access: list[BlockAccessReport] = Field(default_factory=list, max_length=12)


class BlueprintProposal(StrictModel):
    proposal_id: str
    base_revision: int = Field(ge=0)
    candidate: SolutionBlueprint
    score: float = Field(ge=0)
    reason: str
    validation: GraphValidationReport


class BlockGraphProposal(StrictModel):
    proposal_id: str
    block_id: str
    base_revision: int = Field(ge=0)
    commands: list[GraphCommand] = Field(default_factory=list)
    candidate: BlockSubgraphDraft
    change_summary: list[str] = Field(default_factory=list)
    validation: GraphValidationReport
