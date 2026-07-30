from __future__ import annotations

from agent_contracts import (
    AgentDefinition,
    AgentEntrypoint,
    AgentVersion,
    BusinessCapabilityNode,
    BusinessCapabilityTree,
    DependencyLock,
    EvaluationReport,
    ProjectRequirements,
    ScenarioDesign,
    WorkflowEdge,
    WorkflowEntrypoint,
    WorkflowGraph,
    WorkflowNode,
    WorkflowNodeKind,
)
from algorithm_core.project_planning import ProjectSolutionOrchestrator


def _version(version_id: str, *, deployment_modes: list[str]) -> AgentVersion:
    graph = WorkflowGraph(
        id=f"{version_id}.workflow",
        name="Search",
        entrypoints=[WorkflowEntrypoint(id="default", start_node="start")],
        nodes=[
            WorkflowNode(id="start", kind=WorkflowNodeKind.START),
            WorkflowNode(id="end", kind=WorkflowNodeKind.END),
        ],
        edges=[WorkflowEdge(id="finish", source="start", target="end")],
    )
    return AgentVersion(
        id=version_id,
        agent_id=f"agent-{version_id}",
        version="1.0.0",
        approved_revision_id="revision-1",
        approved_content_hash="1" * 64,
        manifest_sha256="2" * 64,
        package_sha256="3" * 64,
        object_key=f"{version_id}.zip",
        agent=AgentDefinition(
            id=f"agent-{version_id}",
            name=version_id,
            objective="Find papers",
            deployment_modes=deployment_modes,
        ),
        capability_tree=BusinessCapabilityTree(
            root_name=version_id,
            nodes=[
                BusinessCapabilityNode(
                    id="literature",
                    name="Literature",
                    scenario_ids=["search"],
                    atomic_capability_refs=["paper.search"],
                )
            ],
        ),
        scenarios=[
            ScenarioDesign(
                id="search",
                name="Search",
                objective="Find papers",
                acceptance_criteria=["Results returned"],
                workflow_draft_ids=["workflow-search"],
            )
        ],
        workflow_graphs=[graph],
        workflow_bindings={"workflow-search": graph.id},
        entrypoints=[
            AgentEntrypoint(
                id="search",
                scenario_id="search",
                workflow_draft_id="workflow-search",
                workflow_entrypoint_id="default",
            )
        ],
        dependency_locks=[
            DependencyLock(
                kind="capability",
                subject_id="paper.search",
                version="1.0.0",
                content_sha256="4" * 64,
            )
        ],
        evaluation_report=EvaluationReport(
            id="evaluation-1",
            passed=True,
            profile="release",
            evidence_ids=["evaluation-evidence-1"],
        ),
        compiler_version="2.0.0",
    )


def test_project_matcher_hard_filters_deployment_before_ranking() -> None:
    local = _version("local", deployment_modes=["on_premise"])
    cloud = _version("cloud", deployment_modes=["cloud"])
    requirements = ProjectRequirements(
        objective="Hospital literature retrieval",
        required_scenario_ids=["search"],
        required_capability_ids=["paper.search"],
        deployment_mode="on_premise",
    )

    proposals = ProjectSolutionOrchestrator().propose(
        proposal_id="project-proposal",
        project_id="project-1",
        workspace_id="workspace-1",
        requirements=requirements,
        candidate_versions=[cloud, local],
    )

    assert [proposal.base_agent_version_id for proposal in proposals] == ["local"]
    assert proposals[0].capability_bindings[0].binding_type == "inherited"
    assert local.dependency_locks[0].subject_id == "paper.search"


def test_project_matcher_never_returns_a_candidate_missing_required_capability() -> None:
    candidate = _version("candidate", deployment_modes=["on_premise"])
    requirements = ProjectRequirements(
        objective="Download papers",
        required_scenario_ids=["search"],
        required_capability_ids=["paper.download"],
        deployment_mode="on_premise",
    )

    assert ProjectSolutionOrchestrator().propose(
        proposal_id="project-proposal",
        project_id="project-1",
        workspace_id="workspace-1",
        requirements=requirements,
        candidate_versions=[candidate],
    ) == []


def test_project_specific_capability_requires_a_workflow_definition_before_compile() -> None:
    candidate = _version("candidate", deployment_modes=["on_premise"])
    requirements = ProjectRequirements(
        objective="Hospital-specific report",
        required_scenario_ids=["search"],
        required_capability_ids=["paper.search"],
        project_specific_capability_ids=["hospital.report"],
        deployment_mode="on_premise",
    )

    proposal = ProjectSolutionOrchestrator().propose(
        proposal_id="project-proposal",
        project_id="project-1",
        workspace_id="workspace-1",
        requirements=requirements,
        candidate_versions=[candidate],
    )[0]

    assert proposal.pending_decisions[0].fact_key == "project.workflow_definition"
