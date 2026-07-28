from __future__ import annotations

import pytest
from agent_contracts import (
    AgentAnswer,
    BuildStatus,
    CapabilityAnswer,
    CapabilityKind,
    CapabilityManifest,
    CapabilityRef,
    CapabilityStatus,
    CreateBusinessTaskRequest,
    DesignSolutionPayload,
    DesignTurnResponseKind,
    DesignTurnResult,
    GraphEditProposal,
    GraphValidationReport,
    ModelRuntimeStatus,
    RequirementReadinessReport,
    RequirementSpec,
    SolutionManifest,
    content_sha256,
)
from agent_contracts.enums import DataSensitivity
from agent_contracts.runtime import CreateRunRequest
from agent_contracts.solutions import ManifestEdge, ManifestEntrypoint, ManifestNode
from agent_contracts.state_machine import BUILD_STATE_MACHINE, InvalidTransition
from pydantic import ValidationError


def capability_ref(name: str) -> CapabilityRef:
    return CapabilityRef(id=name, version="1.0.0")


def manifest(*, edges: list[ManifestEdge] | None = None) -> SolutionManifest:
    return SolutionManifest(
        id="generic.analysis",
        version="1.0.0",
        name="Generic Analysis",
        entrypoints=[
            ManifestEntrypoint(
                name="generate",
                input_schema_ref="schemas/generic-structured-input.v1.json",
                output_schema_ref="schemas/generic-structured-output.v1.json",
                start_nodes=["extract"],
            )
        ],
        nodes=[
            ManifestNode(id="extract", capability=capability_ref("document.extract")),
            ManifestNode(id="score", capability=capability_ref("evaluation.schema-validity")),
        ],
        edges=edges or [ManifestEdge(source="extract", target="score")],
    )


def test_contracts_reject_unknown_fields() -> None:
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        RequirementSpec.model_validate(
            {
                "business_goal": "Validate structured output",
                "audience_roles": ["operator"],
                "input_schema": {"type": "object"},
                "output_schema": {"type": "object"},
                "unknown": "must not be silently accepted",
            }
        )


def test_model_runtime_status_keeps_mode_consistent() -> None:
    configured = ModelRuntimeStatus(
        configured=True,
        mode="llm",
        model="structured-model",
    )
    assert configured.model == "structured-model"

    with pytest.raises(ValidationError, match="requires llm mode and model"):
        ModelRuntimeStatus(
            configured=True,
            mode="deterministic",
            model=None,
        )


def test_run_request_cannot_forge_workspace_from_body() -> None:
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        CreateRunRequest.model_validate(
            {
                "workspace_id": "forged-workspace",
                "thread_id": "thread-id",
                "solution_id": "generic.analysis",
                "solution_version": "1.0.0",
                "entrypoint": "generate",
                "input": {"message": "redacted"},
            }
        )


def test_requirement_cannot_confirm_with_blockers() -> None:
    requirement = RequirementSpec(
        business_goal="Validate structured output",
        audience_roles=["operator"],
        input_schema={"type": "object"},
        output_schema={"type": "object"},
        data_sensitivity=DataSensitivity.RESTRICTED,
        blocking_questions=["Which ruleset is approved?"],
    )
    assert requirement.can_confirm is False


def test_capability_rejects_uncontrolled_side_effects() -> None:
    with pytest.raises(ValidationError, match="require idempotency"):
        CapabilityManifest(
            id="external.write",
            version="1.0.0",
            owner="platform",
            kind=CapabilityKind.TOOL,
            status=CapabilityStatus.VERIFIED,
            input_schema={"type": "object"},
            output_schema={"type": "object"},
            executor_ref="external.write",
            side_effects={"mode": "external", "requires_approval": True},
        )


def test_manifest_hash_is_canonical() -> None:
    first = manifest()
    second = SolutionManifest.model_validate(first.model_dump(mode="json"))
    assert content_sha256(first) == content_sha256(second)


def test_manifest_rejects_unknown_nodes() -> None:
    with pytest.raises(ValidationError, match="unknown node"):
        manifest(edges=[ManifestEdge(source="extract", target="missing")])


