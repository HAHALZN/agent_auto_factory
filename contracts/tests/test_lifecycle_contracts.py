from __future__ import annotations

import pytest
from agent_contracts import (
    AgentDefinition,
    AgentDesignProposal,
    AgentDraftRevision,
    AgentEntrypoint,
    BusinessCapabilityNode,
    BusinessCapabilityTree,
    PlanningFeedback,
    ScenarioDesign,
    WorkflowDraft,
    WorkflowEdge,
    WorkflowEntrypoint,
    WorkflowGraph,
    WorkflowNode,
    WorkflowNodeKind,
    content_sha256,
)
from pydantic import ValidationError


def test_planning_feedback_preserves_context_and_selection_evidence() -> None:
    feedback = PlanningFeedback(
        id="feedback-1",
        workspace_id="workspace-1",
        session_id="session-1",
        draft_id="draft-1",
        scenario_id="literature-download",
        subject_ids=["paper.search", "paper.download"],
        candidate_subject_ids=["paper.analyze", "paper.search", "paper.download"],
        selected_subject_ids=["paper.search", "paper.download"],
        outcome="run_succeeded",
        replacement_reason="download path chosen instead of analysis",
        run_result={"status": "SUCCEEDED"},
        delivery_result={"accepted": True},
    )

    assert feedback.scenario_id == "literature-download"
    assert feedback.selected_subject_ids == ["paper.search", "paper.download"]
    assert feedback.delivery_result == {"accepted": True}


def _workflow(workflow_id: str, scenario_id: str) -> WorkflowDraft:
    return WorkflowDraft(
        id=workflow_id,
        session_id="session-1",
        graph=WorkflowGraph(
            id=f"{scenario_id}.workflow",
            name=f"{scenario_id} workflow",
            entrypoints=[WorkflowEntrypoint(id="default", start_node="start")],
            nodes=[
                WorkflowNode(id="start", kind=WorkflowNodeKind.START),
                WorkflowNode(id="end", kind=WorkflowNodeKind.END),
            ],
            edges=[WorkflowEdge(id="finish", source="start", target="end")],
        ),
    )


def _proposal() -> AgentDesignProposal:
    workflow = _workflow("workflow-search", "search")
    return AgentDesignProposal(
        id="proposal-1",
        workspace_id="workspace-1",
        requirement_revision=3,
        agent=AgentDefinition(
            id="research-agent",
            name="Research Agent",
            objective="Find and download papers",
            target_users=["researcher"],
        ),
        capability_tree=BusinessCapabilityTree(
            root_name="Research Agent",
            nodes=[
                BusinessCapabilityNode(
                    id="literature-acquisition",
                    name="Literature acquisition",
                    scenario_ids=["search"],
                )
            ],
        ),
        scenarios=[
            ScenarioDesign(
                id="search",
                name="Search and download",
                objective="Download a matching paper",
                acceptance_criteria=["A local artifact is produced"],
                workflow_draft_ids=[workflow.id],
            )
        ],
        workflow_drafts=[workflow],
        entrypoints=[
            AgentEntrypoint(
                id="search",
                scenario_id="search",
                workflow_draft_id=workflow.id,
                workflow_entrypoint_id="default",
            )
        ],
    )


def test_agent_design_proposal_rejects_scenario_without_a_real_workflow() -> None:
    payload = _proposal().model_dump(mode="json")
    payload["scenarios"][0]["workflow_draft_ids"] = ["missing-workflow"]

    with pytest.raises(ValidationError, match="unknown workflow draft"):
        AgentDesignProposal.model_validate(payload)


def test_agent_design_proposal_rejects_capability_without_scenario_coverage() -> None:
    payload = _proposal().model_dump(mode="json")
    payload["capability_tree"]["nodes"][0]["scenario_ids"] = []

    with pytest.raises(ValidationError, match="serve at least one scenario"):
        AgentDesignProposal.model_validate(payload)


def test_agent_draft_revision_locks_the_exact_proposal_hash() -> None:
    proposal = _proposal()
    revision = AgentDraftRevision(
        id="revision-1",
        agent_id=proposal.agent.id,
        draft_id="draft-1",
        revision=1,
        proposal=proposal,
        content_hash=content_sha256(proposal),
    )

    assert revision.content_hash == content_sha256(proposal)
    with pytest.raises(ValidationError, match="content hash does not match"):
        AgentDraftRevision(
            id="revision-invalid",
            agent_id=proposal.agent.id,
            draft_id="draft-1",
            revision=2,
            proposal=proposal,
            content_hash="0" * 64,
        )
