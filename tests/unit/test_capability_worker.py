from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from agent_contracts import (
    CapabilityKind,
    CapabilityManifest,
    CapabilityStatus,
    InvocationEnvelope,
    content_sha256,
)
from agent_contracts.capabilities import CapabilityRef
from agent_contracts.common import RetryPolicy
from agent_contracts.enums import InvocationStatus
from capability_registry import CapabilityRegistry
from capability_worker.manager import InvocationManager

from builtin_capabilities.catalog import builtin_manifests
from builtin_capabilities.executors import ExecutorRegistry


def envelope(capability_id: str, state: dict) -> InvocationEnvelope:
    invocation_id = str(uuid4())
    manifest = next(item for item in builtin_manifests() if item.id == capability_id)
    return InvocationEnvelope(
        workspace_id=str(uuid4()),
        run_id=str(uuid4()),
        step_id=str(uuid4()),
        invocation_id=invocation_id,
        solution_id="mronj.consultation",
        solution_version="1.0.0",
        solution_lock_sha256="0" * 64,
        capability=CapabilityRef(
            id=manifest.id,
            version=manifest.version,
            content_sha256=manifest.content_sha256,
        ),
        input=state,
        deadline=datetime.now(UTC) + timedelta(seconds=10),
        idempotency_key=invocation_id,
        trace_id=str(uuid4()),
    )


@pytest.mark.asyncio
async def test_worker_executes_mronj_node_chain() -> None:
    manager = InvocationManager()
    state: dict = {
        "message": "患者肺癌，正在使用贝伐珠单抗，计划拔牙，请评估 MRONJ 风险。",
        "provenance": {
            "manifest_sha256": "0" * 64,
            "solution_version": "1.0.0",
            "ruleset_version": "1.0.0",
        },
    }
    for capability_id in (
        "mronj.profile-extract",
        "structured-data.validate",
        "mronj.risk-score",
        "mronj.consultation-generate",
        "response.compose",
    ):
        request = envelope(capability_id, state)
        queued = await manager.submit(request)
        assert queued.status == InvocationStatus.QUEUED
        result = await manager.wait(request.invocation_id)
        assert result.status == InvocationStatus.SUCCEEDED, result.error
        state = result.output
    assert state["result"]["degraded"] is True
    assert state["result"]["risk_assessment"]["overall_risk_level"] in {"high", "very_high"}


@pytest.mark.asyncio
async def test_worker_reuses_invocation_idempotently() -> None:
    manager = InvocationManager()
    request = envelope("mronj.profile-extract", {"message": "地舒单抗"})
    first = await manager.submit(request)
    second = await manager.submit(request)
    assert first == second
    await manager.wait(request.invocation_id)


@pytest.mark.asyncio
async def test_worker_retries_according_to_versioned_capability_policy() -> None:
    attempts = 0

    async def flaky(state: dict) -> dict:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise ConnectionError("transient dependency failure")
        return {**state, "recovered": True}

    manifest = CapabilityManifest(
        id="test.retry",
        version="1.0.0",
        owner="tests",
        kind=CapabilityKind.TASK,
        status=CapabilityStatus.STABLE,
        input_schema={"type": "object"},
        output_schema={"type": "object"},
        executor_ref="test.retry",
        retry=RetryPolicy(
            max_attempts=3,
            initial_backoff_seconds=0,
            max_backoff_seconds=0,
        ),
    )
    manifest = manifest.model_copy(update={"content_sha256": content_sha256(manifest)})
    executors = ExecutorRegistry()
    executors.register("test.retry", flaky)
    manager = InvocationManager(
        executors=executors,
        registry=CapabilityRegistry([manifest]),
    )
    request = InvocationEnvelope(
        workspace_id=str(uuid4()),
        run_id=str(uuid4()),
        step_id=str(uuid4()),
        invocation_id=str(uuid4()),
        solution_id="test.solution",
        solution_version="1.0.0",
        solution_lock_sha256="0" * 64,
        capability=CapabilityRef(
            id=manifest.id,
            version=manifest.version,
            content_sha256=manifest.content_sha256,
        ),
        input={"value": 1},
        deadline=datetime.now(UTC) + timedelta(seconds=10),
        idempotency_key=str(uuid4()),
        trace_id=str(uuid4()),
    )
    await manager.submit(request)
    result = await manager.wait(request.invocation_id)
    assert result.status is InvocationStatus.SUCCEEDED
    assert result.output["recovered"] is True
    assert result.metrics["attempts"] == 3


@pytest.mark.asyncio
async def test_worker_rejects_unpublished_capability_version() -> None:
    manifest = CapabilityManifest(
        id="test.draft",
        version="1.0.0",
        owner="tests",
        kind=CapabilityKind.TASK,
        status=CapabilityStatus.DRAFT,
        input_schema={"type": "object"},
        output_schema={"type": "object"},
        executor_ref="test.draft",
    )
    manifest = manifest.model_copy(update={"content_sha256": content_sha256(manifest)})
    executors = ExecutorRegistry()

    async def execute(state: dict) -> dict:
        return state

    executors.register("test.draft", execute)
    manager = InvocationManager(
        executors=executors,
        registry=CapabilityRegistry([manifest]),
    )
    request = InvocationEnvelope(
        workspace_id=str(uuid4()),
        run_id=str(uuid4()),
        step_id=str(uuid4()),
        invocation_id=str(uuid4()),
        solution_id="test.solution",
        solution_version="1.0.0",
        solution_lock_sha256="0" * 64,
        capability=CapabilityRef(
            id=manifest.id,
            version=manifest.version,
            content_sha256=manifest.content_sha256,
        ),
        input={},
        deadline=datetime.now(UTC) + timedelta(seconds=10),
        idempotency_key=str(uuid4()),
        trace_id=str(uuid4()),
    )
    await manager.submit(request)
    result = await manager.wait(request.invocation_id)
    assert result.status is InvocationStatus.FAILED
    assert result.error is not None
    assert result.error.code == "permission_denied"