def test_manifest_rejects_cycles() -> None:
    with pytest.raises(ValidationError, match="cycle"):
        manifest(
            edges=[
                ManifestEdge(source="extract", target="score"),
                ManifestEdge(source="score", target="extract"),
            ]
        )


def test_build_state_machine_rejects_publish_before_approval() -> None:
    with pytest.raises(InvalidTransition):
        BUILD_STATE_MACHINE.require_transition(BuildStatus.GENERATED, BuildStatus.PUBLISHED)
    BUILD_STATE_MACHINE.require_transition(BuildStatus.APPROVED, BuildStatus.PUBLISHED)


def test_design_payload_is_discriminated_and_bootstrap_revision_is_zero() -> None:
    spec = RequirementSpec(
        business_goal="Classify customer complaints",
        audience_roles=["designer"],
        input_schema={"type": "object", "properties": {"message": {}}},
        output_schema={"type": "object", "properties": {"result": {}}},
    )
    payload = DesignSolutionPayload(
        requirement=spec,
        requirement_version=1,
        manifest_revision=0,
        user_message=spec.business_goal,
    )
    request = CreateBusinessTaskRequest(
        task_type="DESIGN_SOLUTION",
        domain_type="build",
        domain_id="build-id",
        payload=payload,
    )
    assert request.payload.kind == "DESIGN_SOLUTION"
    proposal = GraphEditProposal(
        base_revision=0,
        commands=[],
        manifest=manifest(),
        validation=GraphValidationReport(valid=True),
    )
    assert proposal.base_revision == 0


def test_capability_answer_contract_cannot_carry_graph_mutations() -> None:
    spec = RequirementSpec(
        business_goal="Validate structured output",
        audience_roles=["designer"],
        input_schema={"type": "object", "properties": {"message": {}}},
        output_schema={"type": "object", "properties": {"result": {}}},
    )
    answer = CapabilityAnswer(
        selected_node_ids=["score"],
        capability_refs=[capability_ref("evaluation.schema-validity")],
        answer="The selected capability scores risk.",
        purpose="Calculate a risk assessment from a validated profile.",
        required_inputs=["patient_profile"],
        produced_outputs=["risk_assessment"],
        uses_model=False,
        execution_mode="deterministic",
    )
    result = DesignTurnResult(
        response_kind=DesignTurnResponseKind.CAPABILITY_ANSWER,
        assistant_message=answer.answer,
        requirement=spec,
        readiness=RequirementReadinessReport(
            ready_for_draft=True,
            ready_for_test=True,
            ready_for_release=False,
        ),
        capability_answer=answer,
    )
    assert result.proposal is None

    with pytest.raises(ValidationError, match="cannot include a graph proposal"):
        DesignTurnResult(
            response_kind=DesignTurnResponseKind.CAPABILITY_ANSWER,
            assistant_message=answer.answer,
            requirement=spec,
            readiness=result.readiness,
            capability_answer=answer,
            proposal=GraphEditProposal(
                base_revision=1,
                commands=[],
                manifest=manifest(),
                validation=GraphValidationReport(valid=True),
            ),
        )


def test_agent_answer_contract_is_read_only() -> None:
    spec = RequirementSpec(
        business_goal="Coordinate an adaptive workflow",
        audience_roles=["designer"],
        input_schema={"type": "object", "properties": {"message": {}}},
        output_schema={"type": "object", "properties": {"result": {}}},
    )
    answer = AgentAnswer(
        selected_node_ids=["dynamic_agent"],
        answer="The Agent selects the next allowed capability.",
        goals=["Complete the requested analysis"],
        allowed_capabilities=[capability_ref("evaluation.schema-validity")],
        max_steps=12,
        max_total_seconds=300,
        max_model_tokens=30_000,
        editable=True,
    )
    result = DesignTurnResult(
        response_kind=DesignTurnResponseKind.AGENT_ANSWER,
        assistant_message=answer.answer,
        requirement=spec,
        readiness=RequirementReadinessReport(
            ready_for_draft=True,
            ready_for_test=True,
            ready_for_release=False,
        ),
        agent_answer=answer,
    )

    assert result.proposal is None
