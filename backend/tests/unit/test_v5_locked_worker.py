from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from agent_contracts import (
    LockedProviderExecutionRequest,
    LockedProviderExecutionResult,
    ProviderKind,
    ResourceRefV5,
    resource_content_sha256,
)
from agent_sdk.registry import DeployedProviderExecutorRegistry
from capability_worker.v5_worker.service import (
    LockedExecutionService,
    MemoryInvocationDelivery,
)

ROOT = Path(__file__).resolve().parents[3]


class FakeExecutor:
    def __init__(self, ref: ResourceRefV5) -> None:
        self.ref = ref
        self.provider_kinds = frozenset({ProviderKind.FUNCTION})
        self.calls = 0

    async def execute(
        self, request: LockedProviderExecutionRequest
    ) -> LockedProviderExecutionResult:
        self.calls += 1
        result = LockedProviderExecutionResult.model_construct(
            invocation_id=request.invocation_id,
            idempotency_key=request.idempotency_key,
            status="SUCCEEDED",
            output={"review": "accepted"},
            output_sha256="a" * 64,
            metrics={},
            completed_at=datetime(2026, 8, 12, tzinfo=UTC),
            result_sha256="0" * 64,
        )
        return LockedProviderExecutionResult.model_validate(
            result.model_copy(
                update={"result_sha256": resource_content_sha256(result)}
            ).model_dump(mode="json")
        )


def _request() -> LockedProviderExecutionRequest:
    envelope = json.loads(
        (
            ROOT
            / "contracts/fixtures/v5/foundation/locked-provider-execution.v5.json"
        ).read_text(encoding="utf-8")
    )
    return LockedProviderExecutionRequest.model_validate(envelope["request"])


@pytest.mark.asyncio
async def test_locked_worker_executes_exact_snapshot_executor_and_replays() -> None:
    request = _request()
    registry = DeployedProviderExecutorRegistry([request.candidate.executor_ref])
    executor = FakeExecutor(request.candidate.executor_ref)
    registry.register(executor)
    service = LockedExecutionService(registry, MemoryInvocationDelivery())
    first = await service.execute(request)
    replay = await service.execute(request)
    assert replay == first
    assert executor.calls == 1
    assert "catalog" not in request.model_dump(mode="json")


@pytest.mark.asyncio
async def test_locked_worker_rejects_undeployed_executor() -> None:
    request = _request()
    service = LockedExecutionService(
        DeployedProviderExecutorRegistry([]), MemoryInvocationDelivery()
    )
    with pytest.raises(LookupError, match="not deployed"):
        await service.execute(request)
