from __future__ import annotations

from agent_contracts import (
    AgentDefinition,
    AgentEntrypoint,
    AgentVersion,
    BusinessCapabilityNode,
    BusinessCapabilityTree,
    DependencyLock,
    EvaluationCheck,
    EvaluationReport,
    ScenarioDesign,
    WorkflowEdge,
    WorkflowEntrypoint,
    WorkflowGraph,
    WorkflowNode,
    WorkflowNodeKind,
    WorkflowNodeRef,
)
from algorithm_core.asset_intelligence import AgentAssetIntelligence


def _version(*, evaluation_evidence: list[str] | None = None) -> AgentVersion:
    graph = WorkflowGraph(
        id="search.workflow",
        name="Search",
        entrypoints=[WorkflowEntrypoint(id="default", start_node="start")],
        nodes=[
            WorkflowNode(id="start", kind=WorkflowNodeKind.START),
            WorkflowNode(
                id="search",
                kind=WorkflowNodeKind.CAPABILITY,
                ref=WorkflowNodeRef(id="paper.search", version="1.0.0", content_sha256="1" * 64),
            ),
            WorkflowNode(id="end", kind=WorkflowNodeKind.END),
        ],
        edges=[
            WorkflowEdge(id="start_search", source="start", target="search"),
            WorkflowEdge(id="search_end", source="search", target="end"),
        ],
    )
    evidence = evaluation_evidence or []
    return AgentVersion(
        id="version-1",
        agent_id="research-agent",
        version="1.0.0",
        approved_revision_id="revision-1",
        approved_content_hash="2" * 64,
        manifest_sha256="3" * 64,
        package_sha256="4" * 64,
        object_key="agent-releases/research-agent/1.0.0.zip",
        agent=AgentDefinition(
            id="research-agent",
            name="Research Agent",
            objective="Find papers",
        ),
        capability_tree=BusinessCapabilityTree(
            root_name="Research Agent",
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
                content_sha256="1" * 64,
            )
        ],
        evaluation_report=EvaluationReport(
            id="evaluation-1",
            passed=True,
            profile="agent-release",
            checks=[
                EvaluationCheck(
                    id="graph:search",
                    status="passed",
                    evidence_ids=evidence,
                )
            ],
            evidence_ids=evidence,
        ),
        compiler_version="2.0.0",
    )


def test_asset_intelligence_never_marks_verified_without_evidence() -> None:
    report = AgentAssetIntelligence().analyze(_version())

    assert report.capabilities[0].status == "implemented"
    assert report.scenarios[0].status == "supported"


def test_asset_intelligence_requires_delivery_evidence_for_delivered_status() -> None:
    report = AgentAssetIntelligence().analyze(
        _version(evaluation_evidence=["evaluation-artifact-1"]),
        delivery_evidence={
            "capability:paper.search": ["project-release-1"],
            "scenario:search": ["acceptance-1"],
        },
    )

    assert report.capabilities[0].status == "delivered"
    assert report.capabilities[0].evidence_ids == [
        "evaluation-artifact-1",
        "project-release-1",
    ]
    assert report.scenarios[0].status == "delivered"


def test_version_diff_reports_capability_and_entrypoint_changes() -> None:
    previous = _version(evaluation_evidence=["evaluation-artifact-1"])
    current = previous.model_copy(
        update={
            "version": "1.1.0",
            "dependency_locks": [],
            "entrypoints": [],
        }
    )

    diff = AgentAssetIntelligence().diff(previous, current)

    assert diff.removed_capabilities == ["paper.search@1.0.0"]
    assert diff.removed_entrypoints == ["search"]
    assert diff.breaking_changes == [
        "capability removed: paper.search@1.0.0",
        "entrypoint removed: search",
    ]


def test_evolution_proposal_requires_cross_project_reuse_evidence() -> None:
    intelligence = AgentAssetIntelligence()

    assert intelligence.propose_evolution(
        _version(),
        customization_id="report.specialized",
        source_project_solution_versions=["solution-1"],
        reuse_evidence=["customer-request-1"],
    ) is None
    proposal = intelligence.propose_evolution(
        _version(),
        customization_id="report.specialized",
        source_project_solution_versions=["solution-1", "solution-2"],
        reuse_evidence=["customer-request-1", "customer-request-2"],
    )

    assert proposal is not None
    assert proposal.target_agent_id == "research-agent"
    assert proposal.review_status == "proposed"
