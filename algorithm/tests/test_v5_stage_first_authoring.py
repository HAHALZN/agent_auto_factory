from agent_contracts import (
    AcceptanceCriterion,
    ActionContract,
    ActionDefinition,
    ResourceRefV5,
    StageFlowEdge,
)
from algorithm_core import (
    BusinessStepIntent,
    StageFirstAuthoringService,
    refine_action_contract,
)

HASH = "a" * 64
SCHEMA_VALID = AcceptanceCriterion(
    id="schema_valid",
    description="Output matches the contract",
    validator_ref=ResourceRefV5(id="validator.schema", version=1, content_sha256=HASH),
)


def _schema(name: str) -> dict[str, object]:
    return {
        "type": "object",
        "properties": {name: {"type": "string"}},
        "required": [name],
    }


def _intent(
    key: str = "acquire_sources", depends_on: tuple[str, ...] = ()
) -> BusinessStepIntent:
    return BusinessStepIntent(
        key=key,
        name=key.replace("_", " ").title(),
        objective=f"Complete {key}",
        depends_on=depends_on,
        input_schema=_schema("query"),
        output_schema=_schema("sources"),
        acceptance=(SCHEMA_VALID,),
    )


def test_stage_first_proposal_creates_default_action_without_catalog_input() -> None:
    service = StageFirstAuthoringService()
    first = service.propose(
        workflow_id="literature_review",
        name="Literature review",
        goal="Produce an evidence-backed review",
        steps=(_intent(),),
        source_message_ids=("message-1",),
    )
    second = service.propose(
        workflow_id="literature_review",
        name="Literature review",
        goal="Produce an evidence-backed review",
        steps=(_intent(),),
        source_message_ids=("message-1",),
    )
    stage = next(node.stage for node in first.nodes if node.kind == "STAGE")
    action = stage.flow.actions[0]
    assert action.id == "default_action"
    assert action.contract.input_schema == stage.input_schema
    assert action.contract.standard_output_schema == stage.output_schema
    assert action.contract.acceptance == stage.acceptance
    assert first == second
    assert first.metadata == {
        "planning_strategy": "stage_first",
        "catalog_used_for_topology": False,
    }


def test_stage_first_rejects_duplicate_and_unknown_dependencies() -> None:
    service = StageFirstAuthoringService()
    kwargs = {
        "workflow_id": "review",
        "name": "Review",
        "goal": "Accepted output",
        "source_message_ids": ("message-1",),
    }
    try:
        service.propose(steps=(_intent(), _intent()), **kwargs)  # type: ignore[arg-type]
    except ValueError as exc:
        assert str(exc) == "duplicate business step key: acquire_sources"
    else:
        raise AssertionError("duplicate key was accepted")
    try:
        service.propose(
            steps=(_intent("summarize", ("missing",)),), **kwargs  # type: ignore[arg-type]
        )
    except ValueError as exc:
        assert str(exc) == "unknown dependency missing for stage summarize"
    else:
        raise AssertionError("unknown dependency was accepted")


def test_refinement_replaces_default_action_and_preserves_stage_boundary() -> None:
    graph = StageFirstAuthoringService().propose(
        workflow_id="review",
        name="Review",
        goal="Accepted output",
        steps=(_intent(),),
        source_message_ids=("message-1",),
    )
    stage = next(node.stage for node in graph.nodes if node.kind == "STAGE")
    collect = ActionDefinition(
        id="collect",
        contract=ActionContract(
            id="collect",
            version=1,
            name="Collect",
            objective="Collect sources",
            input_schema=_schema("query"),
            standard_output_schema=_schema("sources"),
            acceptance=[SCHEMA_VALID],
            failure_semantics=["Revise"],
            data_classification="INTERNAL",
        ),
        source_message_ids=["message-2"],
    )
    synthesize = ActionDefinition(
        id="synthesize",
        contract=ActionContract(
            id="synthesize",
            version=1,
            name="Synthesize",
            objective="Synthesize sources",
            input_schema=_schema("sources"),
            standard_output_schema=_schema("report"),
            acceptance=[SCHEMA_VALID],
            failure_semantics=["Revise"],
            data_classification="INTERNAL",
        ),
        source_message_ids=["message-2"],
    )
    refined = refine_action_contract(
        stage,
        actions=(collect, synthesize),
        edges=(
            StageFlowEdge(
                id="collect_synthesize",
                source_action_id="collect",
                target_action_id="synthesize",
            ),
        ),
    )
    assert [action.id for action in refined.flow.actions] == ["collect", "synthesize"]
    assert refined.id == stage.id
    assert refined.input_schema == stage.input_schema
    assert refined.output_schema == stage.output_schema
