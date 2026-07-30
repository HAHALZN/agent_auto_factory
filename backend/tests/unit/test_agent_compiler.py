from __future__ import annotations

import io
import zipfile
from datetime import UTC, datetime

import pytest
from agent_contracts import (
    AgentDefinition,
    AgentDesignProposal,
    AgentDraftRevision,
    AgentEntrypoint,
    BusinessCapabilityNode,
    BusinessCapabilityTree,
    EvaluationCheck,
    EvaluationReport,
    ScenarioDesign,
    WorkflowDraft,
    WorkflowEdge,
    WorkflowEntrypoint,
    WorkflowGraph,
    WorkflowNode,
    WorkflowNodeKind,
    content_sha256,
)
from control_api.agent_compiler import build_agent_release_package, validate_approved_revision


def _proposal() -> AgentDesignProposal:
    draft = WorkflowDraft(
        id="workflow-search",
        session_id="session-1",
        graph=WorkflowGraph(
            id="search.workflow",
            name="Search workflow",
            entrypoints=[WorkflowEntrypoint(id="default", start_node="start")],
            nodes=[
                WorkflowNode(id="start", kind=WorkflowNodeKind.START),
                WorkflowNode(id="end", kind=WorkflowNodeKind.END),
            ],
            edges=[WorkflowEdge(id="finish", source="start", target="end")],
        ),
    )
    return AgentDesignProposal(
        id="proposal-1",
        workspace_id="workspace-1",
        requirement_revision=1,
        agent=AgentDefinition(
            id="research-agent",
            name="Research Agent",
            objective="Find papers",
        ),
        capability_tree=BusinessCapabilityTree(
            root_name="Research Agent",
            nodes=[
                BusinessCapabilityNode(
                    id="search",
                    name="Search",
                    scenario_ids=["search"],
                )
            ],
        ),
        scenarios=[
            ScenarioDesign(
                id="search",
                name="Search",
                objective="Find papers",
                acceptance_criteria=["Results are returned"],
                workflow_draft_ids=[draft.id],
            )
        ],
        workflow_drafts=[draft],
        entrypoints=[
            AgentEntrypoint(
                id="search",
                scenario_id="search",
                workflow_draft_id=draft.id,
                workflow_entrypoint_id="default",
            )
        ],
    )


def _approved_revision() -> AgentDraftRevision:
    proposal = _proposal()
    return AgentDraftRevision(
        id="revision-1",
        agent_id=proposal.agent.id,
        draft_id="draft-1",
        revision=1,
        proposal=proposal,
        content_hash=content_sha256(proposal),
        status="approved",
        approved_by="designer-1",
        approved_at=datetime(2026, 7, 30, tzinfo=UTC),
    )


def _evaluation() -> EvaluationReport:
    return EvaluationReport(
        id="evaluation-1",
        passed=True,
        profile="agent-release",
        checks=[EvaluationCheck(id="graph", status="passed")],
    )


def test_agent_release_package_is_deterministic_and_contains_all_compile_outputs() -> None:
    revision = _approved_revision()

    first = build_agent_release_package(
        revision,
        version="1.0.0",
        dependency_locks=[],
        evaluation_report=_evaluation(),
        compiler_version="2.0.0",
    )
    second = build_agent_release_package(
        revision,
        version="1.0.0",
        dependency_locks=[],
        evaluation_report=_evaluation(),
        compiler_version="2.0.0",
    )

    assert first.package_sha256 == second.package_sha256
    assert first.content == second.content
    with zipfile.ZipFile(io.BytesIO(first.content)) as archive:
        assert set(archive.namelist()) == {
            "agent/capability-tree.json",
            "agent/entrypoints.json",
            "agent/manifest.json",
            "agent/scenarios.json",
            "evaluation/report.json",
            "locks/dependencies.lock.json",
            "release/metadata.json",
            "workflows/workflow-search/execution-plans/default.json",
            "workflows/workflow-search/graph.json",
        }


def test_agent_compiler_rejects_stale_or_unapproved_revision() -> None:
    approved = _approved_revision()
    validate_approved_revision(
        approved,
        expected_revision=1,
        expected_content_hash=approved.content_hash,
    )

    with pytest.raises(ValueError, match="stale revision"):
        validate_approved_revision(
            approved,
            expected_revision=2,
            expected_content_hash=approved.content_hash,
        )
    with pytest.raises(ValueError, match="not approved"):
        validate_approved_revision(
            approved.model_copy(update={"status": "draft"}),
            expected_revision=1,
            expected_content_hash=approved.content_hash,
        )


def test_agent_package_compiles_every_graph_entrypoint_without_overwriting() -> None:
    revision = _approved_revision()
    draft = revision.proposal.workflow_drafts[0]
    graph = draft.graph.model_copy(
        update={
            "entrypoints": [
                *draft.graph.entrypoints,
                WorkflowEntrypoint(id="secondary", start_node="start"),
            ]
        }
    )
    changed_draft = draft.model_copy(update={"graph": graph})
    proposal = revision.proposal.model_copy(update={"workflow_drafts": [changed_draft]})
    changed_revision = revision.model_copy(
        update={"proposal": proposal, "content_hash": content_sha256(proposal)}
    )

    package = build_agent_release_package(
        changed_revision,
        version="1.0.0",
        dependency_locks=[],
        evaluation_report=_evaluation(),
        compiler_version="2.0.0",
    )

    assert set(package.execution_plans["workflow-search"]) == {"default", "secondary"}
    with zipfile.ZipFile(io.BytesIO(package.content)) as archive:
        assert "workflows/workflow-search/execution-plans/default.json" in archive.namelist()
        assert "workflows/workflow-search/execution-plans/secondary.json" in archive.namelist()
