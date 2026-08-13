from datetime import UTC, datetime, timedelta
from uuid import UUID

from agent_contracts import (
    AcceptanceCriterion,
    ActionContract,
    ActionDefinition,
    ProcessMetricObservation,
    ResourceRefV5,
    StageFlowEdge,
    StageFlowSpec,
    resource_content_sha256,
)
from algorithm_core import (
    BusinessStepIntent,
    StageFirstAuthoringService,
    suggest_stage_boundaries,
    suggestion_patch,
)
from workflow_core import apply_workflow_operations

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
        source_message_ids=["message-1"],
    )


def _graph():  # type: ignore[no-untyped-def]
    graph = StageFirstAuthoringService().propose(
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
    node_index = next(index for index, node in enumerate(graph.nodes) if node.kind == "STAGE")
    node = graph.nodes[node_index]
    assert node.kind == "STAGE"
    stage = node.stage.model_copy(
        update={
            "flow": StageFlowSpec(
                actions=[
                    _action("collect", "request", "draft"),
                    _action("approve", "draft", "report"),
                ],
                edges=[
                    StageFlowEdge(
                        id="collect_approve",
                        source_action_id="collect",
                        target_action_id="approve",
                    )
                ],
                entry_action_ids=["collect"],
                completion_action_ids=["approve"],
            )
        }
    )
    nodes = list(graph.nodes)
    nodes[node_index] = node.model_copy(update={"stage": stage})
    return graph.model_copy(update={"nodes": nodes})


def _metric(name: str, value: float, item_id: int) -> ProcessMetricObservation:
    graph = _graph()
    draft = ProcessMetricObservation(
        id=UUID(int=item_id),
        workflow_revision_ref=ResourceRefV5(
            id=graph.id, version=graph.revision, content_sha256=resource_content_sha256(graph)
        ),
        stage_id="stage_1_review",
        action_contract_ref=ResourceRefV5(
            id="collect", version=1, content_sha256="b" * 64
        ),
        snapshot_ref=ResourceRefV5(
            id="snapshot:review", version=1, content_sha256="c" * 64
        ),
        window_version=1,
        metric_name=name,
        metric_value=value,
        sample_count=50,
        dimensions={"redacted": True},
        window_start=NOW,
        window_end=NOW + timedelta(days=7),
        content_sha256="0" * 64,
    )
    return draft.model_copy(update={"content_sha256": resource_content_sha256(draft)})


def test_repeated_handoff_and_checkpoint_reuse_propose_valid_split_patch() -> None:
    graph = _graph()
    suggestions = suggest_stage_boundaries(
        graph,
        [
            _metric("handoff_rate", 0.4, 1),
            _metric("checkpoint_reuse_rate", 0.3, 2),
        ],
    )
    assert len(suggestions) == 1
    suggestion = suggestions[0]
    assert suggestion.reason_codes == ("CROSS_TEAM_HANDOFF", "CHECKPOINT_REUSE")
    assert suggestion.status == "PROPOSED"

    candidate = apply_workflow_operations(graph, list(suggestion.operations))
    assert len([node for node in candidate.nodes if node.kind == "STAGE"]) == 2
    assert len([node for node in graph.nodes if node.kind == "STAGE"]) == 1


def test_suggestion_materializes_normal_unconfirmed_patch_only() -> None:
    graph = _graph()
    suggestion = suggest_stage_boundaries(
        graph, [_metric("handoff_rate", 0.4, 1)]
    )[0]
    patch = suggestion_patch(suggestion, actor_id="designer", created_at=NOW)
    assert patch.status == "PROPOSED"
    assert patch.base_revision == graph.revision
    assert patch.content_sha256 == resource_content_sha256(patch)


def test_insufficient_samples_do_not_propose_boundary() -> None:
    graph = _graph()
    metric = _metric("handoff_rate", 1.0, 1).model_copy(update={"sample_count": 19})
    assert suggest_stage_boundaries(graph, [metric]) == []
