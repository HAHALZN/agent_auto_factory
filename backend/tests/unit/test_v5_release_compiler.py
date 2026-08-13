from io import BytesIO
from uuid import UUID
from zipfile import ZipFile

import pytest
from agent_contracts import ExecutionPlanSnapshot, resource_content_sha256
from control_api.v5_release_compiler import (
    CompileRejected,
    build_v5_release_package,
    compile_execution_snapshot,
    validate_compile_inputs,
    validate_human_first_coverage,
)

from backend.tests.unit.v5_p3_helpers import (
    ACTOR,
    NOW,
    confirmed_candidate,
    publish_request,
    workflow_revision,
)

MULTI = "multi-action-human-workflow.v5.json"
GATE = "human-gate-workflow.v5.json"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("workflow_revision_id", UUID(int=20)),
        ("workflow_revision_hash", "f" * 64),
        ("build_candidate_id", UUID(int=21)),
        ("build_candidate_hash", "e" * 64),
    ],
)
def test_compile_rejects_each_stale_source_field(field: str, value: object) -> None:
    revision = workflow_revision(MULTI)
    candidate = confirmed_candidate(MULTI)
    request = publish_request(MULTI).model_copy(update={field: value})
    with pytest.raises(CompileRejected, match="CONTENT_HASH_MISMATCH"):
        validate_compile_inputs(revision, candidate, request)


def test_human_gate_is_not_counted_as_uncovered_action() -> None:
    validate_human_first_coverage(workflow_revision(GATE), confirmed_candidate(GATE))


def test_coverage_rejects_wrong_strategy_and_extra_template() -> None:
    revision = workflow_revision(MULTI)
    candidate = confirmed_candidate(MULTI)
    changed_proposal = candidate.actions[0].proposal.model_copy(
        update={"strategy": "HUMAN_ASSISTED"}
    )
    changed_action = candidate.actions[0].model_copy(update={"proposal": changed_proposal})
    changed = candidate.model_copy(update={"actions": [changed_action, *candidate.actions[1:]]})
    with pytest.raises(CompileRejected, match="HUMAN_BINDING_INVALID"):
        validate_human_first_coverage(revision, changed)
    extra = candidate.human_provider_templates[0].model_copy(update={"id": "human.template.extra"})
    extra = extra.model_copy(update={"content_sha256": resource_content_sha256(extra)})
    with pytest.raises(CompileRejected, match="EXTRA_HUMAN_TEMPLATE"):
        validate_human_first_coverage(
            revision,
            candidate.model_copy(
                update={
                    "human_provider_templates": [
                        *candidate.human_provider_templates,
                        extra,
                    ]
                }
            ),
        )


def test_snapshot_locks_one_human_execution_plan_per_action() -> None:
    revision = workflow_revision(MULTI)
    candidate = confirmed_candidate(MULTI)
    snapshot = compile_execution_snapshot(revision, candidate, compiler_version="5.0.0")
    assert [(item.stage_id, item.action_id) for item in snapshot.action_plans] == [
        ("stage_research", "collect_sources"),
        ("stage_research", "synthesize_findings"),
        ("stage_review", "default_action"),
    ]
    assert all(item.strategy == "HUMAN_PRIMARY" for item in snapshot.action_plans)
    assert all(
        item.candidates[0].executor_ref.id == "human.task-center" for item in snapshot.action_plans
    )
    action_descriptors = [
        item for item in snapshot.human_tasks if item.get("kind") == "ACTION_WORK"
    ]
    assert len(action_descriptors) == len(snapshot.action_plans)
    assert all(item.get("template") for item in action_descriptors)
    assert {
        (
            item["stage_id"],
            item["action_id"],
            item["template"]["content_sha256"],
        )
        for item in action_descriptors
    } == {
        (
            plan.stage_id,
            plan.action_id,
            plan.human_template_ref.content_sha256,
        )
        for plan in snapshot.action_plans
        if plan.human_template_ref is not None
    }
    assert snapshot.content_sha256 == resource_content_sha256(snapshot)
    assert snapshot == compile_execution_snapshot(revision, candidate, compiler_version="5.0.0")


def test_snapshot_rejects_ambiguous_or_tampered_human_template_closure() -> None:
    snapshot = compile_execution_snapshot(
        workflow_revision(MULTI), confirmed_candidate(MULTI), compiler_version="5.0.0"
    )
    content = snapshot.model_dump(mode="json")
    content["human_tasks"].append(content["human_tasks"][0])
    with pytest.raises(ValueError, match="ACTION_WORK descriptors must be unique"):
        ExecutionPlanSnapshot.model_validate(content)

    content = snapshot.model_dump(mode="json")
    content["human_tasks"][0]["template"]["sla_seconds"] = 60
    with pytest.raises(ValueError, match="Human template ref does not match"):
        ExecutionPlanSnapshot.model_validate(content)


def test_snapshot_preserves_gate_only_as_gate_decision() -> None:
    snapshot = compile_execution_snapshot(
        workflow_revision(GATE), confirmed_candidate(GATE), compiler_version="5.0.0"
    )
    assert [item.gate_id for item in snapshot.workflow_topology.human_gates] == [
        "gate_approve_release"
    ]
    assert "gate_approve_release" not in {item.action_id for item in snapshot.action_plans}
    assert [
        task["kind"]
        for task in snapshot.human_tasks
        if task.get("gate_id") == "gate_approve_release"
    ] == ["GATE_DECISION"]


def test_release_package_is_byte_deterministic_and_complete() -> None:
    revision = workflow_revision(MULTI)
    candidate = confirmed_candidate(MULTI)
    request = publish_request(MULTI)
    first = build_v5_release_package(
        revision,
        candidate,
        request,
        compiler_version="5.0.0",
        published_by=ACTOR,
        published_at=NOW,
    )
    second = build_v5_release_package(
        revision,
        candidate,
        request,
        compiler_version="5.0.0",
        published_by=ACTOR,
        published_at=NOW,
    )
    assert first.content == second.content
    assert first.package_sha256 == second.package_sha256
    assert first.release.package_sha256 == first.package_sha256
    with ZipFile(BytesIO(first.content)) as archive:
        assert archive.namelist() == [
            "build/candidate.json",
            "release/manifest.json",
            "snapshot/execution-plan.json",
            "workflow/revision.json",
        ]
        assert all(info.date_time == (1980, 1, 1, 0, 0, 0) for info in archive.infolist())
        assert all(info.external_attr == 0o644 << 16 for info in archive.infolist())


def test_release_package_contains_no_catalog_or_open_discovery() -> None:
    package = build_v5_release_package(
        workflow_revision(MULTI),
        confirmed_candidate(MULTI),
        publish_request(MULTI),
        compiler_version="5.0.0",
        published_by=ACTOR,
        published_at=NOW,
    )
    lowered = package.content.lower()
    assert b'"catalog"' not in lowered
    assert b'"executor_candidates"' not in lowered
