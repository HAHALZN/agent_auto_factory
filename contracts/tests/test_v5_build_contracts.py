from agent_contracts import (
    CapabilityDefinition,
    CapabilityDefinitionView,
    CapabilityProviderBinding,
    ExecutionPlanSnapshot,
    HumanProviderTemplate,
    LockedProviderCandidate,
    ProviderDefinition,
    RegistryImportRequest,
    RegistryStatusTransitionRequest,
    WorkflowCompileJobViewV5,
)


def test_registry_resources_are_independent() -> None:
    assert "provider" not in CapabilityDefinition.model_fields
    assert "capability" not in ProviderDefinition.model_fields
    assert "executor_ref" not in ProviderDefinition.model_fields
    assert {"capability_ref", "provider_ref"} <= CapabilityProviderBinding.model_fields.keys()
    assert "status" not in CapabilityDefinition.model_fields
    assert "status" in CapabilityDefinitionView.model_fields


def test_registry_transition_import_and_compile_seams_are_frozen() -> None:
    assert {"expected_status", "target_status", "reason", "source_event_id"} == set(
        RegistryStatusTransitionRequest.model_fields
    )
    assert {"bundle_hash", "idempotency_key", "capabilities", "providers", "bindings"} <= set(
        RegistryImportRequest.model_fields
    )
    assert {
        "workflow_revision_ref",
        "build_candidate_ref",
        "lease_expires_at",
        "claimed_by",
        "result_release_id",
    } <= set(WorkflowCompileJobViewV5.model_fields)


def test_human_template_references_contract_without_redefining_it() -> None:
    forbidden = {"input_schema", "standard_output_schema", "acceptance", "assignee"}
    assert forbidden.isdisjoint(HumanProviderTemplate.model_fields)
    assert "action_contract_ref" in HumanProviderTemplate.model_fields


def test_snapshot_is_closed_and_gate_cannot_be_provider_target() -> None:
    assert "catalog" not in ExecutionPlanSnapshot.model_fields
    assert "workflow_topology" in ExecutionPlanSnapshot.model_fields
    assert "action_plans" in ExecutionPlanSnapshot.model_fields
    assert LockedProviderCandidate.model_fields["target_kind"].default == "ACTION"
