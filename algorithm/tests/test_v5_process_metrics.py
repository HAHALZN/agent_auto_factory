from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from agent_contracts import ProcessCaptureEvent, ResourceRefV5, resource_content_sha256
from algorithm_core import compute_process_metrics

NOW = datetime(2026, 8, 12, tzinfo=UTC)


def _ref(name: str, version: int, digit: str) -> ResourceRefV5:
    return ResourceRefV5(id=name, version=version, content_sha256=digit * 64)


def _capture(
    *,
    sequence: int,
    action_id: int,
    binding_version: int,
    revision_count: int = 0,
    event_name: str = "v5.action_execution.completed",
    eligible: bool = True,
) -> ProcessCaptureEvent:
    binding_digit = str(binding_version)
    draft = ProcessCaptureEvent(
        id=UUID(int=sequence),
        workspace_id=UUID(int=1),
        run_id=UUID(int=100 + action_id),
        action_execution_id=UUID(int=200 + action_id),
        event_name=event_name,
        sequence=sequence,
        source_event_id=f"event:{sequence}",
        workflow_revision_ref=_ref("workflow:review", 1, "a"),
        stage_id="review-stage",
        action_contract_ref=_ref("action:review", 1, "b"),
        human_template_ref=_ref("human:review", 1, "c"),
        binding_ref=_ref("binding:review", binding_version, binding_digit),
        provider_ref=_ref("provider:review", binding_version, binding_digit),
        snapshot_ref=_ref("snapshot:review", binding_version, binding_digit),
        input_summary={},
        output_summary={"accepted": event_name.endswith("completed")},
        queue_duration_ms=10 * sequence,
        work_duration_ms=20 * sequence,
        end_to_end_duration_ms=30 * sequence,
        revision_count=revision_count,
        data_classification="INTERNAL",
        purpose="process improvement",
        consent_policy_ref=_ref("policy:consent", 1, "d"),
        redaction_policy_ref=_ref("policy:redaction", 1, "e"),
        occurred_at=NOW + timedelta(minutes=sequence),
        retention_until=NOW + timedelta(days=30),
        dataset_eligible=eligible,
        content_sha256="0" * 64,
    )
    return draft.model_copy(update={"content_sha256": resource_content_sha256(draft)})


def test_metrics_partition_exact_binding_provider_and_snapshot_versions() -> None:
    observations = [
        _capture(sequence=1, action_id=1, binding_version=1),
        _capture(sequence=2, action_id=2, binding_version=2),
    ]
    metrics = compute_process_metrics(
        observations,
        window_start=NOW,
        window_end=NOW + timedelta(hours=1),
    )
    assert {(item.binding_ref.version, item.snapshot_ref.version) for item in metrics} == {
        (1, 1),
        (2, 2),
    }
    assert len({item.content_sha256 for item in metrics}) == len(metrics)


def test_first_pass_revision_reliability_and_latency_formulas() -> None:
    observations = [
        _capture(sequence=1, action_id=1, binding_version=1),
        _capture(
            sequence=2,
            action_id=2,
            binding_version=1,
            revision_count=2,
        ),
        _capture(
            sequence=3,
            action_id=3,
            binding_version=1,
            event_name="v5.action_execution.failed",
            eligible=False,
        ),
    ]
    metrics = {
        item.metric_name: item
        for item in compute_process_metrics(
            observations,
            window_start=NOW,
            window_end=NOW + timedelta(hours=1),
        )
    }
    assert metrics["reliability_rate"].metric_value == pytest.approx(2 / 3)
    assert metrics["first_pass_acceptance_rate"].metric_value == pytest.approx(0.5)
    assert metrics["revision_rate"].metric_value == pytest.approx(1 / 3)
    assert metrics["mean_end_to_end_duration_ms"].metric_value == pytest.approx(60)
    assert metrics["p95_end_to_end_duration_ms"].metric_value == 90


def test_empty_denominators_are_null_and_outside_window_is_excluded() -> None:
    created_only = _capture(
        sequence=1,
        action_id=1,
        binding_version=1,
        event_name="v5.human_task.created",
        eligible=False,
    )
    outside = _capture(sequence=100, action_id=2, binding_version=1)
    metrics = {
        item.metric_name: item
        for item in compute_process_metrics(
            [created_only, outside],
            window_start=NOW,
            window_end=NOW + timedelta(hours=1),
        )
    }
    assert metrics["reliability_rate"].metric_value is None
    assert metrics["reliability_rate"].sample_count == 0
