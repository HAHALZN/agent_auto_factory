from datetime import UTC, datetime
from uuid import UUID

from agent_contracts import (
    AcceptanceCriterion,
    ActionContract,
    ActionDefinition,
    HumanGateNodeV5,
    ResourceRefV5,
    StageFlowEdge,
    StageFlowPatch,
    StageFlowSpec,
    WorkflowEdgeV5,
    WorkflowPatch,
    resource_content_sha256,
)
from algorithm_core import BusinessStepIntent, StageFirstAuthoringService
from workflow_core import V5PatchValidator, validate_workflow_graph

NOW = datetime(2026, 8, 12, tzinfo=UTC)
ACCEPTANCE = AcceptanceCriterion(
    id="schema_valid",
    description="Output matches the contract",
    validator_ref=ResourceRefV5(
        id="validator.schema", version=1, content_sha256="a" * 64
    ),
)


def _schema(name: str) -> dict[str, object]:
    return {
        "type": "object",
        "properties": {name: {"type": "string"}},
        "required": [name],
    }


def _graph():  # type: ignore[no-untyped-def]
    return StageFirstAuthoringService().propose(
        workflow_id="review",
        name="Review",
        goal="Produce an accepted review",
        steps=(
            BusinessStepIntent(
                key="review",
                name="Review",
                objective="Review material",
                depends_on=(),
                input_schema=_schema("request"),
                output_schema=_schema("report"),
                acceptance=(ACCEPTANCE,),
            ),
        ),
        source_message_ids=("message-1",),
    )


def _workflow_patch(graph, operations) -> WorkflowPatch:  # type: ignore[no-untyped-def]
    patch = WorkflowPatch(
        id=str(UUID(int=10)),
        workflow_id=graph.id,
        base_revision=graph.revision,
        base_content_sha256=resource_content_sha256(graph),
        operations=operations,
        content_sha256="0" * 64,
        source_message_ids=["message-2"],
        created_by="designer",
        created_at=NOW,
    )
    return patch.model_copy(update={"content_sha256": resource_content_sha256(patch)})


def _stage_patch(graph, flow: StageFlowSpec) -> StageFlowPatch:  # type: ignore[no-untyped-def]
    stage_index = next(
        index for index, node in enumerate(graph.nodes) if node.kind == "STAGE"
    )
    patch = StageFlowPatch(
        id=str(UUID(int=11)),
        workflow_id=graph.id,
        stage_id=graph.nodes[stage_index].id,
        base_revision=graph.revision,
        base_content_sha256=resource_content_sha256(graph),
        operations=[
            {
                "op": "replace",
                "path": f"/nodes/{stage_index}/stage/flow",
                "value": flow.model_dump(mode="json"),
            }
        ],
        content_sha256="0" * 64,
        source_message_ids=["message-2"],
        created_by="designer",
        created_at=NOW,
    )
    return patch.model_copy(update={"content_sha256": resource_content_sha256(patch)})


def _action(action_id: str, input_name: str, output_name: str) -> ActionDefinition:
    return ActionDefinition(
        id=action_id,
        contract=ActionContract(
            id=action_id,
            version=1,
            name=action_id.title(),
            objective=f"Complete {action_id}",
            input_schema=_schema(input_name),
            standard_output_schema=_schema(output_name),
            acceptance=[ACCEPTANCE],
            failure_semantics=["Return for revision"],
            data_classification="INTERNAL",
        ),
        source_message_ids=["message-2"],
    )


def test_valid_stage_first_graph_passes_all_semantic_checks() -> None:
    assert validate_workflow_graph(_graph()).valid


def test_validator_rejects_unreachable_stage() -> None:
    graph = _graph()
    report = V5PatchValidator().validate_workflow_patch(
        graph,
        _workflow_patch(
            graph,
            [{"op": "replace", "path": "/edges/1/target", "value": "end"}],
        ),
    )
    assert ("WORKFLOW_UNREACHABLE", "/stages/stage_1_review") in {
        (issue.code, issue.path) for issue in report.errors
    }


def test_validator_rejects_missing_action_input() -> None:
    graph = _graph()
    first = _action("collect", "request", "sources")
    publish = _action("publish", "approved_report", "report")
    flow = StageFlowSpec(
        actions=[first, publish],
        edges=[
            StageFlowEdge(
                id="collect_publish",
                source_action_id="collect",
                target_action_id="publish",
            )
        ],
        entry_action_ids=["collect"],
        completion_action_ids=["publish"],
    )
    report = V5PatchValidator().validate_stage_flow_patch(graph, _stage_patch(graph, flow))
    assert [(issue.code, issue.path) for issue in report.errors] == [
        (
            "ACTION_INPUT_UNSATISFIED",
            "/stages/stage_1_review/flow/actions/publish/input_schema",
        )
    ]


def test_validator_rejects_action_cycle() -> None:
    graph = _graph()
    first = _action("first", "request", "middle")
    second = _action("second", "middle", "report")
    flow = StageFlowSpec(
        actions=[first, second],
        edges=[
            StageFlowEdge(
                id="first_second",
                source_action_id="first",
                target_action_id="second",
            ),
            StageFlowEdge(
                id="second_first",
                source_action_id="second",
                target_action_id="first",
            ),
        ],
        entry_action_ids=["first"],
        completion_action_ids=["second"],
    )
    report = V5PatchValidator().validate_stage_flow_patch(graph, _stage_patch(graph, flow))
    assert any(issue.code == "ACTION_CYCLE" for issue in report.errors)


def test_human_gate_is_a_decision_boundary_not_an_action() -> None:
    graph = _graph()
    gate = HumanGateNodeV5(
        id="approval",
        title="Approval",
        instructions="Choose approve or reject",
        decision_schema=_schema("decision"),
        routes=["approve", "reject"],
        metadata={"action_contract": {"id": "not_allowed"}},
    )
    stage = next(node for node in graph.nodes if node.kind == "STAGE")
    end = next(node for node in graph.nodes if node.kind == "END")
    candidate = graph.model_copy(
        update={
            "nodes": [graph.nodes[0], stage, gate, end],
            "edges": [
                graph.edges[0],
                WorkflowEdgeV5(id="stage_gate", source=stage.id, target=gate.id),
                WorkflowEdgeV5(
                    id="gate_approve",
                    source=gate.id,
                    target=end.id,
                    control={"type": "HUMAN_DECISION", "route": "approve"},
                ),
                WorkflowEdgeV5(
                    id="gate_reject",
                    source=gate.id,
                    target=stage.id,
                    control={"type": "HUMAN_DECISION", "route": "reject"},
                ),
            ],
        }
    )
    codes = {issue.code for issue in validate_workflow_graph(candidate).errors}
    assert "HUMAN_GATE_HAS_ACTION_CONTRACT" in codes


def test_validator_rejects_stale_and_mismatched_hash_before_application() -> None:
    graph = _graph()
    patch = _workflow_patch(
        graph,
        [{"op": "replace", "path": "/name", "value": "Updated"}],
    ).model_copy(update={"base_revision": 99, "base_content_sha256": "f" * 64})
    report = V5PatchValidator().validate_workflow_patch(graph, patch)
    assert {issue.code for issue in report.errors} == {
        "CONTENT_HASH_MISMATCH",
        "STALE_BASE_REVISION",
    }
