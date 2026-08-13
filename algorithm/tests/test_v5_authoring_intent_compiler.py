from agent_contracts import (
    AuthoringIntent,
    GoalDefinition,
    resource_content_sha256,
)
from algorithm_api.v5_authoring_session_service import (
    _full_graph_operations,
    _object_schema,
    _slug,
    _to_business_step,
)
from algorithm_core import StageFirstAuthoringService
from workflow_core import V5CandidateService


def _intent(steps: list[dict[str, object]]) -> AuthoringIntent:
    return AuthoringIntent.model_validate(
        {
            "workflow_name": "review",
            "goal": {"outcome": "Accepted output", "success_measures": ["ok"], "constraints": []},
            "steps": steps,
        }
    )


def _step(
    key: str,
    *,
    depends_on: list[str] | None = None,
    acceptance: list[str] | None = None,
) -> dict[str, object]:
    return {
        "key": key,
        "name": key.replace("_", " ").title(),
        "objective": f"Complete {key}",
        "depends_on": depends_on or [],
        "input_fields": [
            {"name": "request", "type": "string", "required": True, "description": None}
        ],
        "output_fields": [
            {"name": "report", "type": "string", "required": True, "description": None}
        ],
        "acceptance": acceptance or ["Output matches the contract"],
    }


def test_intent_maps_to_business_steps_and_object_schemas() -> None:
    intent = _intent([_step("acquire_sources"), _step("summarize", depends_on=["acquire_sources"])])
    steps = [_to_business_step(step) for step in intent.steps]
    assert steps[0].key == "acquire_sources"
    assert steps[1].depends_on == ("acquire_sources",)
    assert steps[0].input_schema["required"] == ["request"]
    assert steps[0].acceptance[0].description == "Output matches the contract"
    assert steps[0].acceptance[0].validator_ref.version == 1


def test_compiled_graph_is_complete_and_acceptance_criteria_are_valid() -> None:
    intent = _intent(
        [
            _step("acquire_sources"),
            _step("synthesize", depends_on=["acquire_sources"]),
            _step("publish", depends_on=["acquire_sources", "synthesize"]),
        ]
    )
    steps = [_to_business_step(step) for step in intent.steps]
    graph = StageFirstAuthoringService().propose(
        workflow_id=_slug(intent.workflow_name),
        name=intent.workflow_name,
        goal=GoalDefinition(
            outcome=intent.goal.outcome,
            success_measures=intent.goal.success_measures,
            constraints=intent.goal.constraints,
        ),
        steps=steps,
        source_message_ids=["turn-1"],
    )
    assert len([node for node in graph.nodes if node.kind == "STAGE"]) == 3
    assert any(node.id == "join_publish" for node in graph.nodes)
    assert graph.entrypoints[0].input_schema["required"] == ["request"]
    assert graph.entrypoints[0].output_schema["required"] == ["report"]
    assert graph.metadata["planning_strategy"] == "stage_first"


def test_full_graph_operations_reproduce_candidate() -> None:
    intent = _intent([_step("acquire_sources")])
    steps = [_to_business_step(step) for step in intent.steps]
    service = StageFirstAuthoringService()
    base = service.propose(
        workflow_id="review",
        name="Review",
        goal=GoalDefinition(outcome="old", success_measures=["old"], constraints=[]),
        steps=steps,
        source_message_ids=["turn-1"],
    )
    candidate = service.propose(
        workflow_id="review",
        name="New review",
        goal=GoalDefinition(outcome="new", success_measures=["new"], constraints=[]),
        steps=steps,
        source_message_ids=["turn-2"],
    )
    assert _full_graph_operations(base, candidate)
    from datetime import UTC, datetime

    from agent_contracts import WorkflowPatch, WorkflowRevision

    patch = WorkflowPatch(
        id="00000000-0000-0000-0000-000000000001",
        workflow_id=base.id,
        base_revision=1,
        base_content_sha256=resource_content_sha256(base),
        operations=_full_graph_operations(base, candidate),
        content_sha256="0" * 64,
        source_message_ids=["turn-2"],
        created_by="designer",
        created_at=datetime(2026, 8, 12, tzinfo=UTC),
    )
    patch = patch.model_copy(update={"content_sha256": resource_content_sha256(patch)})
    revision = WorkflowRevision(
        id=__import__("uuid").UUID(int=7),
        workspace_id=__import__("uuid").UUID(int=2),
        workflow_id=base.id,
        revision=1,
        graph=base,
        content_hash=resource_content_sha256(base),
        created_by="designer",
        created_at=datetime(2026, 8, 12, tzinfo=UTC),
    )
    view = V5CandidateService().propose_workflow(revision, patch)
    assert view.candidate_graph.name == "New review"
    assert view.candidate_graph.goal.outcome == "new"
    assert view.validation_report.valid


def test_unknown_dependency_is_rejected() -> None:
    intent = _intent([_step("summarize", depends_on=["missing"])])
    steps = [_to_business_step(step) for step in intent.steps]
    try:
        StageFirstAuthoringService().propose(
            workflow_id="review",
            name="Review",
            goal="Accepted output",
            steps=steps,
            source_message_ids=["turn-1"],
        )
    except ValueError as exc:
        assert "unknown dependency" in str(exc)
    else:
        raise AssertionError("unknown dependency was accepted")


def test_object_schema_marks_optional_fields() -> None:
    from agent_contracts import AuthoringFieldIntent

    schema = _object_schema(
        [
            AuthoringFieldIntent(name="required_field", type="string", required=True),
            AuthoringFieldIntent(
                name="optional_field",
                type="number",
                required=False,
                description="optional",
            ),
        ]
    )
    assert schema["required"] == ["required_field"]
    assert schema["properties"]["optional_field"]["description"] == "optional"  # type: ignore[index]
