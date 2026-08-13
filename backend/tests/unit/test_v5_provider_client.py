from __future__ import annotations

import json
from pathlib import Path

import pytest
from agent_contracts import LockedProviderExecutionRequest, LockedProviderExecutionResult
from runtime_api.v5_runtime.provider_client import (
    MemoryRuntimeInvocationStore,
    V5ProviderClient,
)

ROOT = Path(__file__).resolve().parents[3]


def _fixture():
    return json.loads(
        (ROOT / "contracts/fixtures/v5/foundation/locked-provider-execution.v5.json").read_text()
    )


class RecordingTransport:
    def __init__(self, result: LockedProviderExecutionResult) -> None:
        self.result = result
        self.requests: list[LockedProviderExecutionRequest] = []

    async def send(
        self, request: LockedProviderExecutionRequest
    ) -> LockedProviderExecutionResult:
        self.requests.append(request)
        return self.result


@pytest.mark.asyncio
async def test_exact_worker_call_is_persisted_then_replayed() -> None:
    fixture = _fixture()
    request = LockedProviderExecutionRequest.model_validate(fixture["request"])
    result = LockedProviderExecutionResult.model_validate(fixture["result"])
    store = MemoryRuntimeInvocationStore()
    transport = RecordingTransport(result)
    client = V5ProviderClient(transport, store)

    first = await client.invoke(request)
    second = await client.invoke(request)

    assert second == first
    assert [item.candidate.executor_ref for item in transport.requests] == [
        request.candidate.executor_ref
    ]
    assert store.operations[:2] == [
        ("reserve", str(request.invocation_id)),
        ("finalize", str(request.invocation_id)),
    ]
    assert len(transport.requests) == 1


@pytest.mark.asyncio
async def test_mismatched_worker_result_is_rejected_and_aborted() -> None:
    fixture = _fixture()
    request = LockedProviderExecutionRequest.model_validate(fixture["request"])
    result = LockedProviderExecutionResult.model_validate(fixture["result"]).model_copy(
        update={"idempotency_key": "wrong"}
    )
    store = MemoryRuntimeInvocationStore()
    client = V5ProviderClient(RecordingTransport(result), store)
    with pytest.raises(ValueError, match="mismatched"):
        await client.invoke(request)
    assert store.operations[-1] == ("abort", str(request.invocation_id))
