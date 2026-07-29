from __future__ import annotations

from agent_contracts import (
    CapabilityKind,
    CapabilityManifest,
    CapabilityStatus,
    RequirementSpec,
    SolutionManifest,
)
from agent_contracts.solutions import ManifestEdge, ManifestEntrypoint, ManifestNode
from algorithm_core.catalog import CapabilityCatalog
from algorithm_core.constrained_planning import ConstrainedGraphPlanner, extract_reusable_subgraph
from algorithm_core.validation import AlgorithmManifestValidator


def capability(
    capability_id: str,
    *,
    requires: list[str],
    provides: list[str],
    side_effect_mode: str = "none",
) -> CapabilityManifest:
    return CapabilityManifest(
        id=capability_id,
        version="1.0.0",
        owner="test",
        kind=CapabilityKind.TOOL,
        status=CapabilityStatus.VERIFIED,
        display_name=capability_id,
        description=f"{capability_id} for customer risk workflow",
        tags=["customer", "risk"],
        input_schema={
            "type": "object",
            "properties": {field: {} for field in requires},
            "required": requires,
        },
        output_schema={"type": "object", "properties": {field: {} for field in provides}},
        requires=requires,
        provides=provides,
        executor_ref=capability_id,
        idempotency="inherent",
        side_effects={
            "mode": side_effect_mode,
            "requires_approval": side_effect_mode in {"write", "external"},
        },
    )


def requirement(*, output: str = "result") -> RequirementSpec:
    return RequirementSpec(
        business_goal="客户风险分析",
        audience_roles=["业务人员"],
        input_schema={
            "type": "object",
            "properties": {"message": {}},
            "required": ["message"],
        },
        output_schema={
            "type": "object",
            "properties": {output: {}},
            "required": [output],
        },
    )


def test_constrained_planner_honours_side_effect_filter_and_emits_operations() -> None:
    read = capability("risk.read", requires=["message"], provides=["result"])
    write = capability(
        "risk.write",
        requires=["message"],
        provides=["result"],
        side_effect_mode="write",
    )
    planner = ConstrainedGraphPlanner(CapabilityCatalog([read, write]))

    result = planner.plan(
        requirement(),
        solution_version="1.0.0",
        user_message="只读分析客户风险，不要写入系统",
        historical_manifests=[],
        workspace_id=None,
        permissions=frozenset(),
    )

    assert result.recommended is not None
    assert [node.capability.id for node in result.recommended.manifest.nodes] == ["risk.read"]
    assert result.recommended.operations[0].op == "insert_after"
    assert all(item.source_id != "risk.write" for item in result.retrieval_explanations)


def test_historical_subgraph_is_closed_over_dependencies() -> None:
    extract = capability("document.extract", requires=["message"], provides=["content"])
    analyze = capability("risk.analyze", requires=["content"], provides=["result"])
    notify = capability("notify.send", requires=["result"], provides=["notification"])
    catalog = CapabilityCatalog([extract, analyze, notify])
    manifest = SolutionManifest(
        id="customer-risk-history",
        version="1.0.0",
        name="Customer risk history",
        entrypoints=[
            ManifestEntrypoint(
                name="main",
                input_schema_ref="inline://input",
                output_schema_ref="inline://output",
                start_nodes=["extract"],
            )
        ],
        nodes=[
            ManifestNode(id="extract", capability={"id": "document.extract", "version": "1.0.0"}),
            ManifestNode(id="analyze", capability={"id": "risk.analyze", "version": "1.0.0"}),
            ManifestNode(id="notify", capability={"id": "notify.send", "version": "1.0.0"}),
        ],
        edges=[
            ManifestEdge(source="extract", target="analyze"),
            ManifestEdge(source="analyze", target="notify"),
        ],
    )

    subgraph = extract_reusable_subgraph(manifest, {"result"}, catalog)

    assert subgraph is not None
    assert [node.id for node in subgraph.nodes] == ["extract", "analyze"]
    assert [(edge.source, edge.target) for edge in subgraph.edges] == [("extract", "analyze")]


def test_data_flow_unions_fields_at_an_and_parallel_join() -> None:
    left = capability("branch.left", requires=["message"], provides=["left_value"])
    right = capability("branch.right", requires=["message"], provides=["right_value"])
    join = capability("branch.join", requires=["left_value"], provides=["result"])
    catalog = CapabilityCatalog([left, right, join])
    manifest = SolutionManifest(
        id="parallel-unsafe",
        version="1.0.0",
        name="parallel unsafe",
        entrypoints=[
            ManifestEntrypoint(
                name="main",
                input_schema_ref="inline://input",
                output_schema_ref="inline://output",
                start_nodes=["left", "right"],
            )
        ],
        nodes=[
            ManifestNode(id="left", capability={"id": "branch.left", "version": "1.0.0"}),
            ManifestNode(id="right", capability={"id": "branch.right", "version": "1.0.0"}),
            ManifestNode(id="join", capability={"id": "branch.join", "version": "1.0.0"}),
        ],
        edges=[
            ManifestEdge(source="left", target="join"),
            ManifestEdge(source="right", target="join"),
        ],
    )

    AlgorithmManifestValidator(catalog).validate(manifest, required_outputs=["result"])
