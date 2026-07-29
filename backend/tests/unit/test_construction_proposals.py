from types import SimpleNamespace
from typing import Any

import pytest
from agent_contracts import (
    BlockSubgraphDraft,
    BlueprintBlock,
    BlueprintBlockStatus,
    BlueprintEdge,
    BuildStatus,
    ConstructionPhase,
    SolutionBlueprint,
)
from agent_sdk.db.models import Build, EditProposalRecord
from builder_api.errors import Conflict
from builder_api.main import _apply_construction_proposal, _undo_construction


def blueprint() -> SolutionBlueprint:
    return SolutionBlueprint(
        id="test.blueprint",
        version="1.0.0",
        name="test",
        blocks=[
            BlueprintBlock(
                id="work",
                display_name="Work",
                goal="Do the work",
            )
        ],
    )


@pytest.mark.asyncio
async def test_applying_blueprint_proposal_creates_first_revision() -> None:
    async def add_blueprint_revision(_: Build, __: SolutionBlueprint) -> SimpleNamespace:
        return SimpleNamespace(revision=1)

    repository: Any = SimpleNamespace(add_blueprint_revision=add_blueprint_revision)
    build = Build(
        status=BuildStatus.NEEDS_INPUT,
        current_blueprint_revision=None,
        construction_state={"phase": "WAIT_BLUEPRINT_CONFIRM", "blueprint_revision": 0},
    )
    proposal = EditProposalRecord(
        scope_type="blueprint",
        base_revision=0,
        validation={"valid": True},
        candidate_artifact=blueprint().model_dump(mode="json"),
        applied_revision=None,
    )

    await _apply_construction_proposal(repository, build, proposal)

    assert proposal.applied_revision == 1
    assert build.construction_state["phase"] == ConstructionPhase.SELECT_BLOCK
    assert build.construction_state["blueprint_revision"] == 1


@pytest.mark.asyncio
async def test_stale_block_proposal_is_rejected_without_overwrite() -> None:
    async def current_block_subgraph(_: Build, __: str) -> SimpleNamespace:
        return SimpleNamespace(revision=2)

    repository: Any = SimpleNamespace(current_block_subgraph=current_block_subgraph)
    build = Build(
        status=BuildStatus.NEEDS_INPUT,
        current_blueprint_revision=1,
        construction_state={"phase": "WAIT_PROPOSAL_APPLY", "blueprint_revision": 1},
    )
    proposal = EditProposalRecord(
        scope_type="block_subgraph",
        scope_id="work",
        base_revision=1,
        validation={"valid": True},
        candidate_artifact={"block_id": "work"},
        applied_revision=None,
    )

    with pytest.raises(Conflict, match="base revision is stale"):
        await _apply_construction_proposal(repository, build, proposal)


@pytest.mark.asyncio
async def test_undo_discards_an_unapplied_local_proposal_without_new_revision() -> None:
    repository: Any = SimpleNamespace()
    build = Build(
        status=BuildStatus.NEEDS_INPUT,
        current_blueprint_revision=1,
        construction_state={
            "phase": "WAIT_PROPOSAL_APPLY",
            "blueprint_revision": 1,
            "focused_block_id": "work",
            "pending_proposal_id": "proposal-1",
        },
    )

    await _undo_construction(repository, build)

    assert build.construction_state["phase"] == ConstructionPhase.RECOMMEND_NODE
    assert build.construction_state["pending_proposal_id"] is None


@pytest.mark.asyncio
async def test_editing_upstream_block_marks_configured_descendants_affected() -> None:
    captured: dict[str, SolutionBlueprint] = {}
    confirmed = {
        "status": BlueprintBlockStatus.CONFIRMED,
        "child_graph_revision": 1,
    }
    current_blueprint = SolutionBlueprint(
        id="serial.blueprint",
        version="1.0.0",
        name="serial",
        blocks=[
            BlueprintBlock(id="first", display_name="First", goal="First", **confirmed),
            BlueprintBlock(id="second", display_name="Second", goal="Second", **confirmed),
        ],
        edges=[BlueprintEdge(source="first", target="second")],
    )

    async def current_block_subgraph(_: Build, __: str) -> SimpleNamespace:
        return SimpleNamespace(revision=1)

    async def add_block_subgraph_revision(
        _: Build,
        __: BlockSubgraphDraft,
    ) -> SimpleNamespace:
        return SimpleNamespace(revision=2)

    async def current_blueprint_record(_: Build) -> SimpleNamespace:
        return SimpleNamespace(blueprint=current_blueprint.model_dump(mode="json"))

    async def add_blueprint_revision(
        _: Build,
        candidate: SolutionBlueprint,
    ) -> SimpleNamespace:
        captured["blueprint"] = candidate
        return SimpleNamespace(revision=2)

    repository: Any = SimpleNamespace(
        current_block_subgraph=current_block_subgraph,
        add_block_subgraph_revision=add_block_subgraph_revision,
        current_blueprint=current_blueprint_record,
        add_blueprint_revision=add_blueprint_revision,
    )
    build = Build(
        status=BuildStatus.NEEDS_INPUT,
        current_blueprint_revision=1,
        construction_state={"phase": "WAIT_PROPOSAL_APPLY", "blueprint_revision": 1},
    )
    proposal = EditProposalRecord(
        scope_type="block_subgraph",
        scope_id="first",
        base_revision=1,
        validation={"valid": True},
        candidate_artifact=BlockSubgraphDraft(
            block_id="first",
            revision=2,
        ).model_dump(mode="json"),
        applied_revision=None,
    )

    await _apply_construction_proposal(repository, build, proposal)

    statuses = {block.id: block.status for block in captured["blueprint"].blocks}
    assert statuses == {
        "first": BlueprintBlockStatus.DRAFT,
        "second": BlueprintBlockStatus.AFFECTED,
    }
