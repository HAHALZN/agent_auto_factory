"""Deterministic, version-partitioned metrics over governed V5 capture events."""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime
from statistics import fmean
from uuid import NAMESPACE_URL, uuid5

from agent_contracts import (
    ProcessCaptureEvent,
    ProcessMetricObservation,
    ResourceRefV5,
    V5EventName,
    resource_content_sha256,
)

_TERMINAL_EVENTS = {
    V5EventName.ACTION_EXECUTION_COMPLETED,
    V5EventName.ACTION_EXECUTION_FAILED,
}


def compute_process_metrics(
    observations: Iterable[ProcessCaptureEvent],
    *,
    window_start: datetime,
    window_end: datetime,
    window_version: int = 1,
    dataset_ref: ResourceRefV5 | None = None,
) -> list[ProcessMetricObservation]:
    """Compute immutable metric rows without combining incompatible version locks."""
    if window_end <= window_start:
        raise ValueError("metric window_end must be after window_start")
    if window_version < 1:
        raise ValueError("metric window_version must be positive")
    grouped: dict[tuple[str, ...], list[ProcessCaptureEvent]] = defaultdict(list)
    for item in observations:
        if not (window_start <= item.occurred_at < window_end):
            continue
        grouped[_partition_key(item, dataset_ref)].append(item)

    result: list[ProcessMetricObservation] = []
    for events in grouped.values():
        ordered = sorted(events, key=lambda item: (item.sequence, str(item.id)))
        terminal = _latest_by_action(
            item for item in ordered if item.event_name in _TERMINAL_EVENTS
        )
        completed = [
            item
            for item in terminal
            if item.event_name is V5EventName.ACTION_EXECUTION_COMPLETED
        ]
        terminal_count = len(terminal)
        completed_count = len(completed)
        base = ordered[0]
        dimensions = {
            "workspace_id": str(base.workspace_id),
            "workflow_revision_hash": base.workflow_revision_ref.content_sha256,
            "action_contract_hash": base.action_contract_ref.content_sha256,
            "binding_hash": base.binding_ref.content_sha256 if base.binding_ref else None,
            "provider_hash": base.provider_ref.content_sha256 if base.provider_ref else None,
            "dataset_hash": dataset_ref.content_sha256 if dataset_ref else None,
            "snapshot_hash": base.snapshot_ref.content_sha256,
        }
        values: list[tuple[str, float | None, int]] = [
            (
                "reliability_rate",
                _ratio(completed_count, terminal_count),
                terminal_count,
            ),
            (
                "first_pass_acceptance_rate",
                _ratio(
                    sum(item.revision_count == 0 for item in completed), completed_count
                ),
                completed_count,
            ),
            (
                "revision_rate",
                _ratio(sum(item.revision_count > 0 for item in terminal), terminal_count),
                terminal_count,
            ),
            (
                "fallback_rate",
                _ratio(sum(bool(item.fallback_reason) for item in terminal), terminal_count),
                terminal_count,
            ),
            (
                "escalation_rate",
                _ratio(sum(item.escalation is not None for item in terminal), terminal_count),
                terminal_count,
            ),
            (
                "validation_error_rate",
                _ratio(sum(bool(item.validation_errors) for item in terminal), terminal_count),
                terminal_count,
            ),
            (
                "dataset_eligibility_rate",
                _ratio(sum(item.dataset_eligible for item in completed), completed_count),
                completed_count,
            ),
            (
                "handoff_rate",
                _ratio(sum(item.handoff is not None for item in ordered), len(ordered)),
                len(ordered),
            ),
        ]
        for field in (
            "queue_duration_ms",
            "work_duration_ms",
            "end_to_end_duration_ms",
        ):
            durations = [
                value
                for item in terminal
                if (value := getattr(item, field)) is not None
            ]
            values.extend(
                (
                    (f"mean_{field}", _mean(durations), len(durations)),
                    (f"p95_{field}", _nearest_rank(durations, 0.95), len(durations)),
                )
            )
        for metric_name, metric_value, sample_count in values:
            draft = ProcessMetricObservation(
                id=uuid5(
                    NAMESPACE_URL,
                    (
                        "v5:process-metric:"
                        f"{base.workspace_id}:{base.stage_id}:"
                        f"{base.action_contract_ref.content_sha256}:"
                        f"{base.binding_ref.content_sha256 if base.binding_ref else '-'}:"
                        f"{base.provider_ref.content_sha256 if base.provider_ref else '-'}:"
                        f"{dataset_ref.content_sha256 if dataset_ref else '-'}:"
                        f"{base.snapshot_ref.content_sha256}:"
                        f"{window_start.isoformat()}:{window_end.isoformat()}:"
                        f"{window_version}:{metric_name}"
                    ),
                ),
                workflow_revision_ref=base.workflow_revision_ref,
                stage_id=base.stage_id,
                action_contract_ref=base.action_contract_ref,
                binding_ref=base.binding_ref,
                provider_ref=base.provider_ref,
                dataset_ref=dataset_ref,
                snapshot_ref=base.snapshot_ref,
                window_version=window_version,
                metric_name=metric_name,
                metric_value=metric_value,
                sample_count=sample_count,
                dimensions=dimensions,
                window_start=window_start,
                window_end=window_end,
                content_sha256="0" * 64,
            )
            result.append(
                draft.model_copy(
                    update={"content_sha256": resource_content_sha256(draft)}
                )
            )
    return sorted(
        result,
        key=lambda item: (
            item.workflow_revision_ref.content_sha256,
            item.stage_id,
            item.action_contract_ref.content_sha256
            if item.action_contract_ref
            else "",
            item.binding_ref.content_sha256 if item.binding_ref else "",
            item.provider_ref.content_sha256 if item.provider_ref else "",
            item.metric_name,
        ),
    )


def _partition_key(
    item: ProcessCaptureEvent, dataset_ref: ResourceRefV5 | None
) -> tuple[str, ...]:
    return (
        str(item.workspace_id),
        item.workflow_revision_ref.content_sha256,
        item.stage_id,
        item.action_contract_ref.content_sha256,
        item.binding_ref.content_sha256 if item.binding_ref else "",
        item.provider_ref.content_sha256 if item.provider_ref else "",
        dataset_ref.content_sha256 if dataset_ref else "",
        item.snapshot_ref.content_sha256,
    )


def _latest_by_action(
    events: Iterable[ProcessCaptureEvent],
) -> list[ProcessCaptureEvent]:
    latest: dict[str, ProcessCaptureEvent] = {}
    for item in events:
        key = str(item.action_execution_id or item.source_event_id)
        previous = latest.get(key)
        if previous is None or (item.sequence, str(item.id)) > (
            previous.sequence,
            str(previous.id),
        ):
            latest[key] = item
    return list(latest.values())


def _ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def _mean(values: list[int]) -> float | None:
    return fmean(values) if values else None


def _nearest_rank(values: list[int], quantile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(quantile * len(ordered)))
    return float(ordered[rank - 1])
